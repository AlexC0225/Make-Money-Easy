from datetime import datetime, timedelta

import pytest

from backend.config import get_settings
from tests.market.test_minute_capabilities import configure_synthetic_fugle, serve_synthetic_minutes


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def configured_sample(monkeypatch):
    configure_synthetic_fugle(monkeypatch)
    monkeypatch.setenv('MME_MINUTE_TIMESTAMP_LABEL', 'end')
    monkeypatch.setenv('MME_MINUTE_PRICE_ADJUSTMENT', 'unadjusted')
    monkeypatch.setenv('MME_MINUTE_CONTRACT_REFERENCE', 'synthetic-minute-contract-v1')
    get_settings.cache_clear()

    def sample(code, day):
        start = datetime.fromisoformat(f'{day}T09:01:00+08:00')
        return {'symbol': code, 'timeframe': '1', 'type': 'EQUITY', 'market': 'TSE' if code == '2330' else 'OTC',
                'data': [{'date': (start + timedelta(minutes=index)).isoformat(), 'open': 100,
                          'high': 102, 'low': 99, 'close': 101, 'volume': 10} for index in range(270)]}

    serve_synthetic_minutes(monkeypatch, sample)
    return sample


def ready_preflight(client):
    response = client.post('/api/v1/minute-data/preflights', json={
        'codes': ['2330', '6488'], 'dates': ['2025-10-08', '2025-10-09'],
    })
    assert response.status_code == 201, response.text
    assert response.json()['ready_for_retention'] is True
    return response.json()


