"""Native-currency simulation budgets through the local API and real workers."""
from datetime import datetime, timedelta, timezone
import json

import pytest

from backend.jobs.backtests import run_once
from backend.services.portfolio import personal_assets
from backend.services.selection import selection_store
from tests.accounts.test_local_mode import connect, seed_owner, workspace
from tests.auth_helpers import TEST_PASSWORD
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.backtests.test_backtest_jobs import job_request
from tests.market.test_us_research import analyze
from tests.portfolio.test_personal_assets import example
from tests.research.test_strategy_validation import seed_validation
from tests.selection.test_selection import setup


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
RESULTS = '/api/v1/backtests'
JOBS = '/api/v1/backtest-jobs'
VALIDATE = '/api/v1/strategy-validation'


def snapshot(twd=100_000, usd=999.25, *, stale=False):
    data = example()
    if stale:
        data['modified_time'] = (datetime.now(timezone.utc) - timedelta(hours=49)).isoformat()
    ccc, ya = [sheet['values'] for sheet in data['valueRanges'][:2]]
    ccc[2][2:] = [twd + 20, -20, twd]
    ccc[3][2:] = [usd + 1, -1, usd]
    ya[2][2:] = [152, -10, 142]
    ya[3][2:] = [0.75, '', '']
    return personal_assets.import_google(data)['snapshot']


def scoped(payload, scope):
    return {**{key: value for key, value in payload.items() if key != 'initial_cash'}, 'cash_scope': scope}


def test_changed_native_cash_requires_confirmation_before_study_or_enqueue(workspace):
    payload, _ = seed_validation()
    snapshot(twd=0, usd=999.24)
    with connect() as client:
        budget = dict(cash_scope='CCC', expected_cash=100_000)
        for path, request in (
            (JOBS, job_request()), (RESULTS + '/preflight', job_request()),
            (RESULTS + '/run', job_request()), (VALIDATE, payload),
        ):
            response = client.post(path, json={**scoped(request, 'CCC'), **budget})
            assert response.status_code == 409, response.text
            assert '重新確認' in response.json()['detail']
        assert client.post('/api/v1/selection/validate?owner=CCC', json=budget).status_code == 409
        assert analyze(client, cash_scope='both', expected_cash=1000).status_code == 409
        assert client.get(JOBS).json() == client.get(VALIDATE).json() == []
        assert client.get(RESULTS).json() == []
        assert analyze(client, capital=1000, expected_cash=1000).status_code == 422


def test_expected_cash_compares_only_the_selected_balance_and_is_not_an_experiment_input(workspace):
    seed_trend_entry_history()
    snapshot(stale=True)
    with connect() as client:
        request = dict(**scoped(job_request(), 'both'), expected_cash=100_142)
        assert client.post(RESULTS + '/preflight', json=request).status_code == 200
        snapshot(usd=50)
        result = client.post(RESULTS + '/run', json=request)
        assert result.status_code == 201, result.text
        assert 'expected_cash' not in result.json()['experiment']['request']
        assert analyze(client, cash_scope='CCC', expected_cash=50).status_code == 200
        headers = {'Idempotency-Key': 'confirmed-cash-study'}
        job = client.post(JOBS, json=request, headers=headers)
        assert job.status_code == 202, job.text
        snapshot(usd=60)
        assert client.post(JOBS, json=request, headers=headers).json() == job.json()
        snapshot(twd=100_000.01)
        assert client.post(JOBS, json=request).status_code == 409
        revised = {**request, 'expected_cash': 100_142.01}
        assert client.post(JOBS, json=revised, headers=headers).status_code == 409
        assert client.post(JOBS, json=revised).json()['request']['initial_cash'] == 100_142.01


def test_cash_preview_and_fills_use_settled_twd_only_without_touching_the_ledger(workspace):
    seed_trend_entry_history()
    saved = snapshot(stale=True)
    with connect() as client:
        before = client.get('/api/v1/portfolio').json()
        payload = scoped(job_request(), 'both')
        preview = client.post(RESULTS + '/preflight', json=payload).json()
        assert preview['initial_cash'] == 100_142
        assert preview['cash_source'] == dict(scope='both', currency='TWD', stale=True,
                                               imported_at=saved['imported_at'], sheet_modified_at=saved['sheet_modified_at'])
        response = client.post(RESULTS + '/run', json=payload)
        assert response.status_code == 201, response.text
        result = response.json()
        assert result['experiment']['request']['cash_source'] == preview['cash_source']
        assert result['result']['trades'][0]['quantity'] == 1000
        assert result['result']['benchmark']['initial_cash'] == 100_142
        assert result['result']['final_cash'] == 0
        payload.pop('cash_scope')
        default = client.post(RESULTS + '/run', json=payload).json()
        assert default['experiment']['request']['cash_source']['scope'] == 'CCC'
        assert default['result']['initial_cash'] == 100_000
        assert default['result']['trades'] == []
        assert client.get('/api/v1/portfolio').json() == before
        assert personal_assets.read_assets()['snapshot'] == saved


def test_job_retransmission_worker_and_rerun_retain_original_amount(workspace):
    seed_trend_entry_history()
    snapshot()
    with connect() as client:
        payload = scoped(job_request(), 'both')
        headers = {'Idempotency-Key': 'immutable-account-study'}
        job = client.post(JOBS, json=payload, headers=headers).json()
        assert job['request']['initial_cash'] == 100_142
        snapshot(1)
        assert client.post(JOBS, json=payload, headers=headers).json() == job
        assert client.post(JOBS, json=scoped(payload, 'YA'), headers=headers).status_code == 409
        assert client.post(RESULTS + '/preflight', json=payload).json()['initial_cash'] == 143
        personal_assets.SNAPSHOT_PATH.unlink()
        assert run_once()
        finished = client.get(f"{JOBS}/{job['id']}").json()
        assert finished['status'] == 'succeeded', finished
        path = f"{RESULTS}/{finished['result_id']}"
        result = client.get(path).json()
        assert result['experiment']['request'] == job['request']
        assert result['result']['trades'][0]['quantity'] == 1000
        assert client.post(path + '/rerun').json()['result'] == result['result']


