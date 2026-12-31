from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
import requests

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.api.deps import get_twstock_client
from backend.schemas.stock import HistoricalPriceRead
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import seed_trend_entry_history


@pytest.fixture
def market_clock(monkeypatch):
    from backend.services.market import daily_data_readiness

    state = {'now': datetime(2025, 10, 10, 14, 10, tzinfo=ZoneInfo('Asia/Taipei')),
             'calendar_rows': [['2025-01-01', '休市', '休市一天'], ['2026-01-01', '休市', '休市一天']]}
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: state['now'])
    # Holiday schedule is the external calendar boundary; production parser still runs.
    class CalendarResponse:
        def __init__(self, year):
            self.year = year

        def raise_for_status(self):
            pass

        def json(self):
            # Mixing calendar years makes the parser reject the entire response
            # and fall back to the monthly feed, losing custom holidays.
            return {'stat': 'ok', 'queryYear': self.year,
                    'data': [row for row in state['calendar_rows'] if date.fromisoformat(row[0]).year == self.year]}

    from backend.services.market.trading_calendar_service import TradingCalendarService
    original_get = requests.get
    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get',
                        lambda url, *args, **kwargs: CalendarResponse(int(kwargs['params']['queryYear']) + 1911)
                        if url == TradingCalendarService.HOLIDAY_API_URL
                        else original_get(url, *args, **kwargs))
    monkeypatch.setattr(TradingCalendarService, '_holiday_cache', {})
    monkeypatch.setattr(TradingCalendarService, '_failures', {}, raising=False)
    return state


def workspace_user(client):
    response = client.post('/api/v1/portfolio/bootstrap', json={
        'username': 'readiness', 'email': 'readiness@example.com',
        'initial_cash': 200_000, 'available_cash': 200_000, 'positions': [],
    })
    assert response.status_code == 200
    return response.json()['user_id']


@pytest.mark.parametrize('hour,minute,status', [(14, 10, 'pending'), (18, 0, 'stale')])
def test_stale_daily_data_cannot_create_executable_recommendation(client, market_clock, hour, minute, status):
    _, last_day = seed_trend_entry_history()
    expected = last_day + timedelta(days=1)
    while expected.weekday() >= 5:
        expected += timedelta(days=1)
    market_clock['now'] = datetime.combine(expected, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=hour, minute=minute)
    user_id = workspace_user(client)
    response = client.post('/api/v1/strategies/run', json={
        'user_id': user_id, 'code': '2330', 'strategy_name': 'sma200_trend', 'execute_trade': True,
    })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload['signal'] == 'BLOCKED'
    assert payload['actionable'] is False
    assert payload['execution']['status'] == 'BLOCKED'
    assert payload['data_readiness']['status'] == status
    assert payload['data_readiness']['latest_data_date'] == last_day.isoformat()
    assert payload['data_readiness']['source_fetched_at'].startswith(f'{last_day.isoformat()}T18:00')
    assert payload['data_readiness']['expected_data_date'] == expected.isoformat()
    assert payload['data_readiness']['retryable'] is True
    assert client.get(f'/api/v1/portfolio/trades?user_id={user_id}').json() == []


def test_calendar_opening_markers_are_trading_days_not_holidays(client, market_clock):
    market_clock['now'] = datetime(2026, 1, 2, 18, tzinfo=ZoneInfo('Asia/Taipei'))
    market_clock['calendar_rows'] = [
        ['2026-01-01', '開國紀念日', '依規定放假1日。'],
        ['2026-01-02', '國曆新年開始交易日', '國曆新年開始交易。'],
    ]
    with get_session_factory()() as session:
        stock = Stock(code='2330', name='Stock 2330', market='TSEC')
        session.add(stock)
        session.flush()
        session.add(DailyPrice(stock_id=stock.id, trade_date=date(2026, 1, 2),
                              source_fetched_at=market_clock['now'].astimezone(timezone.utc),
                              open_price=100, close_price=100, high_price=101, low_price=99, volume=1000))
        session.commit()
    response = client.get('/api/v1/stocks/2330/readiness')
    assert response.status_code == 200
    assert response.json()['status'] == 'ready'
    assert response.json()['expected_data_date'] == '2026-01-02'


