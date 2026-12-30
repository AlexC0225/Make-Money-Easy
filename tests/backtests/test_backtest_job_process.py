import os
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4

import pytest
from sqlalchemy import text

from backend.db.session import get_engine
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.backtests.test_backtest_jobs import job_request, run_worker_once


@pytest.mark.parametrize('database_url', ['postgresql'], indirect=True)
def test_killed_worker_is_explicitly_failed_and_retry_commits_only_one_result(client, tmp_path):
    seed_trend_entry_history()
    original = client.post('/api/v1/backtest-jobs', json=job_request(),
                           headers={'Idempotency-Key': 'process-interruption-001'}).json()
    path = f"/api/v1/backtest-jobs/{original['id']}"
    lock_key = uuid4().int % (2 ** 31)
    # Database fault fixture: hold result insertion so the real worker cannot
    # finish before termination. All outcome assertions use the public API.
    with get_engine().begin() as db:
        db.execute(text(f"""
            CREATE FUNCTION hold_backtest_result() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                PERFORM pg_advisory_xact_lock({lock_key});
                RETURN NEW;
            END $$
        """))
        db.execute(text('CREATE TRIGGER hold_result BEFORE INSERT ON backtest_results '
                        'FOR EACH ROW EXECUTE FUNCTION hold_backtest_result()'))
    with get_engine().connect() as guard, (tmp_path / 'worker-error.log').open('w', encoding='utf-8') as errors:
        guard.execute(text('SELECT pg_advisory_lock(:key)'), {'key': lock_key})
        process = subprocess.Popen([sys.executable, '-m', 'backend.jobs.backtests', '--once'],
                                   env=os.environ.copy(), stdout=subprocess.DEVNULL, stderr=errors,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        try:
            deadline = monotonic() + 20
            while monotonic() < deadline:
                assert process.poll() is None, 'Worker stopped before entering running state.'
                if client.get(path).json()['status'] == 'running':
                    break
                sleep(0.05)
            else:
                pytest.fail('Worker did not persist running state within 20 seconds.')
            process.terminate()
            process.wait(timeout=10)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
            guard.execute(text('SELECT pg_advisory_unlock(:key)'), {'key': lock_key})
    assert client.get('/api/v1/backtests').json() == []
    run_worker_once('--recover-interrupted')
    failed = client.get(path).json()
    assert failed['status'] == 'failed' and failed['error_code'] == 'worker_interrupted'
    retry_headers = {'Idempotency-Key': 'process-interruption-retry-001'}
    attempt = client.post(path + '/retry', headers=retry_headers)
    assert attempt.status_code == 202, attempt.text
    run_worker_once()
    repeated = client.post(path + '/retry', headers=retry_headers).json()
    assert repeated['id'] == attempt.json()['id']
    assert repeated['status'] == 'succeeded'
    assert repeated['source_job_id'] == original['id']
    run_worker_once('--recover-interrupted')
    assert client.get(path).json() == failed
    assert len(client.get('/api/v1/backtests').json()) == 1
    assert len(client.get('/api/v1/backtest-jobs').json()) == 2
