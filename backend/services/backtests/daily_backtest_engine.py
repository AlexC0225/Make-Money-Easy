"""One daily clock and cash account for both single stocks and portfolios."""

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import TYPE_CHECKING

from backend.config import Settings
from backend.core.execution_policy import COMPARISON_NOTE, execution_cost_policy
from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.services.backtests.backtest_execution import build_skipped_order, build_trade_entry
from backend.services.trading.position_sizing_service import PositionSizingServiceError, resolve_buy_quantity
from backend.strategies.base import StrategySignal
from backend.utils.fees import calculate_buy_cost, calculate_fee, calculate_tax

if TYPE_CHECKING:
    from backend.services.backtests.backtest_service import BacktestSpec


@dataclass
class BacktestPosition:
    quantity: int
    entry_cost: float
    entry_price: float
    entry_date: date

    def strategy_context(self) -> dict:
        return {"quantity": self.quantity, "entry_price": self.entry_price, "entry_date": self.entry_date}


def daily_execution_policy(settings: Settings) -> dict:
    return {
        "id": "daily_next_open_v2", "version": 2,
        "label": "收盤判斷，次一交易日開盤模擬成交",
        "signal_cutoff": "daily_close", "execution_timing": "next_market_open",
        "price_basis": "source_daily_open", "missing_open": "reject",
        "missing_session": "reject_next_session", "calendar": "TWSE", "currency": "TWD",
        "zero_or_unknown_volume": "reject",
        "known_nontradable_session": "reject",
        "unknown_trading_status": "validate_open_and_volume_only",
        "order_priority": "sells_first_then_requested_stock_order",
        **execution_cost_policy(settings),
        "comparison_note": COMPARISON_NOTE,
        "rules": ["先賣後買，再依輸入股票順序配置資金。缺價、零成交量或已知不可交易時跳過，不改用其他價格。",
                  "日線缺日後，累積足夠的連續交易日才能重新判斷進出場。"],
        "limitations": ["日線資料無法證明開盤時的成交容量，本政策未模擬排隊成交。缺少歷史交易狀態時，僅以開盤價及成交量檢查；缺少收盤價時沿用最後可得估值。"],
    }


