from datetime import date
from dataclasses import dataclass
from math import sqrt
from statistics import mean, pstdev

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.db.models.strategy import BacktestResult
from app.db.models.stock import Stock
from app.db.repositories.stock_repository import StockRepository
from app.schemas.strategy import BacktestResultRead
from app.services.market_data_service import MarketDataService
from app.services.daily_backtest_engine import run_daily_backtest
from app.services.strategy_service import StrategyService, StrategyServiceError
from app.services.twstock_client import TwStockClient

PORTFOLIO_STOCK_CODE = "__PORTFOLIO__"
PORTFOLIO_DISPLAY_CODE = "PORTFOLIO"
PORTFOLIO_STOCK_NAME = "Portfolio Basket"


class BacktestServiceError(Exception):
    pass


@dataclass
class BacktestSpec:
    user_id: int | None
    codes: list[str]
    strategy_name: str
    start_date: date
    end_date: date
    initial_cash: float
    position_sizing_mode: str
    lot_size: int
    cash_allocation_pct: float
    max_open_positions: int
    portfolio_mode: bool = False


class BacktestService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.settings = get_settings()
        self.stock_repository = StockRepository(session)
        self.strategy_service = StrategyService(session)

    def run_backtest(self, payload: BacktestSpec) -> BacktestResultRead:
        codes = self._resolve_backtest_codes(payload.codes, user_id=payload.user_id)
        payload.codes = codes

        strategy = self.strategy_service.get_strategy(payload.strategy_name)
        stocks_by_code, prices_by_code = self._load_backtest_universe(
            codes=codes,
            start_date=payload.start_date,
            end_date=payload.end_date,
            minimum_required_history=strategy.minimum_required_history,
        )

        try:
            result_payload = self._run_daily_backtest(payload, stocks_by_code, prices_by_code)
            result_stock_id = None if result_payload["is_portfolio"] else stocks_by_code[codes[0]].id
        except StrategyServiceError as exc:
            raise BacktestServiceError(str(exc)) from exc

        # SQLite can fail to upgrade a long-lived read transaction into a writer
        # if another connection commits in the meantime. End the read transaction
        # before we persist the finished backtest result.
        self.session.rollback()

        if result_stock_id is None:
            result_stock = self._get_or_create_portfolio_stock()
        else:
            result_stock = self.session.get(Stock, result_stock_id)
            if result_stock is None:
                raise BacktestServiceError("Backtest stock not found while saving the result.")

        db_row = self._persist_backtest_result(payload, result_stock, result_payload)
        return self._serialize_backtest_result(db_row)

    def get_backtest_result(self, result_id: int) -> BacktestResultRead:
        statement = select(BacktestResult).where(BacktestResult.id == result_id).options(selectinload(BacktestResult.stock))
        row = self.session.scalar(statement)
        if row is None:
            raise BacktestServiceError("Backtest result not found.")
        return self._serialize_backtest_result(row)

    def list_backtest_results(self, limit: int = 20) -> list[BacktestResultRead]:
        statement = (
            select(BacktestResult)
            .options(selectinload(BacktestResult.stock))
            .order_by(BacktestResult.created_at.desc(), BacktestResult.id.desc())
            .limit(limit)
        )
        rows = list(self.session.scalars(statement))
        return [self._serialize_backtest_result(row) for row in rows]

    def _run_daily_backtest(self, payload, stocks_by_code, prices_by_code) -> dict:
        strategy = self.strategy_service.get_strategy(payload.strategy_name)
        start_indices = {
            code: self._find_simulation_start_index(
                prices, payload.start_date, code, strategy.minimum_required_history,
            ) for code, prices in prices_by_code.items()
        }
        return run_daily_backtest(
            payload, stocks_by_code, prices_by_code, start_indices, self.settings,
            lambda code, window, context: self.strategy_service.evaluate_strategy(
                code, payload.strategy_name, window, position_context=context,
            ),
        )

    def _persist_backtest_result(self, payload: BacktestSpec, stock: Stock, result_payload: dict) -> BacktestResult:
        equity_values = [point["equity"] for point in result_payload["equity_curve"]]
        daily_returns = self._daily_returns(equity_values)
        closed_trade_pnls = [
            float(trade["pnl"])
            for trade in result_payload["trades"]
            if trade["side"] == "SELL" and "pnl" in trade
        ]
        closed_trade_returns = [
            float(trade["return"])
            for trade in result_payload["trades"]
            if trade["side"] == "SELL" and "return" in trade
        ]
        gross_profit = sum(item for item in closed_trade_pnls if item > 0)
        gross_loss = abs(sum(item for item in closed_trade_pnls if item < 0))

        db_row = BacktestResult(
            strategy_name=payload.strategy_name,
            stock_id=stock.id,
            start_date=payload.start_date,
            end_date=payload.end_date,
            total_return=round((result_payload["final_equity"] - payload.initial_cash) / payload.initial_cash, 6),
            max_drawdown=round(self._max_drawdown(equity_values), 6),
            win_rate=round(self._win_rate(closed_trade_returns), 6),
            profit_factor=round(gross_profit / gross_loss, 6) if gross_loss > 0 else 0.0,
            sharpe_ratio=round(self._sharpe_ratio(daily_returns), 6),
            result_json=result_payload,
        )
        self.session.add(db_row)
        self.session.flush()
        self.session.refresh(db_row)
        return db_row

    def _serialize_backtest_result(self, row: BacktestResult) -> BacktestResultRead:
        result_json = row.result_json or {}
        portfolio_codes = [
            str(item).strip().upper()
            for item in result_json.get("portfolio_codes", [])
            if str(item).strip()
        ]
        is_portfolio = bool(result_json.get("is_portfolio") or portfolio_codes)
        stock_code = PORTFOLIO_DISPLAY_CODE if is_portfolio else row.stock.code
        stock_name = f"{len(portfolio_codes)}-stock portfolio" if is_portfolio else row.stock.name

        return BacktestResultRead(
            execution_policy_status=(
                "recorded" if result_json.get("execution_policy") else
                "legacy_same_close" if row.strategy_name == "hybrid_tw_strategy" and not result_json.get("execution_timing") else
                "unknown"
            ),
            execution_policy_notice=(
                None if result_json.get("execution_policy") else
                "舊版同收盤回測（理想化）：保留原結果，未保存完整成交政策，不能套用目前的隔日開盤假設。"
                if row.strategy_name == "hybrid_tw_strategy" and not result_json.get("execution_timing") else
                "舊版回測未保存完整成交政策，無法直接與新政策結果對照。"
            ),
            id=row.id,
            strategy_name=row.strategy_name,
            stock_code=stock_code,
            stock_name=stock_name,
            portfolio_codes=portfolio_codes,
            is_portfolio=is_portfolio,
            start_date=row.start_date,
            end_date=row.end_date,
            total_return=row.total_return,
            max_drawdown=row.max_drawdown,
            win_rate=row.win_rate,
            profit_factor=row.profit_factor,
            sharpe_ratio=row.sharpe_ratio,
            result=row.result_json,
            created_at=row.created_at,
        )

    def _load_backtest_universe(
        self,
        codes: list[str],
        start_date: date,
        end_date: date,
        minimum_required_history: int,
    ) -> tuple[dict[str, Stock], dict[str, list]]:
        stocks_by_code: dict[str, Stock] = {}
        prices_by_code: dict[str, list] = {}

        for code in codes:
            stock = self.stock_repository.get_by_code(code)
            if stock is None:
                raise BacktestServiceError(f"Stock not found: {code}. Please sync the stock first.")

            prices = self.stock_repository.get_daily_prices(stock.id, end_date=end_date)
            if len(prices) < minimum_required_history:
                raise BacktestServiceError(
                    f"Backtest requires at least {minimum_required_history} trading days of history for {code}."
                )
            self._find_simulation_start_index(
                prices=prices,
                start_date=start_date,
                code=code,
                minimum_required_history=minimum_required_history,
            )

            stocks_by_code[code] = stock
            prices_by_code[code] = prices

        return stocks_by_code, prices_by_code

    @staticmethod
    def _find_simulation_start_index(
        prices: list,
        start_date: date,
        code: str,
        minimum_required_history: int,
    ) -> int:
        for index, item in enumerate(prices):
            if item.trade_date < start_date:
                continue
            return max(index, minimum_required_history - 1)
        raise BacktestServiceError(f"No historical prices found in the selected date range for {code}.")

    def _resolve_backtest_codes(self, codes: list[str], user_id: int | None = None) -> list[str]:
        normalized = [code.strip().upper() for code in codes if code.strip()]
        if normalized:
            return normalized

        market_data_service = MarketDataService(self.session, TwStockClient())
        default_codes = market_data_service.resolve_trading_target_codes(user_id=user_id)
        resolved_codes: list[str] = []
        seen: set[str] = set()
        for code in default_codes:
            normalized_code = code.strip().upper()
            if normalized_code in seen:
                continue
            seen.add(normalized_code)
            resolved_codes.append(normalized_code)

        if not resolved_codes:
            raise BacktestServiceError("No stock codes were provided and the default backtest list is empty.")
        return resolved_codes

    def _get_or_create_portfolio_stock(self) -> Stock:
        return self.stock_repository.upsert_stock(
            code=PORTFOLIO_STOCK_CODE,
            name=PORTFOLIO_STOCK_NAME,
            market="SYSTEM",
            industry="PORTFOLIO",
            is_active=False,
        )

    @staticmethod
    def _daily_returns(equity_curve: list[float]) -> list[float]:
        returns: list[float] = []
        for previous, current in zip(equity_curve, equity_curve[1:]):
            if previous == 0:
                continue
            returns.append((current - previous) / previous)
        return returns

    @staticmethod
    def _max_drawdown(equity_curve: list[float]) -> float:
        if not equity_curve:
            return 0.0
        peak = equity_curve[0]
        max_drawdown = 0.0
        for equity in equity_curve:
            peak = max(peak, equity)
            drawdown = (peak - equity) / peak if peak else 0.0
            max_drawdown = max(max_drawdown, drawdown)
        return max_drawdown

    @staticmethod
    def _win_rate(closed_trade_returns: list[float]) -> float:
        if not closed_trade_returns:
            return 0.0
        wins = sum(1 for item in closed_trade_returns if item > 0)
        return wins / len(closed_trade_returns)

    @staticmethod
    def _sharpe_ratio(daily_returns: list[float]) -> float:
        if len(daily_returns) < 2:
            return 0.0
        volatility = pstdev(daily_returns)
        if volatility == 0:
            return 0.0
        return mean(daily_returns) / volatility * sqrt(252)
