from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, select, update

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def request_payload(start='2025-01-02', end='2025-10-09', codes='2330,2317'):
    return dict(code=codes, strategy_name='sma200_trend', start_date=start, end_date=end,
                initial_cash=200_000, lot_size=1000, position_sizing_mode='fixed_shares')


def test_preflight_discloses_different_effective_ranges_and_run_retains_them(client, market_clock):
    seed_trend_entry_history(('2330', '2317'))
    with get_session_factory()() as db:
        stock_id = db.scalar(select(Stock.id).where(Stock.code == '2317'))
        db.execute(delete(DailyPrice).where(DailyPrice.stock_id == stock_id, DailyPrice.trade_date == date(2025, 1, 2)))
        db.commit()
    response = client.post('/api/v1/backtests/preflight', json=request_payload())
    assert response.status_code == 200, response.text
    report = response.json()
    assert report['can_run'] is True
    assert report['requested_start'] == '2025-01-02'
    assert report['requested_end'] == '2025-10-09'
    assert report['effective_start'] == '2025-10-08'
    assert report['effective_end'] == '2025-10-09'
    first, second = report['stocks']
    assert first['required_history'] == second['required_history'] == 200
    assert first['warmup_rows_before_start'] == second['warmup_rows_before_start'] == 0
    assert first['effective_start'] == '2025-10-08'
    assert second['effective_start'] == '2025-10-09'
    assert first['effective_end'] == second['effective_end'] == '2025-10-09'
    assert 'warmup_shortened' in first['reason_codes']
    assert 'warmup_shortened' in second['reason_codes']
    assert client.get('/api/v1/backtests').json() == []
    created = client.post('/api/v1/backtests/run', json=request_payload())
    assert created.status_code == 201, created.text
    original = created.json()
    assert original['experiment']['data_preflight'] == report
    assert original['start_date'] == '2025-01-02'
    assert original['result']['effective_start'] == '2025-10-08'
    assert original['result']['effective_end'] == '2025-10-09'
    assert client.get(f"/api/v1/backtests/{original['id']}").json() == original


def test_preflight_names_missing_sessions_and_unusable_members_of_the_requested_universe(client, market_clock):
    seed_trend_entry_history()
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice).where(DailyPrice.trade_date == date(2025, 10, 1)))
        db.commit()
    payload = request_payload(start='2025-10-08', codes='2330,9999')
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    assert report['can_run'] is False
    available, missing = report['stocks']
    assert available['missing_dates'] == ['2025-10-01']
    assert 'missing_sessions' in available['reason_codes']
    assert available['effective_start'] == '2025-10-09'
    assert missing['status'] == 'unavailable'
    assert missing['effective_start'] is None
    assert missing['reason_codes'] == ['stock_not_found']
    assert client.post('/api/v1/backtests/run', json=payload).status_code == 400
    assert client.get('/api/v1/backtests').json() == []
    # Removing the unavailable symbol is an explicit choice, never a silent
    # change to the requested universe. The remaining gap stays disclosed.
    payload['code'] = '2330'
    created = client.post('/api/v1/backtests/run', json=payload)
    assert created.status_code == 201, created.text
    assert created.json()['experiment']['data_preflight']['stocks'][0]['missing_dates'] == ['2025-10-01']
    assert created.json()['result']['signals'] == []


def test_preflight_does_not_treat_unfinished_today_as_a_completed_backtest_day(client, market_clock):
    seed_trend_entry_history()
    market_clock['now'] = datetime(2025, 10, 9, 12, tzinfo=ZoneInfo('Asia/Taipei'))
    payload = request_payload(start='2025-10-09', codes='2330')
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    assert report['can_run'] is False
    assert report['stocks'][0]['reason_codes'] == ['no_effective_interval']
    assert report['stocks'][0]['excluded_unfinished_dates'] == ['2025-10-09']
    assert client.post('/api/v1/backtests/run', json=payload).status_code == 400
    assert client.get('/api/v1/backtests').json() == []
    payload['start_date'] = '2025-10-08'
    created = client.post('/api/v1/backtests/run', json=payload)
    assert created.status_code == 201, created.text
    result = created.json()
    assert result['result']['effective_end'] == '2025-10-08'
    assert result['result']['trades'] == []
    snapshot = client.get(f"/api/v1/backtests/{result['id']}/snapshot").json()
    assert snapshot['market']['2330']['prices'][-1]['trade_date'] == '2025-10-08'


def test_today_requires_source_confirmation_even_after_the_market_clock_passes_close(client, market_clock):
    seed_trend_entry_history()
    market_clock['now'] = datetime(2025, 10, 9, 19, tzinfo=ZoneInfo('Asia/Taipei'))
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date == date(2025, 10, 9)).values(source_fetched_at=None))
        db.commit()
    payload = request_payload(start='2025-10-09', codes='2330')
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    assert report['can_run'] is False
    assert report['stocks'][0]['excluded_unfinished_dates'] == ['2025-10-09']
    assert client.post('/api/v1/backtests/run', json=payload).status_code == 400
    assert client.get('/api/v1/backtests').json() == []


