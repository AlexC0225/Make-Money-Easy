from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests
import twstock
from sqlalchemy import delete, select

from backend.config import get_settings
from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.models.watchlist import WatchlistItem
from backend.db.session import get_session_factory
from backend.jobs.scheduler import build_scheduler
from backend.services.market import daily_data_readiness
from backend.services.market.trading_calendar_service import TradingCalendarService
from backend.services.market.twstock_client import TwStockClient

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)

@pytest.fixture
def market(client, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), 'job_log_dir', str(tmp_path / 'logs'))
    monkeypatch.setattr(twstock, 'codes', {code: twstock.codes[code] for code in ['2317', '2330']})
    stub = {
        'now': datetime(2025, 10, 10, 18, 5, tzinfo=ZoneInfo('Asia/Taipei')),
        'reports': [], 'months': [], 'slots': [], 'fail': {}, 'rows': {},
    }
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: stub['now'])
    monkeypatch.setattr(TwStockClient, '_acquire_twse_slot', lambda self: stub['slots'].append(True))
    calendar = requests.get

    class Report:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self.payload

    def get(url, params, timeout):
        assert timeout
        if url == TradingCalendarService.HOLIDAY_API_URL:
            return calendar(url, params=params, timeout=timeout)
        day = params['date']
        if url == TradingCalendarService.SESSIONS_API_URL:
            stub['months'].append(day)
            return calendar(url, params=params, timeout=timeout)
        assert url.endswith('/MI_INDEX') and params['type'] == 'ALLBUT0999', url
        stub['reports'].append(day)
        fields = ['證券代號', '開盤價', '最高價', '最低價', '收盤價', '成交股數', '成交金額', '成交筆數']
        rows = [[code, '100.00', '101.0', '99.0', '100.50', '2,000,000', '201,000,000', '1,234']
                for code in twstock.codes]
        table = {'fields': fields, 'data': stub['rows'].get(day, rows)}
        payload = {'stat': 'OK', 'date': day, 'tables': [table]}
        if day in stub['fail']:
            stub['fail'][day](payload)
        return Report(payload)

    monkeypatch.setattr(requests, 'get', get)
    return stub


def scheduled_job(limit=2):
    settings = get_settings()
    settings.listed_history_batch_days = limit
    job = build_scheduler().get_job('sync-listed-history')
    assert job and job.max_instances == 1 and job.coalesce
    return job.func()


def test_cold_start_resumes_from_missing_days_and_checks_new_listing(client, market):
    run = scheduled_job()
    assert market['reports'] == ['20251010', '20251009']
    assert len(market['slots']) >= len(market['reports']) + len(market['months'])
    progress = client.get(f"/api/v1/jobs/sync/progress/{run['run_id']}").json()
    assert progress['status'] == 'completed'
    assert progress['job_name'] == 'sync-listed-history'
    assert progress['total_codes'] == progress['completed_codes'] == 2
    assert progress['synced_rows'] == 4
    assert [item['code'] for item in progress['results']] == ['2025-10-10', '2025-10-09']
    assert client.get('/api/v1/stocks/2330/readiness').json()['ready']
    with get_session_factory()() as db:
        bar = db.scalars(select(DailyPrice)).first()
        assert (bar.volume, bar.turnover, bar.transaction_count) == (2000000, 201000000, 1234)
        bar.trading_status = 'suspended'
        db.commit()
    scheduled_job()
    assert market['reports'][-2:] == ['20251008', '20251007']
    twstock.codes['9876'] = twstock.codes['2330']._replace(code='9876', start='2025/10/10')
    scheduled_job()
    assert market['reports'][-2:] == ['20251010', '20251006']
    assert client.get('/api/v1/stocks/9876/readiness').json()['ready']
    with get_session_factory()() as db:
        assert db.get(DailyPrice, bar.id).trading_status == 'suspended'
        db.execute(delete(DailyPrice).where(DailyPrice.trade_date == date(2025, 10, 8)))
        db.commit()
    scheduled_job()
    assert market['reports'][-2:] == ['20251008', '20251003']


@pytest.mark.parametrize('damage', [
    lambda report: report.update(date='20251009'),
    lambda report: report['tables'][0].update(title='114年10月09日 每日收盤行情'),
    lambda report: report.update(stat='not ready'),
    lambda report: report['tables'].append(report['tables'][0]),
    lambda report: report['tables'][0]['data'].pop(),
    lambda report: report['tables'][0]['data'].append(report['tables'][0]['data'][0]),
    lambda report: report['tables'][0]['data'][1].pop(),
    lambda report: report['tables'][0]['data'][1].__setitem__(4, 'NaN'),
    lambda report: report['tables'][0]['data'][1].__setitem__(5, '-10'),
    lambda report: report['tables'][0]['data'][1].__setitem__(3, '200.00'),
])
def test_invalid_day_does_not_publish_partial_prices_and_retries_later(client, market, damage):
    market['fail']['20251010'] = damage
    run = scheduled_job()
    progress = client.get(f"/api/v1/jobs/sync/progress/{run['run_id']}").json()
    assert progress['failed_codes'] == ['2025-10-10']
    assert progress['status'] == 'partial'
    with get_session_factory()() as db:
        assert list(db.scalars(select(DailyPrice.trade_date))) == [date(2025, 10, 9)] * 2
    market['fail'].clear()
    scheduled_job()
    assert market['reports'][-2:] == ['20251008', '20251007']
    market['now'] += timedelta(hours=1)
    scheduled_job()
    assert market['reports'][-2:] == ['20251010', '20251006']


