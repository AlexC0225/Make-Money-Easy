import pytest

from tests.market.test_daily_data_readiness import market_clock


def test_member_can_distinguish_daily_research_from_quote_only_intraday_capability(client):
    response = client.get('/api/v1/strategies/research-capabilities')
    assert response.status_code == 200, response.text
    contexts = response.json()
    assert contexts['after_close']['backtest_available'] is True
    assert contexts['after_close']['data_granularity'] == '1d'
    assert contexts['intraday']['backtest_available'] is False
    assert contexts['intraday']['candidate_available'] is False
    assert contexts['intraday']['quote_observation_available'] is True
    assert contexts['intraday']['reason_code'] == 'minute_history_unavailable'
    assert '歷史分鐘' in contexts['intraday']['reason']


@pytest.mark.parametrize('endpoint', ['/backtests/run', '/backtests/preflight', '/backtest-jobs'])
def test_all_backtest_entry_points_refuse_intraday_without_falling_back_to_daily(client, endpoint):
    response = client.post('/api/v1' + endpoint, json={
        'analysis_context': 'intraday', 'code': '2330', 'strategy_name': 'connors_rsi2_long',
        'start_date': '2025-10-01', 'end_date': '2025-10-09', 'initial_cash': 200000,
    })
    assert response.status_code == 422, response.text
    assert '歷史分鐘' in response.text
    assert client.get('/api/v1/backtests').json() == []
    assert client.get('/api/v1/backtest-jobs').json() == []


def test_daily_research_list_and_detail_retain_price_date_and_delay_without_inventing_intraday_time(client, market_clock):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    from tests.backtests.test_backtest_funds import seed_rsi_entry_history

    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    payload = {'strategy_name': 'connors_rsi2_long', 'codes': ['2330', '9999'], 'analysis_context': 'after_close'}
    ready = client.post('/api/v1/strategies/candidate-batches', json=payload).json()
    assert ready['data_timing']['2330'] == {
        'granularity': '1d', 'price_as_of': '2025-10-09', 'time_precision': 'trading_date',
        'delay_status': 'end_of_day',
    }
    assert ready['data_timing']['9999']['price_as_of'] is None
    assert ready['data_timing']['9999']['delay_status'] == 'unknown'
    market_clock['now'] += timedelta(days=1)
    stale = client.post('/api/v1/strategies/candidate-batches', json=payload).json()
    assert stale['data_timing']['2330']['delay_status'] == 'stale'
    assert stale['data_timing']['2330']['price_as_of'] == '2025-10-09'
    listing = client.get('/api/v1/strategies/candidate-batches').json()
    assert [item['analysis_context'] for item in listing] == ['after_close', 'after_close']
    assert listing[1]['data_timing'] == ready['data_timing']
    reopened = client.get(f"/api/v1/strategies/candidate-batches/{ready['id']}").json()
    assert reopened['data_timing'] == ready['data_timing']
    assert reopened['current_validity']['2330']['usable'] is False
    refused = client.post('/api/v1/strategies/candidate-batches', json={**payload, 'analysis_context': 'intraday'})
    assert refused.status_code == 400
    assert client.get('/api/v1/strategies/candidate-batches?analysis_context=intraday').json() == []


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_explicit_daily_context_preserves_existing_submission_identity(client, market_clock):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    from tests.backtests.test_backtest_funds import seed_rsi_entry_history

    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    payload = {'code': '2330', 'strategy_name': 'connors_rsi2_long',
               'start_date': str(end - timedelta(days=1)), 'end_date': str(end), 'initial_cash': 200000}
    headers = {'Idempotency-Key': 'daily-context-existing-submission'}
    original = client.post('/api/v1/backtest-jobs', json=payload, headers=headers)
    assert original.status_code == 202, original.text
    repeated = client.post('/api/v1/backtest-jobs', json={**payload, 'analysis_context': 'after_close'}, headers=headers)
    assert repeated.status_code == 202, repeated.text
    assert repeated.json()['id'] == original.json()['id']
    assert len(client.get('/api/v1/backtest-jobs').json()) == 1
