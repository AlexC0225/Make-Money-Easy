from datetime import date, timedelta

import pytest

from backend.api.deps import get_twstock_client
from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from backend.schemas.stock import HistoricalPriceRead
from tests.market.test_daily_data_readiness import market_clock
from tests.backtests.test_backtest_preflight import request_payload
from tests.backtests.test_backtest_funds import seed_trend_entry_history

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


class HistoricalFeed:
    def get_stock_metadata(self, code):
        return dict(code=code, name='測試', industry='半導體', market='TSEC', is_active=True)

    def get_history_range(self, code, start_date, end_date):
        assert code == '2330'
        bars = []
        day = start_date
        while day <= end_date:
            if day.weekday() < 5 and (day.month, day.day) != (1, 1):
                bars.append(HistoricalPriceRead(trade_date=day, open_price=100, high_price=103, low_price=99,
                                                close_price=101, volume=2000000, turnover=202000000,
                                                transaction_count=10))
            day += timedelta(days=1)
        return bars


def test_preparing_a_short_interval_fetches_the_prior_199_sessions_without_creating_a_run(client, market_clock):
    client.app.dependency_overrides[get_twstock_client] = HistoricalFeed
    payload = request_payload('2025-10-08', '2025-10-10', '2330')
    assert not client.post('/api/v1/backtests/preflight', json=payload).json()['can_run']
    request = dict(code='2330', strategy_name='sma200_trend', start_date='2025-10-08', end_date='2025-10-10')
    response = client.post('/api/v1/backtests/prepare-history', json=request)
    assert response.status_code == 200, response.text
    assert response.json()['required_start'] == '2025-01-02'
    assert response.json()['through'] == '2025-10-09'
    assert response.json()['added'] == 201
    second = client.post('/api/v1/backtests/prepare-history', json=request).json()
    assert second['added'] == 0 and second['remaining'] == 0
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    assert report['can_run'] and report['effective_start'] == '2025-10-08'
    assert report['stocks'][0]['warmup_rows_before_start'] == 199
    assert client.get('/api/v1/backtests').json() == []


def test_older_missing_close_does_not_prevent_an_unrelated_experiment(client, market_clock):
    seed_trend_entry_history()
    with get_session_factory()() as db:
        db.query(DailyPrice).filter_by(trade_date=date(2025, 1, 2)).update({'close_price': None})
        db.commit()
    request = request_payload('2025-10-09', '2025-10-09', '2330')
    assert client.post('/api/v1/backtests/preflight', json=request).json()['can_run']
    result = client.post('/api/v1/backtests/run', json=request)
    assert result.status_code == 201, result.text
    assert result.json()['result']['effective_start'] == '2025-10-09'
    request['start_date'] = '2025-10-08'
    assert not client.post('/api/v1/backtests/preflight', json=request).json()['can_run']


def test_partial_month_retries_only_the_gap_and_preserves_existing_snapshots(client, market_clock):
    start, end = seed_trend_entry_history()
    payload = request_payload(start.isoformat(), end.isoformat(), '2330')
    request = {key: payload[key] for key in ('code', 'start_date', 'end_date', 'strategy_name')}
    saved = client.post('/api/v1/backtests/run', json=payload).json()
    candidate = client.post('/api/v1/strategies/candidate-batches',
                            json={'strategy_name': request['strategy_name'], 'codes': ['2330']}).json()
    paths = [f"/api/v1/backtests/{saved['id']}/snapshot",
             f"/api/v1/strategies/candidate-batches/{candidate['id']}/snapshot"]
    snapshots = [client.get(path).json() for path in paths]
    assert all(item['market']['2330']['prices'][-1]['trade_date'] == end.isoformat() for item in snapshots)
    with get_session_factory()() as db:
        db.query(DailyPrice).filter_by(trade_date=start).update({'close_price': None})
        db.query(DailyPrice).filter_by(trade_date=end).delete()
        db.commit()
    calls = []

    class PartialMonth(HistoricalFeed):
        def get_history_range(self, code, start_date, end_date):
            calls.append((start_date, end_date))
            bars = super().get_history_range(code, start_date, end_date)
            return bars[:1]

    client.app.dependency_overrides[get_twstock_client] = PartialMonth
    first = client.post('/api/v1/backtests/prepare-history', json=request).json()
    assert first['added'] == first['remaining'] == 1
    assert first['unavailable_months'] == ['2025-10']
    report = client.post('/api/v1/backtests/preflight', json=payload).json()['stocks'][0]
    assert report['status'] == 'limited' and report['missing_dates'] == [end.isoformat()]
    second = client.post('/api/v1/backtests/prepare-history', json=request).json()
    assert second['added'] == 1 and second['remaining'] == 0
    assert client.post('/api/v1/backtests/prepare-history', json=request).json()['added'] == 0
    assert calls == [(start, end), (end, end)]
    assert client.post('/api/v1/backtests/preflight', json=payload).json()['stocks'][0]['status'] == 'ready'
    assert [client.get(path).json() for path in paths] == snapshots


