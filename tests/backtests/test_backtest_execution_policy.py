import pytest
from datetime import timedelta

from backend.db.models.market_data import DailyPrice
from backend.db.models.strategy import BacktestResult
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.db.session import get_engine
from backend.main import create_app
from fastapi.testclient import TestClient
from tests.backtests.test_backtest_funds import seed_legacy_backtest, seed_trend_entry_history


def run_policy_backtest(client, start, end, *, codes="2330", portfolio=False, strategy="sma200_trend"):
    response = client.post("/api/v1/backtests/run", json={
        "code": codes, "strategy_name": strategy,
        "start_date": start.isoformat(), "end_date": end.isoformat(),
        "initial_cash": 200_000, "lot_size": 1000, "portfolio_mode": portfolio,
    })
    assert response.status_code == 201, response.text
    return response.json()


def test_single_stock_and_single_member_portfolio_use_identical_execution(client):
    start, end = seed_trend_entry_history()
    single = run_policy_backtest(client, start, end)
    portfolio = run_policy_backtest(client, start, end, portfolio=True)

    assert portfolio["is_portfolio"] is True
    assert portfolio["portfolio_codes"] == ["2330"]
    assert single["is_portfolio"] is False
    policy = single["result"]["execution_policy"]
    assert policy["currency"] == "TWD" and policy["calendar"] == "TWSE"
    assert policy["execution_timing"] == "next_market_open" and policy["slippage_bps"] == 0
    assert policy == single["experiment"]["execution_policy"]
    for key in ("trades", "skipped_orders", "equity_curve", "final_cash", "final_equity", "execution_policy"):
        assert portfolio["result"][key] == single["result"][key]
    assert single["result"]["trades"], "Compare real fills, not two empty reports"


@pytest.mark.parametrize("codes", [("2330",), ("2330", "2317")])
@pytest.mark.parametrize("volume", [0, None])
def test_no_fill_when_daily_volume_cannot_support_a_trade(client, codes, volume):
    start, end = seed_trend_entry_history(codes)
    with get_session_factory()() as session:
        for bar in session.query(DailyPrice).filter_by(trade_date=end):
            bar.volume = volume
        session.commit()
    result = run_policy_backtest(client, start, end, codes=",".join(codes))["result"]
    assert result["trades"] == []
    assert result["final_cash"] == 200_000
    assert {order["reason_code"] for order in result["skipped_orders"]} == {"no_volume" if volume == 0 else "unknown_volume"}
    assert len(result["skipped_orders"]) == len(codes)


@pytest.mark.parametrize("codes", [("2330",), ("2330", "2317")])
def test_dated_suspension_blocks_fills_without_using_current_stock_status(client, codes):
    start, end = seed_trend_entry_history(codes)
    with get_session_factory()() as session:
        for bar in session.query(DailyPrice).filter_by(trade_date=end):
            bar.trading_status = "suspended"
        session.commit()
    result = run_policy_backtest(client, start, end, codes=",".join(codes))["result"]
    assert result["trades"] == []
    assert result["final_cash"] == 200_000
    assert {order["reason_code"] for order in result["skipped_orders"]} == {"not_tradable"}


def test_existing_workspace_upgrades_without_losing_prices_or_backtests(client):
    start, end = seed_trend_entry_history()
    previous = run_policy_backtest(client, start, end)
    with get_engine().begin() as connection:
        connection.exec_driver_sql("ALTER TABLE daily_prices DROP COLUMN trading_status")
        connection.exec_driver_sql("DROP TABLE schema_revisions")
    for _ in range(2):
        with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
            saved = upgraded.get(f"/api/v1/backtests/{previous['id']}")
            assert saved.status_code == 200
            assert saved.json()["result"] == previous["result"]
            assert run_policy_backtest(upgraded, start, end)["result"]["trades"] == previous["result"]["trades"]


def test_legacy_same_close_result_is_labeled_without_recomputing_it(client):
    seed_trend_entry_history()
    result_id = seed_legacy_backtest()
    with get_session_factory()() as session:
        row = session.get(BacktestResult, result_id)
        row.strategy_name = "hybrid_tw_strategy"
        original = {**row.result_json, "final_equity": 12_345}
        row.result_json = original
        session.commit()
    saved = client.get(f"/api/v1/backtests/{result_id}").json()
    assert saved["result"] == original
    assert saved["execution_policy_status"] == "legacy_same_close"
    assert "理想化" in saved["execution_policy_notice"]
    assert "同收盤" in saved["execution_policy_notice"]


