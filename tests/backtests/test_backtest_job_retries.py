import pytest

from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.backtests.test_backtest_jobs import job_request, run_worker_once


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_repeated_submission_finds_original_job_before_and_after_completion(client):
    seed_trend_entry_history()
    headers = {'Idempotency-Key': 'research-submission-001'}
    original = client.post('/api/v1/backtest-jobs', json=job_request(), headers=headers)
    assert original.status_code == 202, original.text
    repeated = client.post('/api/v1/backtest-jobs', json=job_request(), headers=headers)
    assert repeated.status_code == 202, repeated.text
    assert repeated.json()['id'] == original.json()['id']
    run_worker_once()
    # Deduplication must find the saved job even if current inputs are unusable.
    from backend.db.models.market_data import DailyPrice
    from backend.db.session import get_session_factory
    from sqlalchemy import update
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).values(close_price=0))
        db.commit()
    completed = client.post('/api/v1/backtest-jobs', json=job_request(), headers=headers).json()
    assert completed['id'] == original.json()['id']
    assert completed['status'] == 'succeeded'
    run_worker_once()
    assert len(client.get('/api/v1/backtests').json()) == 1
    assert len(client.get('/api/v1/backtest-jobs').json()) == 1
    conflict = client.post('/api/v1/backtest-jobs', headers=headers,
                           json={**job_request(), 'initial_cash': 200_000})
    assert conflict.status_code == 409


def test_existing_jobs_survive_idempotency_schema_upgrade(client):
    from backend.db.session import create_db_and_tables, get_engine

    seed_trend_entry_history()
    original = client.post('/api/v1/backtest-jobs', json=job_request()).json()
    with get_engine().begin() as db:
        if db.dialect.name == 'sqlite':
            from sqlalchemy import Column, ForeignKeyConstraint, MetaData, Table, select
            metadata = MetaData()
            current = Table('backtest_jobs', metadata, autoload_with=db)
            legacy = Table('backtest_jobs_legacy', metadata, *[
                Column(column.name, column.type, primary_key=column.primary_key, nullable=column.nullable,
                       server_default=column.server_default)
                for column in current.columns if column.name not in ('source_job_id', 'request_fingerprint', 'submission_key')
            ], ForeignKeyConstraint(['owner_id'], ['users.id']), ForeignKeyConstraint(['result_id'], ['backtest_results.id']))
            legacy.create(db)
            names = list(legacy.columns.keys())
            db.execute(legacy.insert().from_select(names, select(*[current.c[name] for name in names])))
            current.drop(db)
            db.exec_driver_sql('ALTER TABLE backtest_jobs_legacy RENAME TO backtest_jobs')
            db.exec_driver_sql('CREATE INDEX ix_backtest_jobs_owner_id ON backtest_jobs(owner_id)')
            db.exec_driver_sql('CREATE INDEX ix_backtest_jobs_status ON backtest_jobs(status)')
        else:
            db.exec_driver_sql('DROP INDEX uq_backtest_jobs_owner_submission')
            for column in ('source_job_id', 'request_fingerprint', 'submission_key'):
                db.exec_driver_sql(f'ALTER TABLE backtest_jobs DROP COLUMN {column}')
        db.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0018_backtest_job_idempotency'")
    create_db_and_tables()
    create_db_and_tables()
    saved = client.get(f"/api/v1/backtest-jobs/{original['id']}").json()
    assert saved['id'] == original['id'] and saved['request'] == original['request']
    assert saved['status'] == 'queued'
    assert saved['submission_key'] is None and saved['source_job_id'] is None
    run_worker_once()
    assert client.get(f"/api/v1/backtest-jobs/{original['id']}").json()['status'] == 'succeeded'
    assert len(client.get('/api/v1/backtest-jobs').json()) == 1


