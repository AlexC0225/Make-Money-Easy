from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_member_portfolio import second_member


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def candidate_source(client, clock, strategy_name='sma200_trend'):
    start, end = seed_trend_entry_history()
    clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    response = client.post('/api/v1/strategies/candidate-batches', json={
        'strategy_name': strategy_name, 'codes': ['2330'],
    })
    assert response.status_code == 201, response.text
    return response.json(), start, end


def test_member_can_inspect_the_saved_candidate_backtest_conditions(client, market_clock):
    batch, _, end = candidate_source(client, market_clock)
    path = f"/api/v1/strategies/candidate-batches/{batch['id']}/backtest-context?code=2330"
    response = client.get(path)
    assert response.status_code == 200, response.text
    context = response.json()
    assert context['batch_id'] == batch['id']
    assert context['stock_code'] == '2330'
    assert context['strategy']['name'] == 'sma200_trend'
    assert context['strategy']['version'] == '1'
    assert context['strategy']['parameters']['minimum_required_history'] == 200
    assert context['strategy']['analysis_context'] == 'after_close'
    assert context['data_version'] == batch['data_version']
    assert context['available_start'] == '2025-01-02'
    assert context['available_end'] == end.isoformat()
    assert context['unavailable_reason'] is None
    with second_member(client)[0] as member:
        assert member.get(path).json() == context
    assert client.get(path.replace('2330', '9999')).status_code == 404
    assert client.get('/api/v1/backtest-jobs').json() == []
    assert client.get('/api/v1/portfolio/trades').json() == []


@pytest.mark.parametrize('correction', ['before_preflight', 'after_queue'])
def test_candidate_starts_private_job_using_saved_conditions_and_market(client, market_clock, correction):
    from backend.db.models.market_data import DailyPrice
    from backend.db.session import get_session_factory
    from tests.backtests.test_backtest_jobs import run_worker_once

    def correct_prices():
        with get_session_factory()() as db:
            changed = db.query(DailyPrice).update({'close_price': 1, 'open_price': 1, 'high_price': 1, 'low_price': 1})
            assert changed == 201
            db.commit()

    batch, start, end = candidate_source(client, market_clock)
    if correction == 'before_preflight':
        correct_prices()
    request = {
        'source_candidate_batch_id': batch['id'], 'strategy_name': 'sma200_trend', 'code': '2330',
        'start_date': start.isoformat(), 'end_date': end.isoformat(), 'initial_cash': 100_142, 'lot_size': 1000,
    }
    report = client.post('/api/v1/backtests/preflight', json=request)
    assert report.status_code == 200, report.text
    assert report.json()['source_candidate']['batch_id'] == batch['id']
    assert report.json()['can_run'] is True
    job = client.post('/api/v1/backtest-jobs', json=request, headers={'Idempotency-Key': 'candidate-source-01'})
    assert job.status_code == 202, job.text
    assert job.json()['source_candidate']['batch_id'] == batch['id']
    assert job.json()['request']['source_candidate_batch_id'] == batch['id']
    if correction == 'after_queue':
        correct_prices()
    run_worker_once()
    completed = client.get(f"/api/v1/backtest-jobs/{job.json()['id']}").json()
    assert completed['status'] == 'succeeded', completed
    result = client.get(f"/api/v1/backtests/{completed['result_id']}").json()
    assert result['result']['trades'][0]['price'] == 100
    assert result['result']['trades'][0]['date'] == end.isoformat()
    assert result['experiment']['strategy']['parameters']['minimum_required_history'] == 200
    assert result['experiment']['source_candidate']['data_version'] == batch['data_version']
    assert client.get(f"/api/v1/backtests/{completed['result_id']}").json() == result
    assert client.get('/api/v1/portfolio/trades').json() == []
    with second_member(client)[0] as member:
        assert member.get(f"/api/v1/backtest-jobs/{completed['id']}").status_code == 404
        assert member.get(f"/api/v1/backtests/{completed['result_id']}").status_code == 404
    repeated = client.post('/api/v1/backtest-jobs', json=request, headers={'Idempotency-Key': 'candidate-source-01'})
    assert repeated.json()['id'] == completed['id']
    from backend.db.models.candidate_batch import CandidateBatch
    with get_session_factory()() as db:
        db.query(CandidateBatch).filter_by(id=batch['id']).delete()
        db.commit()
    rerun = client.post(f"/api/v1/backtests/{completed['result_id']}/rerun")
    assert rerun.status_code == 201, rerun.text
    assert rerun.json()['result']['trades'] == result['result']['trades']
    assert rerun.json()['source_result_id'] == completed['result_id']


