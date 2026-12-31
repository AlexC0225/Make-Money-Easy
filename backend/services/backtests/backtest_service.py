from datetime import date
from dataclasses import dataclass
from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.config import get_settings
from backend.db.models.strategy import BacktestResult
from backend.db.models.stock import Stock
from backend.db.repositories.stock_repository import StockRepository
from backend.schemas.strategy import BacktestResultRead
from backend.services.market.market_data_service import MarketDataService
from backend.services.market.instrument_currency import FOREIGN_ETF_REASON, is_foreign_etf
from backend.services.portfolio.simulation_cash import visible_study
from backend.services.backtests.daily_backtest_engine import run_daily_backtest
from backend.services.backtests.backtest_performance import build_performance_report
from backend.services.backtests.backtest_benchmark import build_buy_and_hold_benchmark
from backend.services.backtests.backtest_preflight import assess_backtest_data
from backend.services.backtests.backtest_experiment import capture_experiment, experiment_summary, restore_market, replay_unavailable_reason
from backend.services.research.candidate_backtest_source import CandidateBacktestSource, CandidateBacktestSourceError
from backend.services.research.strategy_service import StrategyService, StrategyServiceError
from backend.services.market.twstock_client import TwStockClient

PORTFOLIO_STOCK_CODE = "__PORTFOLIO__"
PORTFOLIO_DISPLAY_CODE = "PORTFOLIO"
PORTFOLIO_STOCK_NAME = "Portfolio Basket"


class BacktestServiceError(Exception):
    pass


class BacktestReplayUnavailable(BacktestServiceError):
    pass


@dataclass
class BacktestSpec:
    user_id: int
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
    source_candidate_batch_id: str | None = None
    cash_source: dict | None = None


