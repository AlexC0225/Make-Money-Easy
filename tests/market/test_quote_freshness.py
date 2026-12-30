from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_daily_data_readiness import workspace_user
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from backend.services.market.twstock_client import TwStockClient


@pytest.fixture
def quote_source(monkeypatch, market_clock):
    market_clock['now'] = datetime(2026, 3, 30, 10, tzinfo=ZoneInfo('Asia/Taipei'))
    source = {'payload': {
        'success': True, 'timestamp': market_clock['now'].timestamp(),
        'info': {'name': 'TSMC', 'time': '2026-03-29 22:00:00'},
        'realtime': {'latest_trade_price': '100'},
    }}
    monkeypatch.setattr(TwStockClient, '_quote_cache', {})
    monkeypatch.setattr(TwStockClient, '_last_priced_quote_cache', {})
    monkeypatch.setattr(TwStockClient, 'REALTIME_PRICE_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(TwStockClient, 'REALTIME_LIMIT_MAX_REQUESTS', 1000)
    monkeypatch.setattr('backend.services.market.twstock_client.twstock.realtime.get', lambda _: source['payload'])
    return source


def test_fallback_keeps_old_price_time_and_exposes_new_retrieval_time(client, market_clock, quote_source):
    first = client.get('/api/v1/stocks/2330/quote?force_refresh=true')
    assert first.status_code == 200
    original = first.json()
    assert datetime.fromisoformat(original['price_as_of']) == market_clock['now']
    assert original['freshness_status'] == 'fresh'
    market_clock['now'] += timedelta(minutes=10)
    quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
    quote_source['payload']['realtime']['latest_trade_price'] = '-'
    fallback = client.get('/api/v1/stocks/2330/quote?force_refresh=true').json()
    assert fallback['latest_trade_price'] == 100
    assert fallback['latest_trade_price_source'] == 'cache'
    assert fallback['price_as_of'] == original['price_as_of']
    assert fallback['quote_time'] == original['quote_time']
    assert datetime.fromisoformat(fallback['observed_at']) == market_clock['now']
    assert fallback['price_age_seconds'] == 600
    assert fallback['freshness_status'] == 'stale'
    assert fallback['is_stale'] is True
    assert fallback['executable'] is False
    assert fallback['freshness_policy']['max_age_seconds'] == 120


def test_unknown_price_time_can_be_displayed_and_persisted_without_inventing_timestamp(client, market_clock, quote_source):
    quote_source['payload'].pop('timestamp')
    response = client.get('/api/v1/stocks/2330/quote?persist=true&force_refresh=true')
    assert response.status_code == 200, response.text
    quote = response.json()
    assert quote['latest_trade_price'] == 100
    assert quote['price_as_of'] is None
    assert quote['quote_time'] is None
    assert quote['freshness_status'] == 'unknown_time'
    assert quote['executable'] is False


def test_cached_snapshot_is_rechecked_against_current_clock_and_config(client, market_clock, quote_source, monkeypatch):
    from backend.config import get_settings

    first = client.get('/api/v1/stocks/2330/quote').json()
    monkeypatch.setenv('MME_QUOTE_MAX_AGE_SECONDS', '5')
    get_settings.cache_clear()
    market_clock['now'] += timedelta(seconds=6)
    cached = client.get('/api/v1/stocks/2330/quote').json()
    assert cached['observed_at'] == first['observed_at']
    assert cached['price_as_of'] == first['price_as_of']
    assert cached['price_age_seconds'] == 6
    assert cached['freshness_status'] == 'stale'
    assert cached['freshness_policy']['max_age_seconds'] == 5


@pytest.mark.parametrize('price', ['NaN', 'Infinity', '-1', '0'])
def test_invalid_source_price_is_unavailable_not_executable(client, quote_source, price):
    quote_source['payload']['realtime']['latest_trade_price'] = price
    response = client.get('/api/v1/stocks/2330/quote?force_refresh=true')
    assert response.status_code == 200
    assert response.json()['freshness_status'] == 'unavailable'
    assert response.json()['latest_trade_price'] is None
    assert response.json()['latest_trade_price_available'] is False
    assert response.json()['executable'] is False


@pytest.mark.parametrize('age,expected', [(0, 'fresh'), (120, 'fresh'), (121, 'stale'), (None, 'unknown_time'), (-1, 'future_time')])
@pytest.mark.parametrize('use_cache', [False, True])
def test_execution_checks_price_age_and_saves_its_policy(client, market_clock, quote_source, age, expected, use_cache):
    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end + timedelta(days=1), datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=10)
    quote_source['payload']['timestamp'] = (market_clock['now'] - timedelta(seconds=age)).timestamp() if age is not None else None
    if use_cache:
        assert client.get('/api/v1/stocks/2330/quote?force_refresh=true').status_code == 200
        quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
        quote_source['payload']['realtime']['latest_trade_price'] = '-'
        assert client.get('/api/v1/stocks/2330/quote?force_refresh=true').json()['latest_trade_price_source'] == 'cache'
    user_id = workspace_user(client)
    response = client.post('/api/v1/strategies/run', json={
        'user_id': user_id, 'code': '2330', 'strategy_name': 'connors_rsi2_long', 'execute_trade': True,
    })
    assert response.status_code == 200, response.text
    execution = response.json()['execution']
    applied = expected == 'fresh'
    assert execution['applied'] is applied
    assert execution['quote_evidence']['freshness_status'] == expected
    assert execution['quote_evidence']['latest_trade_price_source'] == ('cache' if use_cache else 'realtime')
    assert execution['quote_evidence']['freshness_policy']['id'] == 'paper_quote_age_v1'
    saved = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true').json()[0]
    assert saved['snapshot']['quote_evidence'] == execution['quote_evidence']
    trades = client.get(f'/api/v1/portfolio/trades?user_id={user_id}').json()
    assert len(trades) == (1 if applied else 0)
    if applied:
        assert trades[0]['quote_evidence'] == execution['quote_evidence']
    else:
        summary = client.get(f'/api/v1/portfolio?user_id={user_id}')
        assert summary.status_code == 200
        assert summary.json()['available_cash'] == 200_000