def run_daily_backtest(
    spec: "BacktestSpec",
    stocks: dict[str, Stock],
    prices: dict[str, list[DailyPrice]],
    start_indices: dict[str, int],
    settings: Settings,
    evaluate: Callable[[str, list[DailyPrice], dict | None], StrategySignal | None] | None,
    *,
    sessions: list[date],
    initial_orders: dict[str, StrategySignal] | None = None,
    buy_budget_per_stock: float | None = None,
    select_at_close: Callable[[date, dict[str, StrategySignal], set[str]], dict[str, StrategySignal]] | None = None,
    slippage_bps: float = 0,
    entry_window: int | None = None,
    missing_dates: dict[str, list[date]] | None = None,
) -> dict:
    cash = spec.initial_cash
    positions: dict[str, BacktestPosition] = {}
    last_close: dict[str, float] = {}
    realized_pnl = 0.0
    pending: dict[str, StrategySignal] = dict(initial_orders or {})
    trades: list[dict] = []
    skipped_orders: list[dict] = []
    signals: list[dict] = []
    indices = {code: {bar.trade_date: index for index, bar in enumerate(series)} for code, series in prices.items()}
    equity_curve = [{
        "date": sessions[0].isoformat(), "phase": "initial", "equity": cash, "cash": cash,
        "holdings_value": 0.0, "open_positions": 0,
    }]
    code_priority = {code: index for index, code in enumerate(spec.codes)}

    for current_date in sessions:
        # Stable sorting preserves yesterday's ranking for a selection study.
        orders = sorted(pending.items(), key=lambda item: (
            item[1].signal != "SELL", 0 if select_at_close else code_priority[item[0]],
        ))
        for code, signal in orders:
            position = positions.get(code)
            if signal.signal == "HOLD" or (signal.signal == "BUY" and position) or (signal.signal == "SELL" and not position):
                continue
            stock = stocks[code]
            index = indices[code].get(current_date)
            bar = prices[code][index] if index is not None else None
            price = float(bar.open_price or 0) if bar else 0.0
            if not isfinite(price):
                price = 0.0
            rejection = None
            if bar is None:
                rejection = PositionSizingServiceError("預定交易日缺少行情，原訊號不延後成交。", "missing_session")
            elif index < start_indices[code]:
                rejection = PositionSizingServiceError("此股票尚未進入保存的有效區間，未執行期初配置。", "outside_effective_interval")
            elif bar.trading_status not in {None, "tradable"}:
                rejection = PositionSizingServiceError("歷史資料標示當日不可交易。", "not_tradable")
            elif price <= 0:
                rejection = PositionSizingServiceError("缺少有效開盤價，未執行隔日開盤交易。", "missing_open_price")
            elif bar.volume is None:
                rejection = PositionSizingServiceError("成交量未提供，無法驗證可成交性。", "unknown_volume")
            elif bar.volume <= 0:
                rejection = PositionSizingServiceError("當日無成交量，無法成交。", "no_volume")
            elif signal.signal == "BUY" and len(positions) >= spec.max_open_positions:
                rejection = PositionSizingServiceError("已達最多持倉數量。", "position_limit")
            if rejection:
                skipped_orders.append(build_skipped_order(
                    current_date, code, stock.name, price if price > 0 else None, cash, rejection, side=signal.signal,
                ))
                continue

            open_price = price
            if slippage_bps:
                direction = 1 if signal.signal == 'BUY' else -1
                price *= 1 + direction * slippage_bps / 10_000
            if signal.signal == "BUY":
                try:
                    quantity = resolve_buy_quantity(
                        available_cash=min(cash, buy_budget_per_stock) if buy_budget_per_stock is not None else cash,
                        fill_price=price,
                        lot_size=settings.default_lot_size, fee_rate=settings.default_fee_rate,
                        position_sizing_mode=spec.position_sizing_mode,
                        buy_quantity=spec.lot_size, cash_allocation_pct=spec.cash_allocation_pct,
                    )
                except PositionSizingServiceError as exc:
                    skipped_orders.append(build_skipped_order(current_date, code, stock.name, price, cash, exc))
                    continue
                cost = calculate_buy_cost(price, quantity, settings.default_fee_rate)
                fee = round(cost - price * quantity, 2)
                cash -= cost
                positions[code] = BacktestPosition(quantity, cost, price, current_date)
                trades.append(build_trade_entry(
                    current_date, "BUY", price, quantity, signal.reason, code, stock.name,
                    signal_date=signal.trade_date,
                ))
                trades[-1].update(fee=fee, tax=0.0)
            elif position:
                amount = price * position.quantity
                fee = calculate_fee(amount, settings.default_fee_rate)
                tax = calculate_tax(amount, settings.default_tax_rate)
                proceeds = amount - fee - tax
                pnl = proceeds - position.entry_cost
                cash += proceeds
                realized_pnl += pnl
                trades.append(build_trade_entry(
                    current_date, "SELL", price, position.quantity, signal.reason, code, stock.name,
                    pnl=pnl, return_value=pnl / position.entry_cost, signal_date=signal.trade_date,
                ))
                trades[-1].update(fee=fee, tax=tax)
                del positions[code]
            if slippage_bps:
                trades[-1].update(open_price=open_price, fill_price=round(price, 6),
                                  slippage=round(abs(price - open_price) * trades[-1]['quantity'], 2))

        pending = {}
        for code in spec.codes:
            index = indices[code].get(current_date)
            if index is None or index < start_indices[code]:
                continue
            bar = prices[code][index]
            if bar.close_price is not None and isfinite(bar.close_price) and bar.close_price > 0:
                last_close[code] = float(bar.close_price)
            else:
                continue
            if evaluate is None:
                continue
            position = positions.get(code)
            start = max(0, index + 1 - entry_window) if entry_window else 0
            if missing_dates and (gaps := missing_dates[code]):
                # Count only gaps already known by this close, including in warmup.
                past = bisect_right(gaps, current_date)
                if past and gaps[past - 1] >= prices[code][start].trade_date:
                    continue
            signal = evaluate(code, prices[code][start:index + 1], position.strategy_context() if position else None)
            if signal is None:
                continue
            if select_at_close is None:
                signals.append({
                    "date": current_date.isoformat(), "stock_code": code,
                    "signal": signal.signal, "reason": signal.reason, "snapshot": signal.snapshot,
                })
            pending[code] = signal
        if select_at_close is not None:
            pending = select_at_close(current_date, pending, set(positions))

        holdings_value = sum(position.quantity * last_close.get(code, position.entry_price) for code, position in positions.items())
        equity_curve.append({
            "date": current_date.isoformat(), "phase": "close", "equity": round(cash + holdings_value, 2),
            "cash": round(cash, 2), "holdings_value": round(holdings_value, 2), "open_positions": len(positions),
        })

    is_portfolio = spec.portfolio_mode or len(spec.codes) > 1
    policy = daily_execution_policy(settings)
    policy['slippage_bps'] = slippage_bps
    if select_at_close is not None:
        policy.update(id='daily_rank_next_open_v1', version=1, order_priority='sells_first_then_close_rank',
                      label='收盤排名，次一交易日開盤模擬成交', rules=[
                          '收盤以當日資料篩選並排序。次一交易日開盤先賣後按名次買入，缺資料時拒單。',
                          '買價加滑價、賣價減滑價，依調整後的價格計算股數與費稅。',
                      ])
    return {
        "initial_cash": spec.initial_cash,
        "position_sizing_mode": spec.position_sizing_mode,
        "lot_size": spec.lot_size, "cash_allocation_pct": spec.cash_allocation_pct,
        "max_open_positions": spec.max_open_positions,
        "portfolio_codes": spec.codes if is_portfolio else [], "is_portfolio": is_portfolio,
        "execution_timing": "next_market_open", "timeline_version": 2,
        "execution_policy": policy,
        "final_equity": equity_curve[-1]["equity"], "final_cash": round(cash, 2),
        "realized_pnl": round(realized_pnl, 2),
        "open_position_quantity": sum(position.quantity for position in positions.values()),
        "open_position_count": len(positions),
        "trade_count": len(trades), "closed_trade_count": sum(trade["side"] == "SELL" for trade in trades),
        "equity_curve": equity_curve, "trades": trades, "skipped_orders": skipped_orders, "signals": signals,
        "open_positions": [{
            "stock_code": code, "stock_name": stocks[code].name, "quantity": position.quantity,
            "entry_price": round(position.entry_price, 2), "market_price": last_close.get(code, position.entry_price),
            "market_value": round(position.quantity * last_close.get(code, position.entry_price), 2),
            "entry_date": position.entry_date.isoformat(),
            "entry_cost": round(position.entry_cost, 2),
            "unrealized_pnl": round(position.quantity * last_close.get(code, position.entry_price) - position.entry_cost, 2),
        } for code, position in positions.items()],
    }
