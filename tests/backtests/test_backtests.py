from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.market.market_data_service import MarketDataService
from backend.services.research.strategy_service import StrategyService
from backend.strategies.base import StrategySignal


def _seed_backtest_stocks(codes: list[str]) -> None:
    session = get_session_factory()()
    try:
        # In the fixture calendar the 253rd trading day must be 2025-09-10.
        start_date = date(2024, 9, 20)
        default_industry = '半導體業'

        for stock_index, code in enumerate(codes):
            stock = Stock(
                code=code,
                name=f"Stock {code}",
                market="TSEC",
                industry=default_industry,
                is_active=True,
            )
            session.add(stock)
            session.flush()

            trade_date = start_date
            for offset in range(260):
                while trade_date.weekday() >= 5 or (trade_date.month, trade_date.day) == (1, 1):
                    trade_date += timedelta(days=1)
                close_price = 800.0 + (offset * (1.2 + (stock_index * 0.1)))
                volume = 150_000 + (offset * 100)
                session.add(
                    DailyPrice(
                        stock_id=stock.id,
                        trade_date=trade_date,
                        open_price=close_price - 2,
                        high_price=close_price + 6,
                        low_price=close_price - 6,
                        close_price=close_price,
                        volume=volume,
                        turnover=close_price * volume,
                        transaction_count=1_000 + offset,
                    )
                )
                trade_date += timedelta(days=1)

        session.commit()
    finally:
        session.close()


