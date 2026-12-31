from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import run_trend_backtest, seed_trend_entry_history


def set_last_bar(trade_date, *, open_price, close_price):
    with get_session_factory()() as session:
        bar = session.query(DailyPrice).filter_by(trade_date=trade_date).one()
        bar.open_price = open_price
        bar.close_price = close_price
        bar.high_price = max(open_price or close_price, close_price) + 1
        bar.low_price = min(open_price or close_price, close_price) - 1
        session.commit()


def test_next_open_fill_changes_only_execution_day_equity(client):
    signal_date, execution_date = seed_trend_entry_history()
    set_last_bar(execution_date, open_price=110, close_price=120)

    created = run_trend_backtest(client, signal_date, execution_date, initial_cash=200_000)
    result = created["result"]
    assert result["signals"][0]["date"] == signal_date.isoformat()
    assert result["signals"][0]["signal"] == "BUY"

    signal_day = [point for point in result["equity_curve"] if point["date"] == signal_date.isoformat()][-1]
    assert signal_day["equity"] == 200_000
    assert signal_day["cash"] == 200_000
    assert signal_day["holdings_value"] == 0
    assert result["trades"][0]["date"] == execution_date.isoformat()
    assert result["trades"][0]["signal_date"] == signal_date.isoformat()
    assert result["trades"][0]["fee"] == 156
    assert result["equity_curve"][-1]["cash"] == 89_844
    assert result["trades"][0]["price"] == 110
    assert result["equity_curve"][-1]["date"] == execution_date.isoformat()
    assert result["equity_curve"][-1]["equity"] == 209_844
    assert result["final_equity"] == 209_844
    assert client.get(f"/api/v1/backtests/{created['id']}").json()["result"] == result


def test_equity_includes_initial_cash_and_final_close_without_a_future_fill(client):
    signal_date, execution_date = seed_trend_entry_history()
    result = run_trend_backtest(client, signal_date, signal_date, initial_cash=200_000)["result"]

    assert result["equity_curve"][0]["phase"] == "initial"
    assert result["equity_curve"][0]["equity"] == 200_000
    assert result["equity_curve"][-1]["phase"] == "close"
    assert result["equity_curve"][-1]["date"] == signal_date.isoformat()
    assert result["signals"][-1]["signal"] == "BUY"
    assert result["trades"] == []
    assert result["final_equity"] == result["equity_curve"][-1]["equity"]


def test_future_prices_cannot_change_prior_signals_trades_or_equity(client):
    signal_date, execution_date = seed_trend_entry_history()
    set_last_bar(execution_date, open_price=110, close_price=120)
    future_date = execution_date + timedelta(days=1)
    with get_session_factory()() as session:
        existing = session.query(DailyPrice).filter_by(trade_date=execution_date).one()
        session.add(DailyPrice(
            stock_id=existing.stock_id, trade_date=future_date,
            open_price=130, close_price=140, high_price=141, low_price=129, volume=100_000,
        ))
        session.commit()
    original = run_trend_backtest(client, signal_date, future_date, initial_cash=200_000)["result"]
    set_last_bar(future_date, open_price=80, close_price=70)
    changed = run_trend_backtest(client, signal_date, future_date, initial_cash=200_000)["result"]

    for key in ("signals", "trades", "equity_curve"):
        before = [item for item in original[key] if item["date"] <= execution_date.isoformat()]
        after = [item for item in changed[key] if item["date"] <= execution_date.isoformat()]
        assert before, f"The fixture must include a prior {key} observation"
        assert after == before
    assert original["final_equity"] != changed["final_equity"]


def test_saved_trades_explain_signal_date_separately_from_execution_date(client):
    signal_date, execution_date = seed_trend_entry_history()
    created = run_trend_backtest(client, signal_date, execution_date, initial_cash=200_000)
    saved = client.get(f"/api/v1/backtests/{created['id']}").json()["result"]

    assert saved["trades"][0]["signal_date"] == signal_date.isoformat()
    assert saved["trades"][0]["date"] == execution_date.isoformat()
    assert saved["execution_timing"] == "next_market_open"


def test_missing_open_does_not_use_a_close_that_is_still_in_the_future(client):
    signal_date, execution_date = seed_trend_entry_history()
    set_last_bar(execution_date, open_price=None, close_price=120)
    result = run_trend_backtest(client, signal_date, execution_date, initial_cash=200_000)["result"]

    assert result["trades"] == []
    assert result["final_cash"] == 200_000
    assert result["skipped_orders"][0]["reason_code"] == "missing_open_price"
    assert result["skipped_orders"][0]["price"] is None
from datetime import timedelta
