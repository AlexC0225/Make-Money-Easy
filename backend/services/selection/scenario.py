"""Hypothetical position sizing. There is deliberately no order or portfolio write."""
from decimal import Decimal

from backend.config import get_settings
from backend.services.portfolio import personal_assets
from backend.services.portfolio.simulation_cash import personal_cash
from backend.services.trading.position_sizing_service import PositionSizingServiceError, resolve_buy_quantity
from backend.utils.fees import calculate_fee


def size_scenario(owner, currency, budget, price, expected_cash):
    cash, context = personal_cash(owner, currency, expected_cash=expected_cash)
    sync = personal_assets.sync_attempt(context)
    if context['stale'] or (sync and (sync['failed'] or sync['status'] == 'unknown')):
        raise personal_assets.AssetError('請先核對最近的試算表同步狀態，暫停以舊餘額試算。')
    budget = min(cash, budget)
    rate = 0 if currency == 'USD' else get_settings().default_fee_rate
    if currency == 'USD':
        quantity = int(Decimal(str(budget)) // Decimal(str(price)))
        fee = 0
    else:
        try:
            quantity = resolve_buy_quantity(available_cash=budget, fill_price=price, fee_rate=rate, lot_size=1,
                                            position_sizing_mode='cash_percent', buy_quantity=0,
                                            cash_allocation_pct=100)
        except PositionSizingServiceError as exc:
            if exc.reason_code != 'insufficient_cash':
                raise
            quantity = 0
        fee = calculate_fee(price * quantity, rate) if quantity else 0
    cost = Decimal(str(price)) * quantity + fee
    return dict(cash=cash, context=context, budget=budget, price=price, fee_rate=rate, fee=fee,
                quantity=quantity, cost=float(cost), remaining=float(Decimal(str(cash)) - cost))