@pytest.mark.parametrize('field,can_run', [('open_price', True), ('close_price', False)])
def test_preflight_explains_price_gaps_and_blocks_unusable_strategy_input(client, market_clock, field, can_run):
    seed_trend_entry_history()
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date == date(2025, 10, 9)).values(**{field: None}))
        db.commit()
    payload = request_payload(start='2025-10-08', codes='2330')
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    assert report['can_run'] is can_run
    assert report['stocks'][0]['invalid_price_dates'] == ['2025-10-09']
    created = client.post('/api/v1/backtests/run', json=payload)
    if can_run:
        assert created.status_code == 201, created.text
        assert created.json()['result']['trades'] == []
        assert created.json()['result']['skipped_orders'][0]['reason_code'] == 'missing_open_price'
    else:
        assert report['stocks'][0]['status'] == 'unavailable'
        assert created.status_code == 400
        assert client.get('/api/v1/backtests').json() == []


def test_complete_history_is_distinguished_from_unknown_historical_source_confirmation(client, market_clock):
    seed_trend_entry_history()
    payload = request_payload(start='2025-10-08', codes='2330')
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    stock = report['stocks'][0]
    assert stock['status'] == 'ready'
    assert stock['warmup_rows_before_start'] == 199
    assert stock['missing_dates'] == []
    assert stock['effective_start'] == '2025-10-08'
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date == date(2025, 10, 8)).values(source_fetched_at=None))
        db.commit()
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    assert report['can_run'] is True
    assert report['stocks'][0]['status'] == 'limited'
    assert report['stocks'][0]['unconfirmed_dates'] == ['2025-10-08']
    assert 'unconfirmed_history' in report['stocks'][0]['reason_codes']


def test_calendar_failure_blocks_preflight_and_direct_execution_without_saving_a_result(client, market_clock, monkeypatch):
    import requests
    seed_trend_entry_history()

    def unavailable(*args, **kwargs):
        raise requests.RequestException('calendar unavailable')

    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', unavailable)
    payload = request_payload(start='2025-10-08', codes='2330')
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    assert report['can_run'] is False
    assert report['stocks'][0]['reason_codes'] == ['calendar_unavailable']
    assert client.post('/api/v1/backtests/run', json=payload).status_code == 400
    assert client.get('/api/v1/backtests').json() == []


def test_preflight_rechecks_changed_market_data_and_rejects_another_members_context(client, market_clock):
    from tests.portfolio.test_member_portfolio import second_member

    seed_trend_entry_history()
    payload = request_payload(start='2025-10-08', codes='2330')
    assert client.post('/api/v1/backtests/preflight', json=payload).json()['can_run'] is True
    with second_member(client)[0] as member:
        assert member.post('/api/v1/backtests/preflight', json={**payload, 'user_id': 1}).status_code == 404
        assert client.post('/api/v1/backtests/preflight', json={**payload, 'user_id': 2}).status_code == 404
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice).where(DailyPrice.trade_date >= date(2025, 10, 8)))
        db.commit()
    assert client.post('/api/v1/backtests/run', json=payload).status_code == 400
    assert client.get('/api/v1/backtests').json() == []
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    assert report['stocks'][0]['available_history'] == 199
    assert report['stocks'][0]['reason_codes'] == ['insufficient_history']


@pytest.mark.parametrize('values,missing_fields,nontradable', [
    ({'volume': None, 'turnover': None}, ['volume', 'turnover'], False),
    ({'volume': 0, 'turnover': 0}, [], True),
    ({'trading_status': 'suspended'}, [], True),
])
def test_preflight_discloses_missing_liquidity_separately_from_known_nontradable_sessions(client, market_clock, values, missing_fields, nontradable):
    seed_trend_entry_history()
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date == date(2025, 10, 9)).values(**values))
        db.commit()
    payload = request_payload(start='2025-10-08', codes='2330')
    report = client.post('/api/v1/backtests/preflight', json=payload).json()
    stock = report['stocks'][0]
    assert report['can_run'] is True
    assert stock['status'] == 'limited'
    assert stock['liquidity_gaps'] == ([{'date': '2025-10-09', 'fields': missing_fields}] if missing_fields else [])
    assert stock['nontradable_dates'] == (['2025-10-09'] if nontradable else [])
    created = client.post('/api/v1/backtests/run', json=payload)
    assert created.status_code == 201, created.text
    assert created.json()['experiment']['data_preflight'] == report
    assert created.json()['result']['trades'] == []