def test_legacy_quote_table_upgrade_preserves_prices_and_allows_unknown_time(client, quote_source):
    from fastapi.testclient import TestClient
    from backend.main import create_app
    from backend.db.session import get_engine, get_session_factory
    from backend.db.models.stock import Stock

    with get_session_factory()() as session:
        session.add(Stock(code='9999', name='Legacy', market='TSEC'))
        session.commit()
    with get_engine().begin() as connection:
        ddl = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE type='table' AND name='realtime_quotes'").scalar_one()
        indexes = list(connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name='realtime_quotes' AND sql IS NOT NULL").scalars())
        connection.exec_driver_sql('DROP TABLE realtime_quotes')
        old_ddl = '\n'.join(line for line in ddl.splitlines() if 'provenance_json' not in line).replace('quote_time DATETIME', 'quote_time DATETIME NOT NULL')
        connection.exec_driver_sql(old_ddl)
        for index in indexes:
            connection.exec_driver_sql(index)
        connection.exec_driver_sql("INSERT INTO realtime_quotes (stock_id,quote_time,latest_trade_price,best_bid_price_json,best_ask_price_json,best_bid_volume_json,best_ask_volume_json) VALUES (1,'2026-03-27 10:00:00',99,'[]','[]','[]','[]')")
        connection.exec_driver_sql('ALTER TABLE orders DROP COLUMN quote_evidence')
        connection.exec_driver_sql("DELETE FROM schema_revisions WHERE revision IN ('0004_quote_provenance','0005_order_quote_evidence','0006_nullable_quote_time')")
    quote_source['payload'].pop('timestamp')
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
        lookup = upgraded.get('/api/v1/stocks/search?q=9999')
        assert lookup.status_code == 200
        assert lookup.json()[0]['latest_price'] == 99
        unknown = upgraded.get('/api/v1/stocks/2330/quote?persist=true&force_refresh=true')
        assert unknown.status_code == 200, unknown.text
        assert unknown.json()['price_as_of'] is None
        assert unknown.json()['executable'] is False
