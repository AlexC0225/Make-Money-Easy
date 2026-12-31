import os
import subprocess
import sys

import pytest
from sqlalchemy import update

from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.portfolio.test_member_portfolio import second_member


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def job_request():
    return {'code': '2330', 'strategy_name': 'sma200_trend',
            'start_date': '2025-10-08', 'end_date': '2025-10-09', 'initial_cash': 100_142,
            'position_sizing_mode': 'fixed_shares', 'lot_size': 1000,
            'cash_allocation_pct': 100, 'max_open_positions': 20}


def run_worker_once(*args):
    run = subprocess.run([sys.executable, '-m', 'backend.jobs.backtests', '--once', *args],
                         env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
                         capture_output=True, encoding='utf-8', timeout=40)
    assert run.returncode == 0, run.stderr


def test_submitted_job_retains_inputs_and_result_is_private_after_worker_process(client):
    seed_trend_entry_history()
    response = client.post('/api/v1/backtest-jobs', json=job_request())
    assert response.status_code == 202, response.text
    job = response.json()
    path = f"/api/v1/backtest-jobs/{job['id']}"
    assert job['status'] == 'queued'
    assert job['result_id'] is None
    assert job['request']['codes'] == ['2330']
    assert client.get('/api/v1/backtests').json() == []
    other = second_member(client)[0]
    with other as member:
        assert member.get(path).status_code == 404
        assert member.get('/api/v1/backtest-jobs').json() == []
    # Change the live market AFTER submission; execution must use retained bars.
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).values(open_price=9000, close_price=9000))
        db.commit()
    run_worker_once()
    finished = client.get(path).json()
    assert finished['status'] == 'succeeded', finished
    assert finished['started_at'] is not None
    assert finished['finished_at'] is not None
    result_path = f"/api/v1/backtests/{finished['result_id']}"
    result = client.get(result_path).json()
    assert result['result']['trades'][0]['price'] == 100
    assert result['experiment']['request'] == job['request']
    assert client.get('/api/v1/backtest-jobs').json()[0] == finished
    with other as member:
        assert member.get(result_path).status_code == 404


def test_worker_restart_marks_interrupted_job_failed_without_creating_a_result(client):
    from datetime import datetime, timezone
    from backend.db.models.backtest_job import BacktestJob

    seed_trend_entry_history()
    job = client.post('/api/v1/backtest-jobs', json=job_request()).json()
    path = f"/api/v1/backtest-jobs/{job['id']}"
    # Persisted state left by a terminated process, prepared as a fault fixture.
    with get_session_factory()() as db:
        db.execute(update(BacktestJob).where(BacktestJob.id == job['id'])
                   .values(status='running', started_at=datetime.now(timezone.utc)))
        db.commit()
    assert client.get(path).json()['status'] == 'running'
    run_worker_once('--recover-interrupted')
    failed = client.get(path).json()
    assert failed['status'] == 'failed'
    assert failed['error_code'] == 'worker_interrupted'
    assert failed['finished_at'] is not None
    assert failed['result_id'] is None
    assert client.get('/api/v1/backtests').json() == []
    run_worker_once('--recover-interrupted')
    assert client.get(path).json() == failed


@pytest.mark.parametrize('failure', ['incompatible_snapshot', 'disabled_member'])
def test_unexecutable_job_records_failure_without_a_partial_result(client, failure):
    from copy import deepcopy
    from backend.db.models.backtest_job import BacktestJob

    seed_trend_entry_history()
    with second_member(client)[0] as member:
        job = member.post('/api/v1/backtest-jobs', json=job_request()).json()
        path = f"/api/v1/backtest-jobs/{job['id']}"
        if failure == 'incompatible_snapshot':
            with get_session_factory()() as db:
                row = db.get(BacktestJob, job['id'])
                snapshot = deepcopy(row.experiment_json)
                snapshot['engine_version'] = 'unavailable-engine'
                row.experiment_json = snapshot
                db.commit()
        else:
            assert client.patch('/api/v1/members/2', json={'login_enabled': False}).status_code == 200
        run_worker_once()
        if failure == 'disabled_member':
            from tests.auth_helpers import TEST_PASSWORD
            assert client.patch('/api/v1/members/2', json={'login_enabled': True}).status_code == 200
            assert member.post('/api/v1/users/login', json={'login': 'second', 'password': TEST_PASSWORD}).status_code == 200
        failed = member.get(path).json()
        assert failed['status'] == 'failed'
        assert failed['error_code'] == ('snapshot_unavailable' if failure == 'incompatible_snapshot' else 'execution_failed')
        assert failed['result_id'] is None
        assert failed['started_at'] is not None and failed['finished_at'] is not None
        assert member.get('/api/v1/backtests').json() == []


def test_invalid_or_foreign_submission_does_not_queue_a_job(client):
    seed_trend_entry_history()
    with second_member(client)[0] as member:
        assert member.post('/api/v1/backtest-jobs', json={**job_request(), 'user_id': 1}).status_code == 404
        assert member.post('/api/v1/backtest-jobs', json={**job_request(), 'initial_cash': -1}).status_code == 422
        assert member.post('/api/v1/backtest-jobs', json={**job_request(), 'code': '9999'}).status_code == 400
        assert member.get('/api/v1/backtest-jobs').json() == []
    assert client.get('/api/v1/backtest-jobs').json() == []


def test_job_pages_have_private_cursors_and_unambiguous_timestamps(client):
    from datetime import datetime

    seed_trend_entry_history()
    for _ in range(3):
        assert client.post('/api/v1/backtest-jobs', json=job_request()).status_code == 202
    first = client.get('/api/v1/backtest-jobs', params={'limit': 2}).json()
    second = client.get('/api/v1/backtest-jobs', params={'limit': 2, 'before_id': first[-1]['id']}).json()
    assert len(first) == 2 and len(second) == 1
    assert len({job['id'] for job in first + second}) == 3
    assert datetime.fromisoformat(second[0]['created_at']).utcoffset().total_seconds() == 0
    with second_member(client)[0] as member:
        assert member.get('/api/v1/backtest-jobs', params={'before_id': first[-1]['id']}).status_code == 404