@pytest.mark.parametrize('damage', ['version', 'partial_strategy', 'missing_prices', 'revised_snapshot', 'intraday'])
def test_unavailable_candidate_conditions_are_explained_and_cannot_be_submitted(client, market_clock, damage):
    from copy import deepcopy
    from backend.db.models.candidate_batch import CandidateBatch
    from backend.db.session import get_session_factory

    batch, start, end = candidate_source(client, market_clock)
    with get_session_factory()() as db:
        row = db.query(CandidateBatch).filter_by(id=batch['id']).one()
        snapshot = deepcopy(row.snapshot_json)
        if damage == 'version':
            snapshot['strategy']['version'] = 'unavailable-version'
        elif damage == 'partial_strategy':
            snapshot['strategy'].pop('parameters')
        elif damage == 'missing_prices':
            snapshot['market']['2330'].pop('prices')
        elif damage == 'revised_snapshot':
            snapshot['market']['2330']['prices'][-1]['close_price'] = 9999
        else:
            row.analysis_context = 'intraday'
        row.snapshot_json = snapshot
        db.commit()
    context = client.get(f"/api/v1/strategies/candidate-batches/{batch['id']}/backtest-context?code=2330")
    assert context.status_code == 200, context.text
    assert context.json()['unavailable_reason']
    request = {'source_candidate_batch_id': batch['id'], 'code': '2330', 'strategy_name': 'sma200_trend',
               'start_date': start.isoformat(), 'end_date': end.isoformat(), 'initial_cash': 100_142}
    for endpoint in ('/api/v1/backtests/preflight', '/api/v1/backtest-jobs', '/api/v1/backtests/run'):
        response = client.post(endpoint, json=request)
        assert response.status_code == 400, response.text
        assert response.json()['detail'] == context.json()['unavailable_reason']
    assert client.get('/api/v1/backtest-jobs').json() == []
    assert client.get('/api/v1/backtests').json() == []


@pytest.mark.parametrize('override', [
    {'strategy_version': 'another-version'},
    {'strategy_parameters': {'minimum_required_history': 99}},
    {'analysis_context': 'intraday'},
])
def test_candidate_cannot_silently_ignore_submitted_version_parameter_or_context_changes(client, market_clock, override):
    batch, start, end = candidate_source(client, market_clock)
    request = {'source_candidate_batch_id': batch['id'], 'code': '2330', 'strategy_name': 'sma200_trend',
               'start_date': start.isoformat(), 'end_date': end.isoformat(), 'initial_cash': 100_142, **override}
    response = client.post('/api/v1/backtest-jobs', json=request)
    assert response.status_code == 422, response.text
    assert response.json()['detail'][0]['loc'] == ['body', next(iter(override))]
    assert client.get('/api/v1/backtest-jobs').json() == []


def test_submission_identity_distinguishes_candidate_sources_and_preserves_legacy_identity(client, market_clock):
    from backend.db.models.backtest_job import BacktestJob
    from backend.db.session import get_session_factory
    from tests.backtests.test_backtest_jobs import job_request

    batch, _, _ = candidate_source(client, market_clock)
    request = job_request()
    legacy = client.post('/api/v1/backtest-jobs', json=request, headers={'Idempotency-Key': 'legacy-submission'}).json()
    with get_session_factory()() as db:
        # Canonical fingerprint for this rule using the pre-candidate request shape.
        db.get(BacktestJob, legacy['id']).request_fingerprint = '92d104f7b5ba3bb2521d07cc67b4b43a8cb05665a88dd887fcb09f745c9ecb69'
        db.commit()
    replay = client.post('/api/v1/backtest-jobs', json=request, headers={'Idempotency-Key': 'legacy-submission'})
    assert replay.status_code == 202, replay.text
    assert replay.json()['id'] == legacy['id']
    assert 'source_candidate_batch_id' not in replay.json()['request']
    sourced_request = {**request, 'source_candidate_batch_id': batch['id']}
    original = client.post('/api/v1/backtest-jobs', json=sourced_request, headers={'Idempotency-Key': 'sourced-submission'}).json()
    newer = client.post('/api/v1/strategies/candidate-batches', json={'strategy_name': 'sma200_trend', 'codes': ['2330']}).json()
    conflict = client.post('/api/v1/backtest-jobs', json={**sourced_request, 'source_candidate_batch_id': newer['id']},
                           headers={'Idempotency-Key': 'sourced-submission'})
    assert conflict.status_code == 409
    assert client.get(f"/api/v1/backtest-jobs/{original['id']}").json()['source_candidate']['batch_id'] == batch['id']
    assert len(client.get('/api/v1/backtest-jobs').json()) == 2


@pytest.mark.parametrize('override', [
    {'code': '9999'}, {'code': ''}, {'code': '2330,2454'},
    {'strategy_name': 'donchian_20_10'}, {'portfolio_mode': True},
])
def test_candidate_rejects_mismatched_targets_strategy_and_implicit_portfolio(client, market_clock, override):
    from tests.backtests.test_backtest_jobs import job_request

    batch, _, _ = candidate_source(client, market_clock)
    request = {**job_request(), 'source_candidate_batch_id': batch['id'], **override}
    for endpoint in ('/api/v1/backtests/preflight', '/api/v1/backtest-jobs'):
        assert client.post(endpoint, json=request).status_code == 400
    assert client.get('/api/v1/backtest-jobs').json() == []