def test_missing_invalid_and_zero_cash_do_not_fall_back_to_fixed_amounts(workspace):
    seed_trend_entry_history()
    with connect() as client:
        payload = scoped(job_request(), 'CCC')
        assert client.post(JOBS, json=payload).status_code == 422
        assert analyze(client, cash_scope='CCC').status_code == 422
        snapshot(0, 0)
        assert 'TWD' in client.post(RESULTS + '/run', json=payload).json()['detail']
        assert 'USD' in analyze(client, cash_scope='CCC').json()['detail']
        assert client.post(JOBS, json={**job_request(), 'cash_scope': 'CCC'}).status_code == 422
        assert client.post(JOBS, json=scoped(payload, 'other')).status_code == 422
        assert client.get(JOBS).json() == []
        personal_assets.SNAPSHOT_PATH.write_text('{}', 'utf-8')
        assert client.post(RESULTS + '/preflight', json=payload).status_code == 422
        manual = client.post(RESULTS + '/run', json=job_request()).json()
        assert 'cash_source' not in manual['experiment']['request']
        assert manual['result']['initial_cash'] == job_request()['initial_cash']
        assert analyze(client, capital=8).json()['capital'] == 8


def test_us_budget_uses_only_usd_and_changes_real_share_quantity(workspace):
    snapshot()
    with connect() as client:
        result = analyze(client, cash_scope='both').json()
        assert result['cash_source']['currency'] == 'USD'
        assert result['cash_source']['scope'] == 'both'
        assert result['capital'] == 1000
        assert result['performance']['trades']
        assert result['performance'] == analyze(client, capital=1000).json()['performance']
        limited = analyze(client, cash_scope='YA').json()
        assert limited['capital'] == 0.75
        assert limited['performance']['trades'] == []
        assert limited['performance']['equity'] == 0.75


def test_daily_validation_uses_same_frozen_cash_for_both_samples_and_benchmarks(workspace):
    payload, _ = seed_validation()
    snapshot()
    with connect() as client:
        assert client.post(VALIDATE, json={**payload, 'cash_scope': 'both'}).status_code == 422
        submitted = client.post(VALIDATE, json={**scoped(payload, 'both'), 'expected_cash': 100_142})
        assert submitted.status_code == 202, submitted.text
        job = submitted.json()
        assert job['request']['cash_source']['scope'] == 'both'
        assert job['request']['initial_cash'] == 100_142
        assert 'expected_cash' not in job['request']
        snapshot(20)
        assert run_once()
        finished = client.get(f"{VALIDATE}/{job['id']}").json()
        assert finished['status'] == 'succeeded', finished
        study, holdout = finished['result']['samples']
        for sample in (study, holdout):
            assert sample['curve'][0]['equity'] == sample['curve'][0]['benchmark'] == 100_142
        assert 0 < study['trades'][0]['quantity'] < 1000


def test_password_session_of_same_owner_cannot_request_or_read_personal_studies(workspace):
    seed_owner()
    payload, _ = seed_validation()
    snapshot()
    with connect() as local:
        job = local.post(JOBS, json=scoped(job_request(), 'CCC')).json()
        validation = local.post(VALIDATE, json=scoped(payload, 'CCC')).json()
        assert run_once() and run_once()
        result_id = local.get(f"{JOBS}/{job['id']}").json()['result_id']
        manual_id = local.post(RESULTS + '/run', json=job_request()).json()['id']
        assert local.get(f"{VALIDATE}/evidence/{payload['strategy_name']}").json()['evidence']
    with connect('192.0.2.40') as remote:
        login = remote.post('/api/v1/users/login', json={'login': 'owner', 'password': TEST_PASSWORD})
        assert login.status_code == 200
        for path in (JOBS, RESULTS + '/preflight', RESULTS + '/run'):
            assert remote.post(path, json=scoped(job_request(), 'CCC')).status_code == 403
        assert remote.post(VALIDATE, json=scoped(payload, 'both')).status_code == 403
        assert analyze(remote, cash_scope='YA').status_code == 403
        assert remote.get(JOBS).json() == remote.get(VALIDATE).json() == []
        assert [r['id'] for r in remote.get(RESULTS).json()] == [manual_id]
        for path in (f"{JOBS}/{job['id']}", f"{VALIDATE}/{validation['id']}", f'{RESULTS}/{result_id}',
                     f'{RESULTS}/{result_id}/snapshot', f'{RESULTS}/compare?result_ids={result_id}&result_ids={manual_id}'):
            assert remote.get(path).status_code == 404
        assert remote.post(f'{RESULTS}/{result_id}/rerun').status_code == 404
        assert remote.post(f"{JOBS}/{job['id']}/retry").status_code == 404
        assert remote.get(f"{VALIDATE}/evidence/{payload['strategy_name']}").json()['evidence'] is None


def test_selection_study_budget_is_private_to_response(workspace, setup):
    with connect() as client:
        path = '/api/v1/selection/validate?owner=YA'
        result = client.post(path).json()['validation']
        assert result['cash_source']['scope'] == 'YA'
        assert result['costs']['capital'] == 120
        manual = client.post(path, json={'initial_cash': 57_321}).json()['validation']
        assert manual['costs']['capital'] == 57_321
        batch, public = selection_store.latest()
        assert public['costs']['capital'] == 100_000
        assert 'cash_source' not in json.dumps([batch, public])