def test_concurrent_submissions_and_member_scopes_keep_one_job_per_intent(client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from fastapi.testclient import TestClient
    from tests.portfolio.test_member_portfolio import second_member

    seed_trend_entry_history()
    headers = {'Idempotency-Key': 'qa-job-001', 'X-MME-Request': '1'}
    barrier = Barrier(3)

    def submit():
        with TestClient(client.app, headers=headers, cookies=client.cookies) as caller:
            barrier.wait(timeout=15)
            return caller.post('/api/v1/backtest-jobs', json=job_request())

    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda _: submit(), range(3)))
    assert [response.status_code for response in responses] == [202, 202, 202]
    ids = {response.json()['id'] for response in responses}
    assert len(ids) == 1
    assert len(client.get('/api/v1/backtest-jobs').json()) == 1
    changed = client.post('/api/v1/backtest-jobs', json={**job_request(), 'initial_cash': 200_000},
                          headers=headers)
    assert changed.status_code == 409
    intentional = client.post('/api/v1/backtest-jobs', json=job_request(),
                              headers={'Idempotency-Key': 'qa-job-002'})
    assert intentional.status_code == 202 and intentional.json()['id'] not in ids
    with second_member(client)[0] as member:
        other = member.post('/api/v1/backtest-jobs', json=job_request(), headers=headers)
        assert other.status_code == 202 and other.json()['id'] not in ids
        assert len(member.get('/api/v1/backtest-jobs').json()) == 1
    assert {job['id'] for job in client.get('/api/v1/backtest-jobs').json()} == ids | {intentional.json()['id']}


def test_failed_retry_preserves_original_and_repeated_retry_finds_same_attempt(client):
    from datetime import datetime, timezone
    from backend.db.models.backtest_job import BacktestJob
    from backend.db.session import get_session_factory
    from tests.portfolio.test_member_portfolio import second_member

    seed_trend_entry_history()
    original = client.post('/api/v1/backtest-jobs', json=job_request()).json()
    path = f"/api/v1/backtest-jobs/{original['id']}"
    assert client.post(path + '/retry', headers={'Idempotency-Key': 'not-failed-yet-001'}).status_code == 409
    with get_session_factory()() as db:
        row = db.get(BacktestJob, original['id'])
        row.status, row.started_at = 'running', datetime.now(timezone.utc)
        db.commit()
    run_worker_once('--recover-interrupted')
    failed = client.get(path).json()
    assert failed['status'] == 'failed'
    headers = {'Idempotency-Key': 'retry-interrupted-001'}
    retried = client.post(path + '/retry', headers=headers)
    assert retried.status_code == 202, retried.text
    attempt = retried.json()
    assert attempt['id'] != original['id']
    assert attempt['source_job_id'] == original['id']
    assert attempt['request'] == original['request']
    repeated = client.post(path + '/retry', headers=headers)
    assert repeated.status_code == 202 and repeated.json()['id'] == attempt['id']
    with second_member(client)[0] as member:
        assert member.post(path + '/retry', headers=headers).status_code == 404
    run_worker_once()
    finished = client.get(f"/api/v1/backtest-jobs/{attempt['id']}").json()
    assert finished['status'] == 'succeeded'
    assert client.post(f"/api/v1/backtest-jobs/{attempt['id']}/retry",
                       headers={'Idempotency-Key': 'already-completed-001'}).status_code == 409
    assert client.get(path).json() == failed
    assert client.post(path + '/retry', headers=headers).json()['id'] == attempt['id']
    assert len(client.get('/api/v1/backtests').json()) == 1


def test_retired_job_is_readable_but_cannot_run_or_return_to_the_queue(client):
    from copy import deepcopy
    from backend.db.models.backtest_job import BacktestJob
    from backend.db.session import get_session_factory
    from backend.jobs.backtests import run_once

    seed_trend_entry_history()
    queued = client.post('/api/v1/backtest-jobs', json=job_request()).json()
    path = f"/api/v1/backtest-jobs/{queued['id']}"
    with get_session_factory()() as db:
        row = db.get(BacktestJob, queued['id'])
        snapshot = deepcopy(row.experiment_json)
        snapshot['strategy']['name'] = snapshot['request']['strategy_name'] = 'retired'
        row.experiment_json = snapshot
        db.commit()
    assert run_once()
    archived = client.get(path).json()
    assert archived['status'] == 'failed' and archived['error_code'] == 'snapshot_unavailable'
    assert archived['request']['strategy_name'] == 'retired'
    assert client.post(path + '/retry').status_code == 409
    assert not run_once()
    assert client.get(path).json() == archived
    assert client.get('/api/v1/backtests').json() == []