def test_portfolio_sells_before_using_proceeds_for_another_entry(client):
    start, buy_date = seed_trend_entry_history(("2330", "2317"))
    exit_date = buy_date + timedelta(days=1)
    with get_session_factory()() as session:
        bars = session.query(DailyPrice).filter_by(trade_date=buy_date).all()
        for bar in bars:
            is_first = bar.stock.code == "2330"
            bar.close_price = 80 if is_first else 100
            bar.low_price = bar.close_price - 1
            session.add(DailyPrice(
                stock_id=bar.stock_id, trade_date=exit_date,
                open_price=110 if is_first else 100, close_price=120 if is_first else 100,
                high_price=121, low_price=99, volume=100_000,
            ))
        session.commit()
    response = client.post("/api/v1/backtests/run", json={
        "code": "2330,2317", "strategy_name": "sma200_trend",
        "start_date": start.isoformat(), "end_date": exit_date.isoformat(),
        "initial_cash": 100_142, "lot_size": 1000, "max_open_positions": 1,
    })
    assert response.status_code == 201
    result = response.json()["result"]
    assert [(trade["stock_code"], trade["side"]) for trade in result["trades"]] == [
        ("2330", "BUY"), ("2330", "SELL"), ("2317", "BUY"),
    ]
    assert result["final_cash"] == 9_372
    assert all(point["cash"] >= 0 for point in result["equity_curve"])


def test_portfolio_rejects_missing_bar_instead_of_delaying_old_signal(client):
    start, missing_date = seed_trend_entry_history(("2330", "2317"))
    end = missing_date + timedelta(days=1)
    with get_session_factory()() as session:
        for bar in session.query(DailyPrice).filter_by(trade_date=missing_date).all():
            session.add(DailyPrice(
                stock_id=bar.stock_id, trade_date=end,
                open_price=110, close_price=110, high_price=111, low_price=109, volume=100_000,
            ))
            if bar.stock.code == "2330":
                session.delete(bar)
        session.commit()
    result = run_policy_backtest(client, start, end, codes="2330,2317")["result"]
    assert all(trade["stock_code"] != "2330" for trade in result["trades"])
    assert result["skipped_orders"][0]["reason_code"] == "missing_session"
    assert result["skipped_orders"][0]["date"] == missing_date.isoformat()


@pytest.mark.parametrize("codes", [("2330",), ("2330", "2317")])
def test_missing_exchange_session_for_entire_universe_never_delays_orders(client, codes, monkeypatch):
    from backend.services.market.trading_calendar_service import TradingCalendarService

    start, missing = seed_trend_entry_history(codes)
    end = missing + timedelta(days=1)
    with get_session_factory()() as db:
        for bar in db.query(DailyPrice).filter_by(trade_date=missing):
            bar.trade_date = end
        db.commit()
    original = run_policy_backtest(client, start, end, codes=",".join(codes))
    result = original["result"]
    assert result["trades"] == []
    assert [(order["date"], order["reason_code"]) for order in result["skipped_orders"]] == [
        (missing.isoformat(), "missing_session") for _ in codes
    ]
    path = f"/api/v1/backtests/{original['id']}"
    sessions = [day.isoformat() for day in (start, missing, end)]
    assert client.get(path + "/snapshot").json()["sessions"] == sessions
    assert {entry["date"] for entry in result["signals"]} == {start.isoformat()}
    for study in (result, result["benchmark"]):
        assert [point["date"] for point in study["equity_curve"][1:]] == sessions
    # A change to the live calendar must not affect the captured experiment.
    monkeypatch.setattr(TradingCalendarService, "confirmed_closures", lambda self, days: set(days))
    assert client.post(path + "/rerun").json()["result"] == result
    changed = run_policy_backtest(client, start, end, codes=",".join(codes))
    assert changed["result"]["trades"]
    assert changed["data_version"] != original["data_version"]


def test_last_session_missing_still_rejects_the_pending_order(client):
    start, missing = seed_trend_entry_history()
    with get_session_factory()() as db:
        db.query(DailyPrice).filter_by(trade_date=missing).delete()
        db.commit()
    result = run_policy_backtest(client, start, missing)["result"]
    assert result["trades"] == []
    assert result["skipped_orders"][0]["date"] == missing.isoformat()
    assert result["skipped_orders"][0]["reason_code"] == "missing_session"


