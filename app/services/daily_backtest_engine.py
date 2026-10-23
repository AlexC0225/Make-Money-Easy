"""Advance daily backtests in open -> close -> signal order."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from app.config import Settings
from app.db.models.market_data import DailyPrice
from app.db.models.stock import Stock
from app.services.backtest_execution import build_skipped_order, build_trade_entry
from app.services.position_sizing_service import PositionSizingServiceError, resolve_buy_quantity
from app.strategies.base import StrategySignal
from app.utils.fees import calculate_buy_cost, calculate_fee, calculate_tax

if TYPE_CHECKING:
    from app.services.backtest_service import BacktestSpec


def run_next_open_single(
    spec: "BacktestSpec",
    stock: Stock,
    prices: list[DailyPrice],
    start_index: int,
    settings: Settings,
    evaluate: Callable[[list[DailyPrice], dict | None], StrategySignal],
) -> dict:
    cash = spec.initial_cash
    quantity = 0
    entry_cost = 0.0
    entry_price = 0.0
    entry_date = None
    realized_pnl = 0.0
    pending_signal: StrategySignal | None = None
    trades: list[dict] = []
    skipped_orders: list[dict] = []
    signals: list[dict] = []
    equity_curve = [{
        "date": prices[start_index].trade_date.isoformat(),
        "phase": "initial",
        "equity": spec.initial_cash,
        "cash": spec.initial_cash,
        "holdings_value": 0.0,
        "open_positions": 0,
    }]

    for index in range(start_index, len(prices)):
        current = prices[index]
        # Only the previous close's decision is eligible at this day's open.
        open_price = float(current.open_price or 0)
        if pending_signal is not None and pending_signal.signal in {"BUY", "SELL"} and open_price <= 0:
            skipped_orders.append(build_skipped_order(
                current.trade_date, stock.code, stock.name, None, cash,
                PositionSizingServiceError("缺少有效開盤價，未執行隔日開盤交易。", "missing_open_price"),
                side=pending_signal.signal,
            ))
        if pending_signal is not None and open_price > 0:
            if pending_signal.signal == "BUY" and quantity == 0:
                try:
                    buy_quantity = resolve_buy_quantity(
                        available_cash=cash, fill_price=open_price,
                        lot_size=settings.default_lot_size, fee_rate=settings.default_fee_rate,
                        position_sizing_mode=spec.position_sizing_mode,
                        buy_quantity=spec.lot_size, cash_allocation_pct=spec.cash_allocation_pct,
                    )
                except PositionSizingServiceError as exc:
                    skipped_orders.append(build_skipped_order(
                        current.trade_date, stock.code, stock.name, open_price, cash, exc,
                    ))
                else:
                    entry_cost = calculate_buy_cost(open_price, buy_quantity, settings.default_fee_rate)
                    cash -= entry_cost
                    quantity = buy_quantity
                    entry_price = open_price
                    entry_date = current.trade_date
                    trades.append(build_trade_entry(
                        current.trade_date, "BUY", open_price, quantity, pending_signal.reason,
                        stock.code, stock.name,
                        signal_date=pending_signal.trade_date,
                    ))
            elif pending_signal.signal == "SELL" and quantity > 0:
                amount = open_price * quantity
                proceeds = amount - calculate_fee(amount, settings.default_fee_rate) - calculate_tax(amount, settings.default_tax_rate)
                pnl = proceeds - entry_cost
                cash += proceeds
                realized_pnl += pnl
                trades.append(build_trade_entry(
                    current.trade_date, "SELL", open_price, quantity, pending_signal.reason,
                    stock.code, stock.name, pnl=pnl, return_value=pnl / entry_cost,
                    signal_date=pending_signal.trade_date,
                ))
                quantity = 0
                entry_cost = 0.0
                entry_price = 0.0
                entry_date = None

        # Today is complete before its signal is evaluated. No future bar is read.
        close_price = float(current.close_price or 0)
        position_context = (
            {"quantity": quantity, "entry_price": entry_price, "entry_date": entry_date}
            if quantity else None
        )
        signal = evaluate(prices[:index + 1], position_context)
        signals.append({
            "date": current.trade_date.isoformat(), "stock_code": stock.code,
            "signal": signal.signal, "reason": signal.reason, "snapshot": signal.snapshot,
        })
        equity_curve.append({
            "date": current.trade_date.isoformat(), "phase": "close",
            "equity": round(cash + quantity * close_price, 2),
            "cash": round(cash, 2), "holdings_value": round(quantity * close_price, 2),
            "open_positions": int(quantity > 0), "signal": signal.signal, "close": close_price,
        })
        pending_signal = signal

    final_close = float(prices[-1].close_price or 0)
    return {
        "initial_cash": spec.initial_cash,
        "position_sizing_mode": spec.position_sizing_mode,
        "lot_size": spec.lot_size, "cash_allocation_pct": spec.cash_allocation_pct,
        "max_open_positions": spec.max_open_positions,
        "portfolio_codes": [], "is_portfolio": False,
        "execution_timing": "next_market_open", "timeline_version": 2,
        "final_equity": equity_curve[-1]["equity"], "final_cash": round(cash, 2),
        "realized_pnl": round(realized_pnl, 2),
        "open_position_quantity": quantity, "open_position_count": int(quantity > 0),
        "trade_count": len(trades), "closed_trade_count": sum(trade["side"] == "SELL" for trade in trades),
        "equity_curve": equity_curve, "trades": trades, "skipped_orders": skipped_orders,
        "signals": signals,
        "open_positions": [{
            "stock_code": stock.code, "stock_name": stock.name, "quantity": quantity,
            "entry_price": round(entry_price, 2), "market_price": final_close,
            "market_value": round(quantity * final_close, 2), "entry_date": entry_date.isoformat(),
        }] if quantity and entry_date else [],
    }
