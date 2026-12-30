import pytest

from backend.api.deps import get_twstock_client
from backend.services.market.twstock_client import TwStockClientError
from tests.market.test_stocks import FakeTwStockClient


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


class MixedHistoryClient(FakeTwStockClient):
    def get_history_range(self, code, start_date, end_date):
        if code == '2317':
            raise TwStockClientError('History source unavailable for 2317.')
        return super().get_history_range(code, start_date, end_date)


class InvalidStockSource(FakeTwStockClient):
    def list_stock_universe(self):
        rows = super().list_stock_universe()
        rows[1]['name'] = None
        return rows


def test_sync_reports_partial_completion_and_retains_per_stock_failure(client):
    client.app.dependency_overrides[get_twstock_client] = MixedHistoryClient
    response = client.post('/api/v1/jobs/sync/history-range', json={
        'codes': ['2330', '2317'],
        'start_date': '2026-03-24', 'end_date': '2026-03-26',
        'run_id': 'mixed-history-progress',
    })
    assert response.status_code == 200, response.text
    response = client.get('/api/v1/jobs/sync/progress/mixed-history-progress')
    assert response.status_code == 200, response.text
    progress = response.json()
    assert progress['status'] == 'partial'
    assert progress['completed_codes'] == 2
    assert progress['synced_codes'] == 1
    assert progress['failed_codes'] == ['2317']
    failed = next(item for item in progress['results'] if item['code'] == '2317')
    assert failed['status'] == 'failed'
    assert failed['reason'] == 'History source unavailable for 2317.'


def test_sync_progress_can_be_read_in_a_fresh_api_process(client):
    import json
    import os
    import subprocess
    import sys

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    response = client.post('/api/v1/jobs/sync/history-range', json={
        'codes': ['2330'], 'start_date': '2026-03-24', 'end_date': '2026-03-26',
        'run_id': 'durable-history-progress',
    })
    assert response.status_code == 200, response.text
    script = """
import json
from fastapi.testclient import TestClient
from backend.main import create_app
from tests.auth_helpers import TEST_PASSWORD
with TestClient(create_app(), headers={'X-MME-Request': '1'}) as client:
    login = client.post('/api/v1/users/login', json={'login': 'researcher', 'password': TEST_PASSWORD})
    assert login.status_code == 200
    response = client.get('/api/v1/jobs/sync/progress/durable-history-progress')
    print(json.dumps({'status': response.status_code, 'body': response.json()}))
"""
    process = subprocess.run([sys.executable, '-c', script], env=os.environ.copy(),
                             capture_output=True, text=True, timeout=30)
    assert process.returncode == 0, process.stderr
    response = json.loads(process.stdout)
    assert response['status'] == 200, response
    assert response['body']['status'] == 'completed'
    assert response['body']['synced_codes'] == 1
    assert response['body']['results'][0]['code'] == '2330'


def test_sync_without_client_identifier_is_discoverable_and_cannot_overwrite_history(client):
    from tests.portfolio.test_member_portfolio import second_member

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    first = client.post('/api/v1/jobs/sync/stocks')
    assert first.status_code == 200, first.text
    run_id = first.json()['run_id']
    progress = client.get(f'/api/v1/jobs/sync/progress/{run_id}').json()
    listing = client.get('/api/v1/jobs/sync/progress')
    assert listing.status_code == 200, listing.text
    assert [row['run_id'] for row in listing.json()] == [run_id]
    duplicate = client.post(f'/api/v1/jobs/sync/stocks?run_id={run_id}')
    assert duplicate.status_code == 409, duplicate.text
    invalid = client.post('/api/v1/jobs/sync/history-range', json={
        'codes': ['2330'], 'start_date': 'invalid', 'end_date': '2026-03-26', 'run_id': run_id,
    })
    assert invalid.status_code == 400
    assert client.get(f'/api/v1/jobs/sync/progress/{run_id}').json() == progress
    with second_member(client)[0] as member:
        assert member.get('/api/v1/jobs/sync/progress').status_code == 403
        assert member.get(f'/api/v1/jobs/sync/progress/{run_id}').status_code == 403


def test_sync_retains_missing_data_reason_instead_of_reporting_complete(client):
    class IncompleteSource(FakeTwStockClient):
        def get_history_range(self, code, start_date, end_date):
            return super().get_history_range(code, start_date, end_date)[:1]

    client.app.dependency_overrides[get_twstock_client] = IncompleteSource
    submitted = client.post('/api/v1/jobs/sync/history-range', json={
        'codes': ['2330'], 'start_date': '2026-03-24', 'end_date': '2026-03-26',
    })
    assert submitted.status_code == 200, submitted.text
    result = client.get(f"/api/v1/jobs/sync/progress/{submitted.json()['run_id']}").json()
    assert result['status'] == 'partial'
    assert result['pending_codes'] == ['2330']
    assert result['results'][0]['status'] == 'pending'
    assert result['results'][0]['reason'] == submitted.json()['readiness']['2330']['reason']