def test_member_can_read_original_minute_snapshot_after_later_sync_and_restart(client, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.main import create_app
    from tests.portfolio.test_member_portfolio import second_member

    sample = configured_sample(monkeypatch)
    preflight = ready_preflight(client)
    response = client.post('/api/v1/minute-data/syncs', json={'preflight_id': preflight['id']})
    assert response.status_code == 201, response.text
    first_job = response.json()
    assert first_job['status'] == 'succeeded'
    snapshot_url = f"/api/v1/minute-data/snapshots/{first_job['snapshot_id']}"
    snapshot = client.get(snapshot_url).json()
    assert snapshot['source'] == 'fugle'
    assert snapshot['granularity'] == '1m'
    assert snapshot['permission_declaration']['reference'] == 'synthetic-test-contract'
    assert snapshot['contract']['reference'] == 'synthetic-minute-contract-v1'
    assert len(snapshot['samples']) == 4
    assert snapshot['samples'][0]['payload'] == sample('2330', '2025-10-08')
    assert snapshot['samples'][0]['quality']['first_price_time'] == '2025-10-08T09:01:00+08:00'

    def revised_sample(code, day):
        payload = sample(code, day)
        payload['data'][0]['close'] = 102
        return payload

    serve_synthetic_minutes(monkeypatch, revised_sample)
    second = client.post('/api/v1/minute-data/syncs', json={'preflight_id': preflight['id']}).json()
    assert second['status'] == 'succeeded'
    assert second['snapshot_id'] != first_job['snapshot_id']
    revised = client.get(f"/api/v1/minute-data/snapshots/{second['snapshot_id']}").json()
    assert revised['samples'][0]['payload']['data'][0]['close'] == 102
    assert revised['content_hash'] != snapshot['content_hash']
    assert client.get(snapshot_url).json() == snapshot
    with second_member(client)[0] as member:
        assert member.get(snapshot_url).json() == snapshot
        assert member.get(f"/api/v1/minute-data/syncs/{first_job['id']}").json() == first_job
        assert member.post('/api/v1/minute-data/syncs', json={'preflight_id': preflight['id']}).status_code == 403
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as restarted:
        assert restarted.get(snapshot_url).json() == snapshot
        assert restarted.get('/api/v1/minute-data/syncs').json()[0] == second


def test_old_preflight_cannot_authorize_storage_after_permission_is_revoked(client, monkeypatch):
    import requests

    configured_sample(monkeypatch)
    preflight = ready_preflight(client)
    monkeypatch.setenv('MME_MINUTE_MEMBER_SHARING_ALLOWED', 'false')
    get_settings.cache_clear()
    previous_get = requests.get

    def denied_fetch(url, **kwargs):
        assert not url.startswith('https://api.fugle.tw/'), 'Revoked permissions must prevent source requests.'
        return previous_get(url, **kwargs)

    monkeypatch.setattr(requests, 'get', denied_fetch)
    response = client.post('/api/v1/minute-data/syncs', json={'preflight_id': preflight['id']})
    assert response.status_code == 409
    assert client.get('/api/v1/minute-data/syncs').json() == []


def test_partial_sync_retains_raw_gap_and_records_failed_pair_then_retry_without_overwrite(client, monkeypatch):
    import requests

    sample = configured_sample(monkeypatch)
    preflight = ready_preflight(client)
    earlier_get = requests.get
    calls = []

    class Limited:
        status_code = 429

        def json(self):
            return {'message': 'secret provider response must not be saved'}

    def limited_get(url, **kwargs):
        if not url.startswith('https://api.fugle.tw/'):
            return earlier_get(url, **kwargs)
        code, day = url.rsplit('/', 1)[-1], kwargs['params']['from']
        calls.append((code, day))
        if len(calls) == 2:
            return Limited()
        response = earlier_get(url, **kwargs)
        original = response.json

        def with_gap():
            payload = original()
            del payload['data'][1]
            return payload

        response.json = with_gap
        return response

    monkeypatch.setattr(requests, 'get', limited_get)
    response = client.post('/api/v1/minute-data/syncs', json={'preflight_id': preflight['id']})
    assert response.status_code == 201, response.text
    job = response.json()
    assert job['status'] == 'partial'
    assert job['error_code'] == 'source_rate_limited'
    assert calls == [('2330', '2025-10-08'), ('2330', '2025-10-09')]
    assert job['failed_sample'] == {'code': '2330', 'date': '2025-10-09', 'retryable': True}
    snapshot_url = f"/api/v1/minute-data/snapshots/{job['snapshot_id']}"
    snapshot = client.get(snapshot_url).json()
    assert len(snapshot['samples']) == 1
    assert len(snapshot['samples'][0]['payload']['data']) == 269
    assert snapshot['samples'][0]['payload']['data'][1]['date'] == '2025-10-08T09:03:00+08:00'
    assert snapshot['samples'][0]['quality']['gaps'][0]['missing_labels'] == 1
    assert 'secret provider response' not in str(snapshot) + str(job)
    serve_synthetic_minutes(monkeypatch, sample)
    retry = client.post(f"/api/v1/minute-data/syncs/{job['id']}/retry")
    assert retry.status_code == 201, retry.text
    assert retry.json()['status'] == 'succeeded'
    assert retry.json()['retry_of'] == job['id']
    assert retry.json()['snapshot_id'] != job['snapshot_id']
    fresh = client.get(f"/api/v1/minute-data/snapshots/{retry.json()['snapshot_id']}").json()
    assert len(fresh['samples']) == 4
    assert client.get('/api/v1/strategies/research-capabilities').json()['intraday']['backtest_available'] is False
    assert client.get(snapshot_url).json() == snapshot
    assert client.get(f"/api/v1/minute-data/syncs/{job['id']}").json() == job


def test_terminated_sync_is_reported_as_interrupted_after_restart(client, monkeypatch, tmp_path):
    import os
    import subprocess
    import sys
    from time import monotonic, sleep
    from fastapi.testclient import TestClient
    from backend.main import create_app

    configured_sample(monkeypatch)
    preflight = ready_preflight(client)
    script = '''
import os
import time
import requests
from fastapi.testclient import TestClient
from backend.main import create_app
def wait_for_provider(*args, **kwargs):
    time.sleep(300)
requests.get = wait_for_provider
with TestClient(create_app(), headers={'X-MME-Request': '1'}, cookies={'mme_session': os.environ['TEST_SESSION']}) as client:
    client.post('/api/v1/minute-data/syncs', json={'preflight_id': os.environ['TEST_PREFLIGHT']})
'''
    env = {**os.environ, 'TEST_SESSION': client.cookies.get('mme_session'), 'TEST_PREFLIGHT': preflight['id']}
    with (tmp_path / 'minute-process.log').open('w', encoding='utf-8') as log:
        process = subprocess.Popen([sys.executable, '-c', script], env=env, stdout=log, stderr=log)
        try:
            deadline = monotonic() + 15
            while monotonic() < deadline:
                assert process.poll() is None, 'Minute sync child stopped unexpectedly.'
                jobs = client.get('/api/v1/minute-data/syncs').json()
                if jobs and jobs[0]['status'] == 'running':
                    break
                sleep(0.1)
            else:
                pytest.fail('Minute sync did not begin within 15 seconds.')
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as restarted:
        failed = restarted.get(f"/api/v1/minute-data/syncs/{jobs[0]['id']}").json()
        assert failed['status'] == 'failed'
        assert failed['error_code'] == 'sync_interrupted'
        assert failed['finished_at'] is not None
        assert failed['snapshot_id'] is None


def test_nonfinite_source_number_finishes_partial_and_keeps_preceding_sample(client, monkeypatch):
    import json

    sample = configured_sample(monkeypatch)
    preflight = ready_preflight(client)

    def invalid_number(code, day):
        payload = sample(code, day)
        if day == '2025-10-09':
            payload['data'][0]['open'] = json.loads('1e400')
        return payload

    serve_synthetic_minutes(monkeypatch, invalid_number)
    response = client.post('/api/v1/minute-data/syncs', json={'preflight_id': preflight['id']})
    assert response.status_code == 201, response.text
    job = response.json()
    assert job['status'] == 'partial'
    assert job['error_code'] == 'source_invalid_response'
    assert job['finished_at'] is not None
    assert job['failed_sample'] == {'code': '2330', 'date': '2025-10-09', 'retryable': False}
    snapshot = client.get(f"/api/v1/minute-data/snapshots/{job['snapshot_id']}").json()
    assert len(snapshot['samples']) == 1
    assert snapshot['samples'][0]['payload'] == sample('2330', '2025-10-08')
    assert client.get(f"/api/v1/minute-data/syncs/{job['id']}").json() == job