def test_sma_restarts_after_missing_day_and_uses_only_prices_known_at_that_close(client):
    closes = [90] * 199 + [100, 100] + [90] * 199 + [105, 105, 105]
    seed_trend_entry_history(closes=closes)
    with get_session_factory()() as db:
        rows = db.query(DailyPrice).order_by(DailyPrice.trade_date).all()
        dates = [bar.trade_date for bar in rows]
        db.delete(rows[200])
        db.commit()
    original = run_policy_backtest(client, dates[199], dates[401])["result"]
    assert [signal["date"] for signal in original["signals"]] == [
        dates[i].isoformat() for i in (199, 400, 401)
    ]
    assert [trade["date"] for trade in original["trades"]] == [dates[401].isoformat()]
    assert original["trades"][0]["signal_date"] == dates[400].isoformat()
    with get_session_factory()() as db:
        last = db.query(DailyPrice).filter_by(trade_date=dates[402]).one()
        last.close_price = last.low_price = 40
        db.commit()
    extended = run_policy_backtest(client, dates[199], dates[402])["result"]
    assert extended["signals"][:-1] == original["signals"]
    assert extended["equity_curve"][:-1] == original["equity_curve"]


def test_strategy_catalog_distinguishes_daily_backtest_from_live_paper_fills(client):
    response = client.get("/api/v1/strategies/catalog")
    assert response.status_code == 200
    for strategy in response.json():
        assert strategy["execution_timing"] == "next_market_open"
        assert strategy["paper_execution_policy"]["execution_timing"] == "current_quote"
        assert "不可直接對照" in strategy["paper_execution_policy"]["comparison_note"]


@pytest.mark.parametrize("price", [None, 0, float("inf")])
def test_invalid_portfolio_open_never_falls_back_to_close(client, price):
    start, end = seed_trend_entry_history(("2330", "2317"))
    with get_session_factory()() as session:
        for bar in session.query(DailyPrice).filter_by(trade_date=end):
            bar.open_price = price
        session.commit()
    original = run_policy_backtest(client, start, end, codes="2330,2317")
    result = original['result']
    assert result["trades"] == []
    assert result["final_cash"] == 200_000
    assert all(order["price"] is None and order["reason_code"] == "missing_open_price" for order in result["skipped_orders"])
    replay = client.post(f"/api/v1/backtests/{original['id']}/rerun")
    assert replay.status_code == 201, replay.text
    assert replay.json()['result'] == result
    if price == float('inf'):
        snapshot = client.get(f"/api/v1/backtests/{original['id']}/snapshot").json()
        bar = snapshot['market']['2330']['prices'][-1]
        assert bar['open_price'] is None
        assert bar['non_finite_values'] == {'open_price': 'inf'}


def test_current_inactive_stock_does_not_rewrite_historical_tradability(client):
    start, end = seed_trend_entry_history()
    with get_session_factory()() as session:
        session.query(Stock).filter_by(code="2330").one().is_active = False
        session.commit()
    result = run_policy_backtest(client, start, end)["result"]
    assert len(result["trades"]) == 1


def test_source_trading_status_survives_sync_and_an_unspecified_refresh(client):
    from backend.api.deps import get_twstock_client
    from backend.schemas.stock import HistoricalPriceRead

    start, end = seed_trend_entry_history()
    records = [HistoricalPriceRead(
        trade_date=end, open_price=100, close_price=100, high_price=101, low_price=99,
        volume=100_000, trading_status="suspended",
    )]

    class MarketSource:
        def get_stock_metadata(self, code):
            return {"code": code, "name": "Stock 2330", "market": "TSEC", "industry": "TEST"}

        def get_history(self, **kwargs):
            return records

    client.app.dependency_overrides[get_twstock_client] = MarketSource
    for status in ("suspended", None):
        records[0] = records[0].model_copy(update={"trading_status": status})
        synced = client.post(f"/api/v1/stocks/2330/sync?year={end.year}&month={end.month}")
        assert synced.status_code == 200
        history = client.get(f"/api/v1/stocks/2330/history-range?start_date={end}&end_date={end}")
        assert history.status_code == 200
        assert history.json()["prices"][0]["trading_status"] == "suspended"
        result = run_policy_backtest(client, start, end)["result"]
        assert result["trades"] == []
        assert result["skipped_orders"][0]["reason_code"] == "not_tradable"