@pytest.mark.parametrize('empty_monthly_response', [True, False])
def test_concurrent_whole_market_import_prevents_individual_overwrites(
        client, market_clock, monkeypatch, empty_monthly_response):
    import twstock
    from backend.services.market.listed_history import ListedHistoryService
    from backend.services.market.twstock_client import TwStockClient

    start, end = seed_trend_entry_history()
    monkeypatch.setattr(twstock, 'codes', {'2330': twstock.codes['2330']})
    with get_session_factory()() as db:
        db.query(DailyPrice).filter_by(trade_date=end).delete()
        db.commit()

    class ExchangeFeed(TwStockClient):
        def _acquire_twse_slot(self):
            pass

        def get_listed_market_report(self, day, codes):
            assert day == end and codes == {'2330'}
            return {'2330': HistoricalFeed().get_history_range('2330', end, end)[0]}

    class MonthlyFeed(HistoricalFeed):
        def get_history_range(self, code, start_date, end_date):
            assert start_date == end_date == end
            with get_session_factory()() as db:
                run = ListedHistoryService(db, ExchangeFeed()).sync_batch(end, end)
                assert run.synced_rows == 1
            if empty_monthly_response:
                return []
            incoming = super().get_history_range(code, start_date, end_date)
            return [incoming[0].model_copy(update={'close_price': 102})]

    client.app.dependency_overrides[get_twstock_client] = MonthlyFeed
    request = dict(code='2330', strategy_name='sma200_trend',
                   start_date=start.isoformat(), end_date=end.isoformat())
    result = client.post('/api/v1/backtests/prepare-history', json=request).json()
    assert result['added'] == result['remaining'] == 0
    assert result['unavailable_months'] == []
    assert client.post('/api/v1/backtests/prepare-history', json=request).json() == result
    with get_session_factory()() as db:
        assert db.query(DailyPrice).filter_by(trade_date=end).one().close_price == 101


def test_preflight_and_repair_agree_on_future_confirmation_and_impossible_ohlc(client, market_clock):
    start, end = seed_trend_entry_history()
    with get_session_factory()() as db:
        db.query(DailyPrice).filter_by(trade_date=start).update({'high_price': 50})
        db.query(DailyPrice).filter_by(trade_date=end).update({
            'source_fetched_at': market_clock['now'] + timedelta(days=1)})
        db.commit()
    payload = request_payload(start.isoformat(), end.isoformat(), '2330')
    request = {key: payload[key] for key in ('code', 'start_date', 'end_date', 'strategy_name')}
    before = client.post('/api/v1/backtests/preflight', json=payload).json()['stocks'][0]
    assert before['invalid_price_dates'] == [start.isoformat()]
    assert before['unconfirmed_dates'] == [end.isoformat()]
    client.app.dependency_overrides[get_twstock_client] = HistoricalFeed
    result = client.post('/api/v1/backtests/prepare-history', json=request).json()
    assert result['added'] == 2 and result['remaining'] == 0
    assert client.post('/api/v1/backtests/preflight', json=payload).json()['stocks'][0]['status'] == 'ready'


@pytest.mark.parametrize('field', ['high_price', 'volume'])
def test_partial_twse_bar_is_checked_for_breakout_and_repaired(client, market_clock, field):
    start, end = seed_trend_entry_history()
    with get_session_factory()() as db:
        db.query(DailyPrice).filter_by(trade_date=start).update({field: None})
        db.commit()
    payload = request_payload(start.isoformat(), end.isoformat(), '2330')
    payload['strategy_name'] = 'donchian_20_10'
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    assert report['can_run'] == (field == 'volume')
    assert report['stocks'][0]['status'] == ('limited' if field == 'volume' else 'unavailable')
    client.app.dependency_overrides[get_twstock_client] = HistoricalFeed
    request = {key: payload[key] for key in ('code', 'start_date', 'end_date', 'strategy_name')}
    repaired = client.post('/api/v1/backtests/prepare-history', json=request).json()
    assert repaired['added'] == 1 and repaired['remaining'] == 0
    assert client.post('/api/v1/backtests/preflight', json=payload).json()['can_run']
    assert client.post('/api/v1/backtests/run', json=payload).status_code == 201