class BacktestService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.settings = get_settings()
        self.stock_repository = StockRepository(session)
        self.strategy_service = StrategyService(session)

    def run_backtest(self, payload: BacktestSpec) -> BacktestResultRead:
        strategy, stocks_by_code, prices_by_code, report, start_indices = self._prepare_backtest(payload)
        if not report['can_run']:
            raise BacktestServiceError('；'.join(f"{row['code']}：{'；'.join(row['reasons'])}" for row in report['stocks'] if row['status'] == 'unavailable'))

        try:
            result_payload = run_daily_backtest(
                payload, stocks_by_code, prices_by_code, start_indices, self.settings,
                lambda code, window, context: self.strategy_service.evaluate_strategy(
                    code, payload.strategy_name, window, position_context=context,
                ),
            )
            result_stock_id = None if result_payload["is_portfolio"] else stocks_by_code[payload.codes[0]].id
        except StrategyServiceError as exc:
            raise BacktestServiceError(str(exc)) from exc

        snapshot = capture_experiment(payload, strategy, self.settings, stocks_by_code, prices_by_code, start_indices)
        snapshot['data_preflight'] = report
        if report.get('source_candidate'):
            snapshot['source_candidate'] = report['source_candidate']
        self._record_effective_ranges(result_payload, report)
        result_payload.update(engine_version=snapshot['engine_version'], data_version=snapshot['data_version'])
        self._record_benchmark(result_payload, payload, snapshot)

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

        db_row = self._persist_backtest_result(payload, result_stock, result_payload, snapshot=snapshot)
        return self._serialize_backtest_result(db_row)

    def preflight(self, payload: BacktestSpec) -> dict:
        return self._prepare_backtest(payload)[3]

    def prepare_experiment(self, payload: BacktestSpec) -> dict:
        strategy, stocks, prices, report, indices = self._prepare_backtest(payload)
        if not report['can_run']:
            raise BacktestServiceError('；'.join(f"{row['code']}：{'；'.join(row['reasons'])}"
                                               for row in report['stocks'] if row['status'] == 'unavailable'))
        snapshot = capture_experiment(payload, strategy, self.settings, stocks, prices, indices)
        snapshot['data_preflight'] = report
        if report.get('source_candidate'):
            snapshot['source_candidate'] = report['source_candidate']
        return snapshot

    def _prepare_backtest(self, payload):
        if payload.source_candidate_batch_id and (len(payload.codes) != 1 or payload.portfolio_mode):
            raise BacktestServiceError('候選來源回測須明確指定一檔股票，不能套用預設股票池或投組模式。')
        payload.codes = self._resolve_backtest_codes(payload.codes, user_id=payload.user_id, strategy_name=payload.strategy_name)
        for code in payload.codes:
            if is_foreign_etf(code):
                raise BacktestServiceError(f'{code} {FOREIGN_ETF_REASON}')
        try:
            strategy = self.strategy_service.get_strategy(payload.strategy_name)
        except StrategyServiceError as exc:
            raise BacktestServiceError(str(exc)) from exc
        stocks, prices, source = {}, {}, None
        if payload.source_candidate_batch_id:
            try:
                source, stocks, prices = CandidateBacktestSource(self.session).market_for(
                    payload.source_candidate_batch_id, payload.codes[0], payload.strategy_name, payload.end_date)
            except CandidateBacktestSourceError as exc:
                raise BacktestServiceError(str(exc)) from exc
        else:
            for code in payload.codes:
                stock = self.stock_repository.get_by_code(code)
                if stock is not None:
                    stocks[code] = stock
                    prices[code] = self.stock_repository.get_daily_prices(stock.id, end_date=payload.end_date)
        report, indices, prices = assess_backtest_data(payload, strategy, stocks, prices)
        report['initial_cash'] = payload.initial_cash
        if payload.cash_source:
            report['cash_source'] = payload.cash_source
        if source:
            report['source_candidate'] = source
        return strategy, stocks, prices, report, indices

    @staticmethod
    def _record_effective_ranges(result, report):
        result.update(effective_start=report['effective_start'], effective_end=report['effective_end'],
                      effective_ranges=[{key: row[key] for key in ('code', 'effective_start', 'effective_end')}
                                        for row in report['stocks']])

    def _record_benchmark(self, result, spec, snapshot):
        stocks, prices = restore_market(snapshot)
        result['benchmark'] = build_buy_and_hold_benchmark(
            spec, stocks, prices, snapshot['start_indices'],
            self.settings.model_copy(update=snapshot['settings']), snapshot['data_version'],
        )

    def _results(self, owner_id):
        return select(BacktestResult).where(
            BacktestResult.owner_id == owner_id,
            visible_study(self.session, BacktestResult.experiment_json['request']),
        )

    def get_experiment_snapshot(self, result_id: int, *, owner_id: int) -> dict:
        row = self.session.scalar(self._results(owner_id).where(BacktestResult.id == result_id))
        if row is None:
            raise BacktestServiceError('找不到要求的回測。')
        if row.experiment_json is None:
            raise BacktestServiceError('舊回測未保存可取回的行情快照。')
        return row.experiment_json

    def rerun_backtest(self, result_id: int, *, owner_id: int) -> BacktestResultRead:
        source = self.session.scalar(self._results(owner_id).where(BacktestResult.id == result_id))
        if source is None:
            raise BacktestServiceError('找不到要求的回測。')
        return self.execute_experiment(deepcopy(source.experiment_json), owner_id=owner_id, source_result_id=result_id)

    def execute_experiment(self, snapshot: dict, *, owner_id: int, source_result_id: int | None = None) -> BacktestResultRead:
        unavailable = replay_unavailable_reason(snapshot, self.strategy_service.strategies, self.settings)
        if unavailable:
            raise BacktestReplayUnavailable(unavailable)
        request = snapshot['request']
        spec = BacktestSpec(**{**request, 'user_id': owner_id,
                              'start_date': date.fromisoformat(request['start_date']),
                              'end_date': date.fromisoformat(request['end_date'])})
        stocks, prices = restore_market(snapshot)
        result = run_daily_backtest(
            spec, stocks, prices, snapshot['start_indices'], self.settings.model_copy(update=snapshot['settings']),
            lambda code, window, context: self.strategy_service.evaluate_strategy(
                code, spec.strategy_name, window, position_context=context,
            ),
        )
        result.update(engine_version=snapshot['engine_version'], data_version=snapshot['data_version'])
        if snapshot.get('data_preflight'):
            self._record_effective_ranges(result, snapshot['data_preflight'])
        self._record_benchmark(result, spec, snapshot)
        self.session.rollback()
        stock = (self._get_or_create_portfolio_stock() if result['is_portfolio']
                 else self.stock_repository.get_by_code(spec.codes[0]))
        if stock is None:
            raise BacktestServiceError('保存結果時找不到股票。')
        row = self._persist_backtest_result(spec, stock, result,
                                           snapshot=snapshot, source_result_id=source_result_id)
        return self._serialize_backtest_result(row)

    def get_backtest_result(self, result_id: int, *, owner_id: int) -> BacktestResultRead:
        statement = self._results(owner_id).where(BacktestResult.id == result_id).options(selectinload(BacktestResult.stock))
        row = self.session.scalar(statement)
        if row is None:
            raise BacktestServiceError("Backtest result not found.")
        return self._serialize_backtest_result(row)

    def list_backtest_results(self, *, owner_id: int, limit: int = 20, before_id: int | None = None) -> list[BacktestResultRead]:
        statement = (
            self._results(owner_id)
            .options(selectinload(BacktestResult.stock))
            .order_by(BacktestResult.id.desc())
            .limit(limit)
        )
        if before_id is not None:
            statement = statement.where(BacktestResult.id < before_id)
        rows = list(self.session.scalars(statement))
        return [self._serialize_backtest_result(row) for row in rows]

    def _persist_backtest_result(self, payload: BacktestSpec, stock: Stock, result_payload: dict, *,
                                snapshot: dict | None = None, source_result_id: int | None = None) -> BacktestResult:
        result_payload['performance'] = build_performance_report(result_payload)
        metrics = result_payload['performance']['metrics']

        db_row = BacktestResult(
            experiment_json=snapshot,
            source_result_id=source_result_id,
            owner_id=payload.user_id,
            strategy_name=payload.strategy_name,
            stock_id=stock.id,
            start_date=payload.start_date,
            end_date=payload.end_date,
            total_return=metrics['total_return']['value'],
            max_drawdown=metrics['max_drawdown']['value'],
            # Legacy non-null columns remain compatible with existing databases.
            # The versioned JSON and API expose undefined metrics as null + status.
            win_rate=metrics['win_rate']['value'] or 0.0,
            profit_factor=metrics['profit_factor']['value'] or 0.0,
            sharpe_ratio=metrics['sharpe_ratio']['value'] or 0.0,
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
        snapshot = row.experiment_json
        original_stock = next(iter(snapshot.get('market', {}).values()))['stock'] if snapshot and snapshot.get('market') else None
        unavailable = replay_unavailable_reason(snapshot, self.strategy_service.strategies, self.settings)
        stock_code = PORTFOLIO_DISPLAY_CODE if is_portfolio else original_stock['code'] if original_stock else row.stock.code
        stock_name = f"{len(portfolio_codes)}-stock portfolio" if is_portfolio else original_stock['name'] if original_stock else row.stock.name
        # Read-only provenance. Pre-policy results from this retired strategy
        # assumed a same-close fill and cannot be compared to next-open trades.
        same_close = row.strategy_name == "hybrid_tw_strategy" and not result_json.get("execution_timing")

        return BacktestResultRead(
            experiment=experiment_summary(snapshot),
            source_result_id=row.source_result_id,
            rerun_available=unavailable is None,
            rerun_unavailable_reason=unavailable,
            engine_version=result_json.get('engine_version'),
            data_version=result_json.get('data_version'),
            version_status='recorded' if result_json.get('engine_version') and result_json.get('data_version') else 'unknown',
            performance_status="recorded" if result_json.get('performance') else "unknown",
            execution_policy_status=(
                "recorded" if result_json.get("execution_policy") else
                "legacy_same_close" if same_close else
                "unknown"
            ),
            execution_policy_notice=(
                None if result_json.get("execution_policy") else
                "舊版同收盤回測（理想化）：保留原結果，未保存完整成交政策，不能套用目前的隔日開盤假設。"
                if same_close else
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
            win_rate=result_json['performance']['metrics']['win_rate']['value'] if result_json.get('performance') else row.win_rate,
            profit_factor=result_json['performance']['metrics']['profit_factor']['value'] if result_json.get('performance') else row.profit_factor,
            sharpe_ratio=result_json['performance']['metrics']['sharpe_ratio']['value'] if result_json.get('performance') else row.sharpe_ratio,
            result=row.result_json,
            created_at=row.created_at,
        )

    def _resolve_backtest_codes(self, codes: list[str], user_id: int | None = None, strategy_name: str | None = None) -> list[str]:
        normalized = [code.strip().upper() for code in codes if code.strip()]
        if normalized:
            return normalized

        market_data_service = MarketDataService(self.session, TwStockClient())
        default_codes = market_data_service.resolve_trading_target_codes(user_id=user_id, strategy_name=strategy_name)
        resolved_codes: list[str] = []
        seen: set[str] = set()
        for code in default_codes:
            normalized_code = code.strip().upper()
            if normalized_code in seen:
                continue
            seen.add(normalized_code)
            resolved_codes.append(normalized_code)

        if not resolved_codes:
            raise BacktestServiceError('目前沒有可用精選；可明確指定股票與歷史區間進行研究，不會自動放寬資格或改用其他股票。')
        return resolved_codes

    def _get_or_create_portfolio_stock(self) -> Stock:
        return self.stock_repository.upsert_stock(
            code=PORTFOLIO_STOCK_CODE,
            name=PORTFOLIO_STOCK_NAME,
            market="SYSTEM",
            industry="PORTFOLIO",
            is_active=False,
        )