def test_complete_data_allows_real_signal_but_saved_signal_expires_next_session(client, market_clock):
    _, last_day = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(last_day, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    user_id = workspace_user(client)
    created = client.post('/api/v1/strategies/run', json={
        'user_id': user_id, 'code': '2330', 'strategy_name': 'sma200_trend',
    })
    assert created.status_code == 200
    assert created.json()['signal'] == 'BUY'
    assert created.json()['actionable'] is True
    assert datetime.fromisoformat(created.json()['signal_time']).utcoffset() == timedelta(hours=8)
    assert datetime.fromisoformat(created.json()['created_at']).utcoffset() == timedelta(0)
    reread = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true').json()[0]
    assert reread['signal_time'] == created.json()['signal_time']
    original_snapshot = created.json()['snapshot']
    next_day = last_day + timedelta(days=1)
    market_clock['now'] += timedelta(days=1)
    with get_session_factory()() as session:
        stock = session.query(Stock).filter_by(code='2330').one()
        session.add(DailyPrice(stock_id=stock.id, trade_date=next_day,
                              source_fetched_at=market_clock['now'].astimezone(timezone.utc),
                              open_price=100, close_price=100, high_price=101, low_price=99, volume=1000))
        session.commit()
    saved = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true').json()[0]
    assert saved['actionable'] is False
    assert saved['data_readiness']['status'] == 'signal_stale'
    assert saved['snapshot'] == original_snapshot


def test_sync_retries_today_even_when_yesterday_is_complete(client, market_clock):
    market_clock['now'] = datetime(2026, 3, 31, 14, 10, tzinfo=ZoneInfo('Asia/Taipei'))
    records = [HistoricalPriceRead(trade_date=date(2026, 3, 30), open_price=100, close_price=100,
                                  high_price=101, low_price=99, volume=1000)]

    class Source:
        def get_stock_metadata(self, code):
            return {'code': code, 'name': 'Stock 2330', 'market': 'TSEC'}

        def get_history_range(self, **kwargs):
            return records

    client.app.dependency_overrides[get_twstock_client] = Source
    payload = {'codes': ['2330'], 'start_date': '2026-03-30', 'end_date': '2026-03-31'}
    first = client.post('/api/v1/jobs/sync/history-range', json=payload)
    assert first.status_code == 200, first.text
    assert first.json()['readiness']['2330']['status'] == 'pending'
    assert first.json()['retry_codes'] == ['2330']
    market_clock['now'] = market_clock['now'].replace(hour=18, minute=0)
    delayed = client.post('/api/v1/jobs/sync/history-range', json=payload)
    assert delayed.json()['readiness']['2330']['status'] == 'stale'
    assert delayed.json()['retry_codes'] == ['2330']
    records.append(records[0].model_copy(update={'trade_date': date(2026, 3, 31)}))
    ready = client.post('/api/v1/jobs/sync/history-range', json=payload)
    assert ready.json()['readiness']['2330']['status'] == 'ready'
    assert ready.json()['readiness']['2330']['latest_data_date'] == '2026-03-31'
    assert ready.json()['retry_codes'] == []
    assert client.get('/api/v1/stocks/2330/readiness').json()['ready'] is True


@pytest.mark.parametrize('scenario,expected_status', [
    ('before_close', 'ready'), ('holiday', 'ready'), ('weekend', 'ready'),
    ('missing_bar', 'incomplete'), ('invalid_bar', 'incomplete'), ('bad_calendar', 'calendar_unavailable'),
])
def test_readiness_checks_calendar_history_and_completed_prices(client, market_clock, monkeypatch, scenario, expected_status):
    _, last_day = seed_trend_entry_history()  # Thursday; next day is a session unless declared a holiday.
    market_clock['now'] = datetime.combine(last_day, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    if scenario == 'before_close':
        market_clock['now'] += timedelta(days=1)
        market_clock['now'] = market_clock['now'].replace(hour=9, minute=30)
        with get_session_factory()() as session:
            stock = session.query(Stock).filter_by(code='2330').one()
            session.add(DailyPrice(stock_id=stock.id, trade_date=last_day + timedelta(days=1), close_price=None))
            session.commit()
    elif scenario in {'holiday', 'weekend'}:
        market_clock['calendar_rows'].append([(last_day + timedelta(days=1)).isoformat(), '休市', '休市一天'])
        market_clock['now'] += timedelta(days=1 if scenario == 'holiday' else 2)
    elif scenario == 'missing_bar':
        with get_session_factory()() as session:
            session.query(DailyPrice).filter_by(trade_date=last_day - timedelta(days=2)).delete()
            session.commit()
    elif scenario == 'invalid_bar':
        with get_session_factory()() as session:
            session.query(DailyPrice).filter_by(trade_date=last_day).one().close_price = None
            session.commit()
    elif scenario == 'bad_calendar':
        market_clock['calendar_rows'] = []
    user_id = workspace_user(client)
    response = client.post('/api/v1/strategies/run', json={
        'user_id': user_id, 'code': '2330', 'strategy_name': 'sma200_trend',
    })
    assert response.status_code == 200
    readiness = response.json()['data_readiness']
    assert readiness['status'] == expected_status
    assert response.json()['actionable'] is (expected_status == 'ready')
    if scenario in {'before_close', 'holiday', 'weekend'}:
        assert readiness['expected_data_date'] == last_day.isoformat()
        assert response.json()['signal_time'].startswith(last_day.isoformat())


def test_preliminary_same_day_rows_need_a_post_deadline_source_refresh(client, market_clock):
    market_clock['now'] = datetime(2026, 3, 31, 14, 10, tzinfo=ZoneInfo('Asia/Taipei'))
    class Source:
        def get_stock_metadata(self, code):
            return {'code': code, 'name': 'Stock 2330', 'market': 'TSEC'}

        def get_history_range(self, **kwargs):
            return [HistoricalPriceRead(trade_date=date(2026, 3, 31), open_price=100, close_price=100,
                                        high_price=101, low_price=99, volume=1000)]
    client.app.dependency_overrides[get_twstock_client] = Source
    payload = {'codes': ['2330'], 'start_date': '2026-03-31', 'end_date': '2026-03-31'}
    first = client.post('/api/v1/jobs/sync/history-range', json=payload)
    assert first.json()['readiness']['2330']['status'] == 'pending'
    market_clock['now'] = market_clock['now'].replace(hour=18, minute=1)
    cached = client.get('/api/v1/stocks/2330/readiness').json()
    assert cached['status'] == 'pending' and cached['source_fetched_at'].startswith('2026-03-31T14:10')
    market_clock['now'] = market_clock['now'].replace(minute=2)
    confirmed = client.post('/api/v1/jobs/sync/history-range', json=payload)
    assert confirmed.json()['readiness']['2330']['status'] == 'ready'
    assert confirmed.json()['readiness']['2330']['source_fetched_at'].startswith('2026-03-31T18:02')
    with get_session_factory()() as db:
        assert db.query(DailyPrice).filter_by(trade_date=date(2026, 3, 31)).count() == 1
    market_clock['now'] = market_clock['now'].replace(month=4, day=1, minute=1)
    assert client.get('/api/v1/stocks/2330/readiness').json()['status'] == 'stale'


def test_calendar_timeout_then_zero_volume_requires_two_independent_recoveries(client, market_clock, monkeypatch):
    from backend.services.market import trading_calendar_service as calendar

    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18, minute=5)
    now = calendar.monotonic()
    monkeypatch.setattr(calendar, 'monotonic', lambda: now)
    user_id = workspace_user(client)
    body = dict(user_id=user_id, code='2330', strategy_name='sma200_trend', execute_trade=True)

    def set_volume(value):
        with get_session_factory()() as db:
            db.query(DailyPrice).filter_by(trade_date=end).one().volume = value
            db.commit()

    def blocked(reason):
        result = client.post('/api/v1/strategies/run', json=body).json()
        assert result['data_readiness']['status'] == reason and result['signal'] == 'BLOCKED'
        assert result['execution']['applied'] is False
        assert client.get('/api/v1/portfolio/trades').json() == []

    def timeout(*args, **kwargs):
        raise requests.Timeout()

    set_volume(0)
    with monkeypatch.context() as patch:
        patch.setattr(calendar.requests, 'get', timeout)
        blocked('calendar_unavailable')
    now += 31
    market_clock['now'] += timedelta(seconds=31)
    blocked('not_tradable')
    set_volume(100_000)
    result = client.post('/api/v1/strategies/run', json=body).json()
    assert result['data_readiness']['status'] == 'ready' and result['signal'] == 'BUY'


def test_legacy_prices_upgrade_with_unknown_confirmation_time(client, market_clock):
    from fastapi.testclient import TestClient
    from backend.main import create_app
    from backend.db.session import get_engine

    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_engine().begin() as connection:
        connection.exec_driver_sql('ALTER TABLE daily_prices DROP COLUMN source_fetched_at')
        connection.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0003_daily_source_fetched_at'")
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
        response = upgraded.get('/api/v1/stocks/2330/readiness')
        assert response.status_code == 200
        assert response.json()['latest_data_date'] == end.isoformat()
        assert response.json()['status'] == 'pending'
        assert response.json()['source_fetched_at'] is None


@pytest.mark.parametrize('volume,status', [(0, None), (100_000, 'suspended')])
def test_latest_nontradable_day_blocks_recommendation_and_trading(client, market_clock, volume, status):
    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as session:
        bar = session.query(DailyPrice).filter_by(trade_date=end).one()
        bar.volume, bar.trading_status = volume, status
        session.commit()
    user_id = workspace_user(client)
    response = client.post('/api/v1/strategies/run', json={
        'user_id': user_id, 'code': '2330', 'strategy_name': 'sma200_trend', 'execute_trade': True,
    })
    assert response.status_code == 200
    assert response.json()['signal'] == 'BLOCKED'
    assert response.json()['data_readiness']['status'] == 'not_tradable'
    assert response.json()['execution']['applied'] is False
    assert client.get(f'/api/v1/portfolio/trades?user_id={user_id}').json() == []


def test_past_suspension_does_not_permanently_block_current_valid_data(client, market_clock):
    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as session:
        bar = session.query(DailyPrice).filter_by(trade_date=end - timedelta(days=1)).one()
        bar.volume, bar.trading_status = 0, 'suspended'
        session.commit()
    response = client.post('/api/v1/strategies/run', json={
        'user_id': workspace_user(client), 'code': '2330', 'strategy_name': 'sma200_trend',
    })
    assert response.json()['actionable'] is True


def test_calendar_outage_keeps_signal_list_responsive_and_nonactionable(client, market_clock, monkeypatch):
    from time import monotonic, sleep
    import requests
    from backend.db.models.strategy import StrategyRun
    from backend.services.market import trading_calendar_service

    calendar_time = {'value': monotonic()}
    available_source = trading_calendar_service.requests.get
    monkeypatch.setattr(trading_calendar_service, 'monotonic', lambda: calendar_time['value'])

    with get_session_factory()() as session:
        for index in range(20):
            stock = Stock(code=str(1000 + index), name=f'Stock {index}', market='TSEC')
            session.add(stock)
            session.flush()
            session.add(StrategyRun(stock_id=stock.id, strategy_name='sma200_trend',
                                    scope='personal', owner_id=1, strategy_version='1', analysis_context='after_close', analysis_batch_id='calendar-batch',
                                    signal='BUY', signal_time=market_clock['now']))
        session.commit()

    def unavailable(*args, **kwargs):
        sleep(0.15)
        raise requests.RequestException('calendar unavailable')

    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', unavailable)
    started = monotonic()
    response = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true')
    elapsed = monotonic() - started
    assert response.status_code == 200
    assert len(response.json()) == 20
    assert all(row['data_readiness']['status'] == 'calendar_unavailable' and not row['actionable']
               for row in response.json())
    assert elapsed < 2, f'Signal list took {elapsed:.2f}s during a calendar outage'
    monkeypatch.setattr(trading_calendar_service.requests, 'get', available_source)
    calendar_time['value'] += 31
    recovered = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true')
    assert recovered.status_code == 200
    assert all(row['data_readiness']['status'] == 'pending' and not row['actionable']
               for row in recovered.json())


@pytest.mark.parametrize('old_signal,hour', [('HOLD', 0), ('BLOCKED', 18)])
def test_rerun_replaces_legacy_local_midnight_signal_in_latest_list(client, market_clock, old_signal, hour):
    from backend.db.models.strategy import StrategyRun

    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as session:
        stock = session.query(Stock).filter_by(code='2330').one()
        session.add(StrategyRun(stock_id=stock.id, strategy_name='sma200_trend', signal=old_signal,
                                signal_time=datetime.combine(end, datetime.min.time()).replace(hour=hour)))
        session.commit()
    created = client.post('/api/v1/strategies/run', json={
        'user_id': workspace_user(client), 'code': '2330', 'strategy_name': 'sma200_trend',
    })
    assert created.status_code == 200
    latest = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true&limit=1').json()
    assert len(latest) == 1
    assert latest[0]['id'] == created.json()['id']
    assert latest[0]['actionable'] is True


def test_premarket_retry_replaces_blocked_attempt_after_yesterday_is_confirmed(client, market_clock):
    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end + timedelta(days=1), datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=7)
    with get_session_factory()() as session:
        session.query(DailyPrice).filter_by(trade_date=end).one().source_fetched_at = None
        session.commit()
    request = {'user_id': workspace_user(client), 'code': '2330', 'strategy_name': 'sma200_trend'}
    blocked = client.post('/api/v1/strategies/run', json=request)
    assert blocked.json()['signal'] == 'BLOCKED'
    with get_session_factory()() as session:
        session.query(DailyPrice).filter_by(trade_date=end).one().source_fetched_at = market_clock['now'].astimezone(timezone.utc)
        session.commit()
    ready = client.post('/api/v1/strategies/run', json=request)
    assert ready.json()['actionable'] is True
    latest = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true').json()
    assert len(latest) == 1
    assert latest[0]['id'] == ready.json()['id']
    assert latest[0]['actionable'] is True