def test_single_stock_sync_and_skipped_schedule_are_retained(client, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from backend.jobs.sync_workspace_data import run_close_sync_workspace_data_job

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    single = client.post('/api/v1/stocks/2330/sync?year=2026&month=3')
    assert single.status_code == 200, single.text
    assert client.get(f"/api/v1/jobs/sync/progress/{single.json()['run_id']}").status_code == 200
    monkeypatch.setattr('backend.services.market.daily_data_readiness.market_now', lambda: datetime(2026, 10, 24, 10, tzinfo=ZoneInfo('Asia/Taipei')))
    skipped = run_close_sync_workspace_data_job()
    progress = client.get(f"/api/v1/jobs/sync/progress/{skipped['run_id']}")
    assert progress.status_code == 200, progress.text
    assert progress.json()['status'] == 'skipped'
    assert progress.json()['error_message'] == 'non_trading_day'
    assert progress.json()['finished_at'] is not None


def test_failed_stock_universe_no_longer_reports_a_stock_as_running(client):
    client.app.dependency_overrides[get_twstock_client] = InvalidStockSource
    response = client.post('/api/v1/jobs/sync/stocks?run_id=failed-universe')
    assert response.status_code == 500
    result = client.get('/api/v1/jobs/sync/progress/failed-universe').json()
    assert result['status'] == 'failed'
    assert result['synced_codes'] == 1
    assert result['failed_codes'] == ['2317']
    assert result['current_code'] is None


def test_sync_process_interruption_preserves_completed_stocks_and_ends_on_restart(client):
    import json
    import os
    import subprocess
    import sys
    from time import monotonic, sleep

    script = """
from time import sleep
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.api.deps import get_twstock_client
from tests.auth_helpers import TEST_PASSWORD
from tests.market.test_stocks import FakeTwStockClient
class SlowSource(FakeTwStockClient):
    def get_history_range(self, code, start_date, end_date):
        if code == '2317':
            sleep(60)
        return super().get_history_range(code, start_date, end_date)
app = create_app()
app.dependency_overrides[get_twstock_client] = SlowSource
with TestClient(app, headers={'X-MME-Request': '1'}) as client:
    assert client.post('/api/v1/users/login', json={'login': 'researcher', 'password': TEST_PASSWORD}).status_code == 200
    client.post('/api/v1/jobs/sync/history-range', json={
        'codes': ['2330', '2317'], 'start_date': '2026-03-24', 'end_date': '2026-03-26',
        'run_id': 'interrupted-sync',
    })
"""
    process = subprocess.Popen([sys.executable, '-c', script], env=os.environ.copy(),
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    path = '/api/v1/jobs/sync/progress/interrupted-sync'
    try:
        deadline = monotonic() + 20
        while monotonic() < deadline:
            assert process.poll() is None, process.stderr.read()
            response = client.get(path)
            if response.status_code == 200 and response.json()['current_code'] == '2317':
                break
            sleep(0.05)
        else:
            pytest.fail('Sync did not reach the second stock.')
        process.terminate()
        process.wait(timeout=10)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        process.stderr.close()
    restart = """
import json
from fastapi.testclient import TestClient
from backend.main import create_app
from tests.auth_helpers import TEST_PASSWORD
with TestClient(create_app(), headers={'X-MME-Request': '1'}) as client:
    assert client.post('/api/v1/users/login', json={'login': 'researcher', 'password': TEST_PASSWORD}).status_code == 200
    response = client.get('/api/v1/jobs/sync/progress/interrupted-sync')
    assert response.status_code == 200
    print(json.dumps(response.json()))
"""
    restarted = subprocess.run([sys.executable, '-c', restart], env=os.environ.copy(), capture_output=True, text=True, timeout=30)
    assert restarted.returncode == 0, restarted.stderr
    progress = json.loads(restarted.stdout)
    assert progress['status'] == 'failed'
    assert progress['error_message'] == '同步程序已中斷，已完成的個股結果已保留。請建立新的同步任務以繼續。'
    assert progress['synced_codes'] == 1
    assert progress['completed_codes'] == 1
    assert progress['results'][0]['code'] == '2330'
    assert progress['finished_at'] is not None
