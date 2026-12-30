from datetime import date
from math import floor

import pytest

from backend.db.session import get_session_factory
from backend.services.research.strategy_service import StrategyService
from backend.services.trading import position_sizing_service as sizing
from backend.services.trading.position_sizing_service import resolve_buy_quantity
from backend.strategies.base import StrategySignal
from backend.utils.fees import calculate_buy_cost


def test_resolve_buy_quantity_uses_cash_percent_to_fill_budget_with_odd_lot_remainder():
    quantity = resolve_buy_quantity(
        available_cash=1_000_000,
        fill_price=123.4,
        lot_size=1000,
        fee_rate=0.001425,
        position_sizing_mode="cash_percent",
        buy_quantity=1000,
        cash_allocation_pct=25,
    )

    assert quantity == 2023


def test_resolve_buy_quantity_uses_odd_lot_when_cash_percent_cannot_afford_full_lot():
    quantity = resolve_buy_quantity(
        available_cash=50_000,
        fill_price=800,
        lot_size=1000,
        fee_rate=0.001425,
        position_sizing_mode="cash_percent",
        buy_quantity=1000,
        cash_allocation_pct=10,
    )

    assert quantity == 6


def test_cash_percent_matches_descending_share_search_including_fee_boundaries():
    for cash in (1, 2.25, 101, 1000.95, 2500, 100_142):
        for price in (1.25, 10.5, 100, 770.7):
            for fee_rate in (0.0, 0.001425, 0.01):
                for percent in (1, 33.3, 100):
                    budget = cash * (percent / 100)
                    expected = next((q for q in range(floor(budget / price), 0, -1)
                                     if calculate_buy_cost(price, q, fee_rate) <= budget), None)
                    order = dict(
                        available_cash=cash, fill_price=price, fee_rate=fee_rate,
                        position_sizing_mode="cash_percent", cash_allocation_pct=percent,
                        lot_size=1000, buy_quantity=1000,
                    )
                    if expected is None:
                        with pytest.raises(sizing.PositionSizingServiceError) as error:
                            resolve_buy_quantity(**order)
                        assert error.value.reason_code == "insufficient_cash"
                    else:
                        assert resolve_buy_quantity(**order) == expected


def test_large_cash_percent_budget_finds_maximum_odd_lot_with_logarithmic_cost_checks(monkeypatch):
    budget, price, fee_rate = 1_000_000_000_000, 10.55, 0.001425
    checks = 0

    def cost(*args):
        nonlocal checks
        checks += 1
        assert checks <= floor(budget / price).bit_length()
        return calculate_buy_cost(*args)

    monkeypatch.setattr(sizing, "calculate_buy_cost", cost)
    quantity = resolve_buy_quantity(
        available_cash=budget, fill_price=price, fee_rate=fee_rate,
        position_sizing_mode="cash_percent", cash_allocation_pct=100,
        lot_size=1000, buy_quantity=1000,
    )
    assert quantity % 1000 != 0
    assert calculate_buy_cost(price, quantity, fee_rate) <= budget < calculate_buy_cost(price, quantity + 1, fee_rate)


def test_strategy_service_skips_buy_when_max_open_positions_reached():
    session = get_session_factory()()
    try:
        service = StrategyService(session)
        service._get_position = lambda user_id, code: None  # type: ignore[method-assign]
        service._count_open_positions = lambda user_id: 1  # type: ignore[method-assign]

        result = service._apply_signal_to_portfolio(
            user_id=1,
            code="2330",
            signal=StrategySignal(
                strategy_name="sma200_trend",
                signal="BUY",
                reason="entry",
                trade_date=date(2026, 3, 30),
                snapshot={},
            ),
            position_sizing_mode="fixed_shares",
            buy_quantity=1000,
            cash_allocation_pct=10,
            max_open_positions=1,
            twstock_client=object(),  # type: ignore[arg-type]
        )

        assert result.status == "SKIPPED"
        assert result.message == "Max open positions reached (1)."
    finally:
        session.close()
