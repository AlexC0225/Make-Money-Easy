from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.models.strategy import BacktestResult
from backend.db.session import get_session_factory


def seed_trend_entry_history(codes=("2330",), *, closes=None):
    """The final two closes exceed their respective 200-day averages."""
    if closes is None:
        closes = [90.0] * 197 + [102.0, 101.0, 100.0, 100.0]
    dates = []
    current = date(2025, 1, 2)
    while len(dates) < len(closes):
        if current.weekday() < 5 and (current.month, current.day) != (1, 1):
            dates.append(current)
        current += timedelta(days=1)

    with get_session_factory()() as session:
        for code in codes:
            stock = Stock(code=code, name=f"Stock {code}", market="TSEC", industry="TEST")
            session.add(stock)
            session.flush()
            for trade_date, close in zip(dates, closes):
                session.add(DailyPrice(
                    source_fetched_at=datetime.combine(trade_date, time(18), ZoneInfo('Asia/Taipei')).astimezone(timezone.utc),
                    stock_id=stock.id,
                    trade_date=trade_date,
                    open_price=close,
                    high_price=close + 1,
                    low_price=close - 1,
                    close_price=close,
                    volume=2_000_000,
                    turnover=close * 2_000_000,
                    transaction_count=1_000,
                ))
        session.commit()
    return dates[-2], dates[-1]


def run_trend_backtest(client, start, end, *, initial_cash, codes="2330", mode="fixed_shares"):
    response = client.post("/api/v1/backtests/run", json={
        "code": codes,
        "strategy_name": "sma200_trend",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "initial_cash": initial_cash,
        "position_sizing_mode": mode,
        "lot_size": 1000,
        "cash_allocation_pct": 100,
    })
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("codes", [("2330",), ("2330", "2317")])
@pytest.mark.parametrize("initial_cash", [10_000, 100_000, 100_141])
def test_backtest_does_not_buy_more_shares_than_cash_can_cover(client, codes, initial_cash):
    start, end = seed_trend_entry_history(codes)

    result = run_trend_backtest(client, start, end, initial_cash=initial_cash, codes=",".join(codes))["result"]

    assert result["trades"] == []
    assert result["open_position_quantity"] == 0
    assert result["final_equity"] == initial_cash
    assert result["final_cash"] == initial_cash
    assert len(result["skipped_orders"]) == len(codes)
    assert all(order["reason_code"] == "insufficient_cash" for order in result["skipped_orders"])


@pytest.mark.parametrize("codes", [("2330",), ("2330", "2317")])
def test_backtest_can_spend_exact_cash_including_fee(client, codes):
    start, end = seed_trend_entry_history(codes)
    result = run_trend_backtest(client, start, end, initial_cash=100_142, codes=",".join(codes))["result"]

    assert len(result["trades"]) == 1
    assert result["trades"][0]["quantity"] == 1000
    assert result["final_cash"] == 0
    assert result["final_equity"] == 100_000
    assert len(result["skipped_orders"]) == len(codes) - 1


@pytest.mark.parametrize("codes", [("2330",), ("2330", "2317")])
@pytest.mark.parametrize("initial_cash, expected_quantity, expected_cash", [(100, 0, 100), (101, 1, 0), (100_000, 998, 58)])
def test_cash_allocation_reserves_fees_before_buying(client, codes, initial_cash, expected_quantity, expected_cash):
    start, end = seed_trend_entry_history(codes)
    result = run_trend_backtest(
        client, start, end, initial_cash=initial_cash, codes=",".join(codes), mode="cash_percent"
    )["result"]

    assert sum(trade["quantity"] for trade in result["trades"]) == expected_quantity
    assert result["final_cash"] == expected_cash
    assert len(result["skipped_orders"]) == len(codes) - bool(expected_quantity)


def test_backtest_keeps_unaffordable_order_reason_in_saved_result(client):
    start, end = seed_trend_entry_history()
    created = run_trend_backtest(client, start, end, initial_cash=100_000)

    response = client.get(f"/api/v1/backtests/{created['id']}")
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["trades"] == []
    assert result["final_equity"] == 100_000
    assert result["skipped_orders"] == [{
        "date": end.isoformat(),
        "stock_code": "2330",
        "stock_name": "Stock 2330",
        "side": "BUY",
        "price": 100.0,
        "available_cash": 100_000.0,
        "reason_code": "insufficient_cash",
        "reason": "可用資金不足以支付買入金額與手續費。",
    }]


def seed_breakout_entry_history(codes=("2330",)):
    start = date(2025, 1, 2)
    with get_session_factory()() as session:
        for code in codes:
            stock = Stock(code=code, name=f"Stock {code}", market="TSEC", industry="TEST")
            session.add(stock)
            session.flush()
            trade_date = start
            for offset in range(61):
                while trade_date.weekday() >= 5:
                    trade_date += timedelta(days=1)
                close = 40.0 + offset if offset < 59 else 100.0
                session.add(DailyPrice(
                    stock_id=stock.id, trade_date=trade_date, open_price=close,
                    close_price=close, high_price=close + 1, low_price=close - 1,
                    volume=100_000 + offset * 10_000,
                ))
                if offset == 59:
                    signal_date = trade_date
                end = trade_date
                trade_date += timedelta(days=1)
        session.commit()
    return signal_date, end


@pytest.mark.parametrize("codes", [("2330",), ("2330", "2317")])
def test_breakout_uses_next_open_and_the_same_cash_limit(client, codes):
    start, end = seed_breakout_entry_history(codes)
    payload = {
        "code": ",".join(codes), "strategy_name": "donchian_20_10",
        "start_date": start.isoformat(), "end_date": end.isoformat(),
        "initial_cash": 100_000, "position_sizing_mode": "fixed_shares", "lot_size": 1000,
    }
    rejected = client.post("/api/v1/backtests/run", json=payload)
    assert rejected.status_code == 201
    result = rejected.json()["result"]
    assert result["trades"] == []
    assert result["final_cash"] == 100_000
    assert {order["stock_code"] for order in result["skipped_orders"]} == set(codes)

    accepted = client.post("/api/v1/backtests/run", json={**payload, "initial_cash": 100_142})
    assert accepted.status_code == 201
    assert len(accepted.json()["result"]["trades"]) == 1
    assert accepted.json()["result"]["final_cash"] == 0
    assert accepted.json()["result"]["trades"][0]["date"] == end.isoformat()


def seed_legacy_backtest(owner_id=1):
    """Persist the pre-diagnostics result format as an existing historical record."""
    with get_session_factory()() as session:
        stock = session.query(Stock).filter_by(code="2330").one()
        row = BacktestResult(
            owner_id=owner_id,
            stock_id=stock.id, strategy_name="sma200_trend",
            start_date=date(2025, 1, 2), end_date=date(2025, 1, 3),
            result_json={
                "initial_cash": 10_000, "final_equity": 10_000, "realized_pnl": 0,
                "open_position_quantity": 0, "trade_count": 0, "closed_trade_count": 0,
                "trades": [], "equity_curve": [],
            },
        )
        session.add(row)
        session.commit()
        return row.id


def test_legacy_backtest_remains_readable_without_fabricated_diagnostics(client):
    seed_trend_entry_history()
    result_id = seed_legacy_backtest()
    response = client.get(f"/api/v1/backtests/{result_id}")
    assert response.status_code == 200
    assert response.json()["result"]["final_equity"] == 10_000
    assert "skipped_orders" not in response.json()["result"]
