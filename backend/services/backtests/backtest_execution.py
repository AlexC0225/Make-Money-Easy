from datetime import date

from backend.services.trading.position_sizing_service import PositionSizingServiceError


def build_skipped_order(
    trade_date: date, stock_code: str, stock_name: str, price: float | None,
    cash: float, error: PositionSizingServiceError, side: str = "BUY",
) -> dict:
    return {
        "date": trade_date.isoformat(),
        "stock_code": stock_code,
        "stock_name": stock_name,
        "side": side,
        "price": price,
        "available_cash": round(cash, 2),
        "reason_code": error.reason_code,
        "reason": (
            "可用資金不足以支付買入金額與手續費。"
            if error.reason_code == "insufficient_cash" else str(error)
        ),
    }

def build_trade_entry(
    trade_date: date,
    side: str,
    price: float,
    quantity: int,
    reason: str | None,
    stock_code: str,
    stock_name: str,
    pnl: float | None = None,
    return_value: float | None = None,
    signal_date: date | None = None,
) -> dict:
    payload = {
        "date": trade_date.isoformat(),
        "side": side,
        "price": round(price, 2),
        "quantity": quantity,
        "reason": reason,
        "stock_code": stock_code,
        "stock_name": stock_name,
    }
    if pnl is not None:
        payload["pnl"] = round(pnl, 2)
    if return_value is not None:
        payload["return"] = round(return_value, 6)
    if signal_date is not None:
        payload["signal_date"] = signal_date.isoformat()
    return payload

