from math import floor

from backend.utils.fees import calculate_buy_cost

POSITION_SIZING_FIXED_SHARES = "fixed_shares"
POSITION_SIZING_CASH_PERCENT = "cash_percent"


class PositionSizingServiceError(Exception):
    def __init__(self, message: str, reason_code: str = "invalid_order") -> None:
        super().__init__(message)
        self.reason_code = reason_code


def resolve_buy_quantity(
    *,
    available_cash: float,
    fill_price: float,
    lot_size: int,
    fee_rate: float,
    position_sizing_mode: str,
    buy_quantity: int,
    cash_allocation_pct: float,
) -> int:
    if fill_price <= 0:
        raise PositionSizingServiceError("Unable to resolve a valid trade price from quote data.")
    if lot_size <= 0:
        raise PositionSizingServiceError("Lot size must be greater than zero.")

    if position_sizing_mode == POSITION_SIZING_FIXED_SHARES:
        if buy_quantity <= 0:
            raise PositionSizingServiceError("Buy quantity must be greater than zero.")
        if buy_quantity % lot_size != 0:
            raise PositionSizingServiceError(f"Quantity must be a multiple of {lot_size} shares.")
        if calculate_buy_cost(fill_price, buy_quantity, fee_rate) > available_cash:
            raise PositionSizingServiceError(
                "Insufficient available cash including transaction fees.", "insufficient_cash"
            )
        return buy_quantity

    if position_sizing_mode != POSITION_SIZING_CASH_PERCENT:
        raise PositionSizingServiceError(f"Unknown position sizing mode: {position_sizing_mode}")

    if cash_allocation_pct <= 0 or cash_allocation_pct > 100:
        raise PositionSizingServiceError("Cash allocation percent must be between 0 and 100.")

    allocation_budget = available_cash * (cash_allocation_pct / 100)
    budget = min(available_cash, allocation_budget)
    # Fees may rule out millions of shares at high budgets. The exact cost,
    # including minimum and rounded fees, increases monotonically by share.
    affordable = 0
    upper = floor(budget / fill_price)
    while affordable < upper:
        shares = (affordable + upper + 1) // 2
        if calculate_buy_cost(fill_price, shares, fee_rate) <= budget:
            affordable = shares
        else:
            upper = shares - 1

    if affordable:
        return affordable

    raise PositionSizingServiceError("Cash allocation is insufficient to buy any shares.", "insufficient_cash")
