import json
import os
import subprocess
import sys
from time import monotonic, sleep

import pytest

from backend.api.deps import get_twstock_client
from tests.trading.test_atomic_orders import prepare_buy
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.market.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_killed_automation_retains_committed_fill_and_progress_together(client, market_clock, quote_source):
    prepare_buy(client, market_clock, quote_source)
    seed_trend_entry_history(('2317',))
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    for code in ('2317', '2330'):
        assert client.post('/api/v1/watchlist', json={'code': code}).status_code == 201
    assert client.get('/api/v1/strategies/automation/1').status_code == 200
    script = """
from datetime import datetime
from time import sleep
from zoneinfo import ZoneInfo
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.main import create_app
from tests.auth_helpers import TEST_PASSWORD
now = datetime(2025, 10, 10, 10, tzinfo=ZoneInfo('Asia/Taipei'))
class Calendar:
    def raise_for_status(self): pass
    def json(self): return {'stat': 'ok', 'data': [['2025-01-01', '\\u4f11\\u5e02', 'test']]}
def quote(code):
    if code == '2330': sleep(60)
    return {'success': True, 'timestamp': now.timestamp(), 'info': {'name': code}, 'realtime': {'latest_trade_price': '100'}}
with patch('backend.services.market.daily_data_readiness.market_now', lambda: now), \
     patch('backend.services.market.trading_calendar_service.requests.get', lambda *args, **kwargs: Calendar()), \
     patch('backend.services.market.twstock_client.twstock.realtime.get', quote):
    with TestClient(create_app(), headers={'X-MME-Request': '1'}) as client:
        assert client.post('/api/v1/users/login', json={'login': 'readiness', 'password': TEST_PASSWORD}).status_code == 200
        client.post('/api/v1/jobs/run/automation')
"""
    process = subprocess.Popen([sys.executable, '-c', script], env=os.environ.copy(),
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    try:
        deadline = monotonic() + 20
        while monotonic() < deadline:
            assert process.poll() is None, process.stderr.read()
            rows = client.get('/api/v1/jobs/automation').json()
            if rows and rows[0]['counts']['applied'] == 1:
                original = rows[0]
                break
            sleep(0.05)
        else:
            pytest.fail('Automation did not commit its first result.')
        assert original['status'] == 'running'
        assert len(client.get('/api/v1/portfolio/trades').json()) == 1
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
    assert client.post('/api/v1/users/login', json={'login': 'readiness', 'password': TEST_PASSWORD}).status_code == 200
    print(json.dumps(client.get('/api/v1/jobs/automation').json()[0]))
"""
    restarted = subprocess.run([sys.executable, '-c', restart], env=os.environ.copy(), capture_output=True, text=True, timeout=30)
    assert restarted.returncode == 0, restarted.stderr
    result = json.loads(restarted.stdout)
    assert result['run_id'] == original['run_id']
    assert result['status'] == 'failed'
    assert result['reason'] == 'execution_interrupted'
    assert result['counts'] == {'evaluated': 1, 'eligible': 1, 'applied': 1, 'skipped': 0, 'failed': 0}
    assert result['execution_details'] == original['execution_details']
    assert result['finished_at'] is not None
    assert len(client.get('/api/v1/portfolio/trades').json()) == 1
    assert client.get('/api/v1/portfolio').json()['available_cash'] == 99_858