def test_no_invented_ohlc_no_immediate_loop_on_suspended_stock(client, market):
    market['fail']['20251010'] = lambda report: report['tables'][0]['data'][0].__setitem__(
        slice(1, 5), ['--'] * 4)
    run = scheduled_job()
    progress = client.get(f"/api/v1/jobs/sync/progress/{run['run_id']}").json()
    assert progress['pending_codes'] == ['2025-10-10']
    assert progress['status'] == 'partial'
    assert not client.get('/api/v1/stocks/2317/readiness').json()['ready']
    assert client.get('/api/v1/stocks/2330/readiness').json()['ready']
    scheduled_job()
    assert market['reports'][-2:] == ['20251008', '20251007']


def test_close_sync_uses_one_exchange_report_and_reconfirms_after_1800(client, market):
    market['now'] = market['now'].replace(hour=14, minute=10)
    close = build_scheduler().get_job('sync-workspace-close-data').func
    close()
    assert market['reports'] == ['20251010']
    assert client.get('/api/v1/stocks/2330/readiness').json()['status'] == 'pending'
    market['now'] = market['now'].replace(hour=18)
    close()
    assert market['reports'] == ['20251010', '20251010']
    assert client.get('/api/v1/stocks/2330/readiness').json()['status'] == 'ready'
    assert close()['skipped']
    assert len(market['reports']) == 2


def test_preliminary_report_failures_do_not_block_the_evening_confirmation(client, market):
    close = build_scheduler().get_job('sync-workspace-close-data').func
    market['fail']['20251010'] = lambda report: report.update(stat='pending')
    for hour in range(14, 18):
        market['now'] = market['now'].replace(hour=hour)
        assert close()['failed_dates'] == ['2025-10-10']
    market['fail'].clear()
    market['now'] = market['now'].replace(hour=18, minute=0)
    assert close()['synced_rows'] == 2
    assert client.get('/api/v1/stocks/2330/readiness').json()['ready']


def test_sweep_uses_exchange_sessions_and_reaches_beyond_five_years(client, market, monkeypatch):
    # One session in each synthetic monthly report keeps the test small. Even
    # before the first listing date, a missing weekday must not be fabricated.
    start = date(2019, 9, 2)
    for code, metadata in twstock.codes.items():
        monkeypatch.setitem(twstock.codes, code, metadata._replace(start='2019/09/02'))

    def reported_sessions(self, year, month):
        day = date(year, month, 1)
        while day.weekday() > 4:
            day += timedelta(days=1)
        return {day}

    monkeypatch.setattr(TradingCalendarService, '_get_reported_sessions', reported_sessions)
    # A second pass after each successful write verifies persisted coverage.
    for _ in range(32):
        scheduled_job(40)
    assert len(market['reports']) == len(set(market['reports'])) == 74
    assert market['reports'][-1] == start.strftime('%Y%m%d')
    assert scheduled_job(40)['status'] == 'idle'
    assert len(market['reports']) == 74
    repair_day = date(2019, 10, 1)
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice).where(DailyPrice.trade_date == repair_day))
        db.commit()
    market['now'] += timedelta(hours=13)
    for _ in range(18):
        scheduled_job(40)
    assert market['reports'].count(repair_day.strftime('%Y%m%d')) == 2


def test_transport_outage_stops_batch_but_does_not_erase_completed_days(client, market):
    def timeout(_):
        raise requests.Timeout('test outage')

    market['fail']['20251009'] = timeout
    result = scheduled_job(4)
    assert result['status'] == 'partial'
    assert result['failed_dates'] == ['2025-10-09']
    assert market['reports'] == ['20251010', '20251009']
    assert client.get('/api/v1/stocks/2330/readiness').json()['ready']
    market['now'] += timedelta(minutes=16)
    market['fail'].clear()
    scheduled_job(1)
    assert market['reports'][-1] == '20251009'


def test_close_job_keeps_non_listed_watchlist_maintenance(client, market, monkeypatch):
    from backend.db.models.user import User
    from backend.schemas.stock import HistoricalPriceRead

    calls = []

    def history(self, code, year, month):
        calls.append((code, year, month))
        return [HistoricalPriceRead(trade_date=date(year, month, 10), open_price=20, high_price=22,
                                    low_price=18, close_price=21, volume=2000)]

    monkeypatch.setattr(TwStockClient, 'get_history', history)
    with get_session_factory()() as db:
        stock = Stock(code='9999', name='上櫃觀察', market='OTC')
        db.add(stock)
        db.flush()
        db.add(WatchlistItem(user_id=db.scalar(select(User.id)), stock_id=stock.id))
        db.commit()
    result = build_scheduler().get_job('sync-workspace-close-data').func()
    assert result['listed_run_id'] != result['run_id']
    assert market['reports'] == ['20251010']
    assert calls == [('9999', 2025, 10)]