def test_run_backtest_creates_single_stock_result(client):
    _seed_backtest_stocks(["2330"])

    response = client.post(
        "/api/v1/backtests/run",
        json={
            "code": "2330",
            "strategy_name": "sma200_trend",
            "start_date": "2025-01-01",
            "end_date": "2025-08-28",
            "initial_cash": 1_000_000,
            "position_sizing_mode": "cash_percent",
            "lot_size": 1000,
            "cash_allocation_pct": 25,
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["stock_code"] == "2330"
    assert payload["is_portfolio"] is False
    assert payload["portfolio_codes"] == []
    assert payload["strategy_name"] == "sma200_trend"
    assert payload["result"]["initial_cash"] == 1_000_000
    assert payload["result"]["position_sizing_mode"] == "cash_percent"
    assert payload["result"]["cash_allocation_pct"] == 25
    assert payload["result"]["max_open_positions"] == 20

    list_response = client.get("/api/v1/backtests?limit=5")
    assert list_response.status_code == 200
    assert len(list_response.json()) == 1


def test_run_backtest_uses_warmup_history_before_selected_start_date(client):
    _seed_backtest_stocks(["2330"])

    response = client.post(
        "/api/v1/backtests/run",
        json={
            "code": "2330",
            "strategy_name": "sma200_trend",
            "start_date": "2025-07-20",
            "end_date": "2025-08-28",
            "initial_cash": 1_000_000,
            "position_sizing_mode": "cash_percent",
            "lot_size": 1000,
            "cash_allocation_pct": 25,
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["stock_code"] == "2330"
    # A Sunday start resolves to the next exchange session.
    assert payload["result"]["equity_curve"][0]["date"] == "2025-07-21"


def test_run_backtest_creates_portfolio_result(client):
    _seed_backtest_stocks(["2330", "2317"])

    response = client.post(
        "/api/v1/backtests/run",
        json={
            "code": "2330, 2317",
            "strategy_name": "sma200_trend",
            "start_date": "2025-01-01",
            "end_date": "2025-08-28",
            "initial_cash": 1_000_000,
            "position_sizing_mode": "cash_percent",
            "lot_size": 1000,
            "cash_allocation_pct": 20,
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["stock_code"] == "PORTFOLIO"
    assert payload["is_portfolio"] is True
    assert payload["portfolio_codes"] == ["2330", "2317"]
    assert payload["result"]["portfolio_codes"] == ["2330", "2317"]
    assert payload["result"]["is_portfolio"] is True
    assert payload["result"]["max_open_positions"] == 20
    assert "equity_curve" in payload["result"]
    assert [p['stock_code'] for p in payload['result']['open_positions']] == ['2330', '2317']


def test_run_backtest_uses_default_list_when_code_is_blank(client, market_clock):
    start, end = seed_trend_entry_history(('2330', '2317'))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)

    response = client.post(
        "/api/v1/backtests/run",
        json={
            "code": "",
            "strategy_name": "sma200_trend",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "initial_cash": 1_000_000,
            "position_sizing_mode": "cash_percent",
            "lot_size": 1000,
            "cash_allocation_pct": 20,
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["is_portfolio"] is True
    assert sorted(payload["portfolio_codes"]) == ["2317", "2330"]


def test_default_backtest_does_not_union_an_etf_watchlist(client, market_clock):
    start, end = seed_trend_entry_history(('2330',))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)

    bootstrap_response = client.post(
        "/api/v1/portfolio/bootstrap",
        json={
            "username": "backtest-user",
            "email": "backtest@example.com",
            "initial_cash": 1_000_000,
            "available_cash": 1_000_000,
            "positions": [],
        },
    )
    assert bootstrap_response.status_code == 200
    user_id = bootstrap_response.json()["user_id"]

    session = get_session_factory()()
    try:
        stock = Stock(
            code="0050",
            name="ETF 0050",
            market="TSEC",
            industry="ETF",
            is_active=True,
        )
        session.add(stock)
        session.flush()

        start_date = date(2025, 1, 1)
        for offset in range(260):
            trade_date = start_date + timedelta(days=offset)
            close_price = 120.0 + (offset * 0.2)
            volume = 1_000_000
            session.add(
                DailyPrice(
                    stock_id=stock.id,
                    trade_date=trade_date,
                    open_price=close_price - 1,
                    high_price=close_price + 2,
                    low_price=close_price - 2,
                    close_price=close_price,
                    volume=volume,
                    turnover=close_price * volume,
                    transaction_count=5_000 + offset,
                )
            )

        session.commit()
    finally:
        session.close()

    watchlist_response = client.post(
        "/api/v1/watchlist",
        json={"user_id": user_id, "code": "0050", "note": "watchlist only"},
    )
    assert watchlist_response.status_code == 201

    response = client.post(
        "/api/v1/backtests/run",
        json={
            "user_id": user_id,
            "code": "",
            "strategy_name": "sma200_trend",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "initial_cash": 1_000_000,
            "position_sizing_mode": "cash_percent",
            "lot_size": 1000,
            "cash_allocation_pct": 20,
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["is_portfolio"] is False
    assert payload['stock_code'] == '2330'
    assert payload["portfolio_codes"] == []


def test_run_backtest_respects_custom_max_open_positions(client, monkeypatch):
    _seed_backtest_stocks(["2330", "2317"])
    monkeypatch.setattr(
        StrategyService,
        "evaluate_strategy",
        lambda self, code, strategy_name, prices, position_context=None: StrategySignal(
            strategy_name=strategy_name,
            signal="BUY",
            reason="forced-entry",
            trade_date=prices[-1].trade_date,
            snapshot={},
        ),
    )

    response = client.post(
        "/api/v1/backtests/run",
        json={
            "code": "2330, 2317",
            "strategy_name": "sma200_trend",
            "start_date": "2025-01-01",
            "end_date": "2025-08-28",
            "initial_cash": 1_000_000,
            "position_sizing_mode": "cash_percent",
            "lot_size": 1000,
            "cash_allocation_pct": 20,
            "max_open_positions": 1,
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["result"]["max_open_positions"] == 1
    assert payload["result"]["trade_count"] == 1
    assert payload["result"]["open_position_count"] == 1


def test_concurrent_backtest_requests_keep_both_results_readable(client):
    from concurrent.futures import ThreadPoolExecutor
    from tests.backtests.test_backtest_funds import seed_trend_entry_history, run_trend_backtest

    start, end = seed_trend_entry_history()
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(run_trend_backtest, client, start, end, initial_cash=200_000) for _ in range(2)]
        results = [future.result(timeout=30) for future in futures]
    assert results[0]["id"] != results[1]["id"]
    assert results[0]["result"] == results[1]["result"]
    for result in results:
        saved = client.get(f"/api/v1/backtests/{result['id']}")
        assert saved.status_code == 200
        assert saved.json()["result"] == result["result"]


def test_run_backtest_handles_strategy_history_boundary_without_server_error(client):
    _seed_backtest_stocks(["2330"])

    response = client.post(
        "/api/v1/backtests/run",
        json={
            "code": "2330",
            "strategy_name": "momentum_12_1",
            "start_date": "2025-09-09",
            "end_date": "2025-09-16",
            "initial_cash": 1_000_000,
            "position_sizing_mode": "cash_percent",
            "lot_size": 1000,
            "cash_allocation_pct": 25,
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["stock_code"] == "2330"
    assert payload["result"]["equity_curve"][0]["date"] == "2025-09-10"
