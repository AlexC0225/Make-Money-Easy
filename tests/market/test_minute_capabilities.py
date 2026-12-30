import pytest

from tests.market.test_daily_data_readiness import market_clock


def configure_synthetic_fugle(monkeypatch):
    from backend.config import get_settings
    for key, value in {
        'MINUTE_DATA_SOURCE': 'fugle', 'MINUTE_PERMISSION_REFERENCE': 'synthetic-test-contract',
        'MINUTE_RETENTION_ALLOWED': 'true', 'MINUTE_MEMBER_SHARING_ALLOWED': 'true',
        'MINUTE_COST_CONFIRMED': 'true', 'MINUTE_FUGLE_API_KEY': 'synthetic-minute-key',
    }.items():
        monkeypatch.setenv('MME_' + key, value)
    get_settings.cache_clear()


def serve_synthetic_minutes(monkeypatch, payload):
    import json
    import requests
    original_get = requests.get

    def get(url, **kwargs):
        if not url.startswith('https://api.fugle.tw/'):
            return original_get(url, **kwargs)
        assert '/historical/candles/' in url
        response = requests.Response()
        response.status_code = 200
        content = payload(url.rsplit('/', 1)[-1], kwargs['params']['from']) if callable(payload) else payload
        response._content = json.dumps(content).encode('utf-8')
        return response

    monkeypatch.setattr(requests, 'get', get)


def test_member_can_inspect_candidate_sources_without_treating_documentation_as_authorization(client):
    response = client.get('/api/v1/minute-data/capabilities')
    assert response.status_code == 200, response.text
    report = response.json()
    assert report['status'] == 'not_configured'
    assert report['selected_source'] is None
    assert report['ready_for_retention'] is False
    sources = {source['id']: source for source in report['sources']}
    assert set(sources) == {'fugle', 'shioaji', 'twse_trade_file'}
    for source in sources.values():
        assert source['verification'] == 'documentation_only'
        assert source['checked_on'] == '2026-10-26'
        for field in ('history_range', 'frequency', 'stock_scope', 'timezone', 'adjustment',
                      'rate_limits', 'retention_permission', 'member_sharing_permission', 'cost_conditions'):
            assert source['fields'][field]['value']
            assert source['fields'][field]['source_url'].startswith('https://')
    assert '2023-05-23' in sources['fugle']['fields']['history_range']['value']
    assert '30' in sources['shioaji']['fields']['history_range']['value']
    assert '最近一年' in sources['twse_trade_file']['fields']['history_range']['value']
    assert '未確認' in sources['fugle']['fields']['member_sharing_permission']['value']


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_unconfigured_preflight_is_retained_as_not_ready_and_readable_after_restart(client):
    from fastapi.testclient import TestClient
    from backend.main import create_app
    from tests.portfolio.test_member_portfolio import second_member

    request = {'codes': ['2330', '6488'], 'dates': ['2025-10-08', '2025-10-09']}
    response = client.post('/api/v1/minute-data/preflights', json=request)
    assert response.status_code == 201, response.text
    report = response.json()
    assert report['status'] == 'not_configured'
    assert report['external_check_performed'] is False
    assert report['ready_for_retention'] is False
    assert report['request'] == request
    assert report['observations'] == []
    with second_member(client)[0] as member:
        assert member.get(f"/api/v1/minute-data/preflights/{report['id']}").json() == report
        assert member.post('/api/v1/minute-data/preflights', json=request).status_code == 403
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as restarted:
        assert restarted.get('/api/v1/minute-data/preflights').json()[0] == report


def test_selected_source_without_storage_and_member_rights_is_explicitly_not_ready(client, monkeypatch):
    monkeypatch.setenv('MME_MINUTE_DATA_SOURCE', 'fugle')
    from backend.config import get_settings
    get_settings.cache_clear()
    response = client.post('/api/v1/minute-data/preflights', json={
        'codes': ['2330'], 'dates': ['2025-10-09'],
    })
    assert response.status_code == 201, response.text
    report = response.json()
    assert report['selected_source'] == 'fugle'
    assert report['status'] == 'permission_missing'
    assert report['ready_for_retention'] is False
    assert report['external_check_performed'] is False
    assert '保存' in report['reason'] and '成員' in report['reason']
    assert client.get('/api/v1/minute-data/capabilities').json()['status'] == 'permission_missing'


@pytest.mark.parametrize('http_status,status,error_code', [
    (401, 'permission_missing', 'source_access_denied'),
    (403, 'permission_missing', 'source_access_denied'),
    (429, 'insufficient_data', 'source_rate_limited'),
    (404, 'insufficient_data', 'source_data_missing'),
    (503, 'insufficient_data', 'source_unavailable'),
])
def test_bounded_source_preflight_classifies_errors_and_never_exposes_credentials(client, monkeypatch, http_status, status, error_code):
    import requests

    configure_synthetic_fugle(monkeypatch)
    calls = []
    original_get = requests.get

    def get(url, **kwargs):
        if not url.startswith('https://api.fugle.tw/'):
            return original_get(url, **kwargs)
        calls.append(url)
        assert url == 'https://api.fugle.tw/marketdata/v1.0/stock/historical/candles/2330'
        assert kwargs['params']['timeframe'] == '1'
        assert kwargs['params']['from'] == kwargs['params']['to'] == '2025-10-09'
        assert kwargs['allow_redirects'] is False
        response = requests.Response()
        response.status_code = http_status
        response._content = b'{"message":"synthetic-minute-key must never be reflected"}'
        return response

    monkeypatch.setattr(requests, 'get', get)
    response = client.post('/api/v1/minute-data/preflights', json={
        'codes': ['2330', '6488'], 'dates': ['2025-10-09', '2025-10-08'],
    })
    assert response.status_code == 201, response.text
    report = response.json()
    assert report['status'] == status
    assert report['external_check_performed'] is True
    assert report['observations'][0]['error_code'] == error_code
    assert report['ready_for_retention'] is False
    assert len(calls) == 1  # Stop this bounded probe after provider errors; no hidden retries.
    assert 'synthetic-minute-key' not in response.text
    assert client.get(f"/api/v1/minute-data/preflights/{report['id']}").json() == report


def test_minute_preflight_reports_original_time_gaps_and_invalid_fields_without_filling_bars(client, monkeypatch):
    configure_synthetic_fugle(monkeypatch)
    payload = {'symbol': '2330', 'timeframe': '1', 'type': 'EQUITY', 'market': 'TSE', 'data': [
        {'date': '2025-10-09T09:01:00+08:00', 'open': 100, 'high': 102, 'low': 99, 'close': 101, 'volume': 10},
        {'date': '2025-10-09T09:03:00+08:00', 'open': 101, 'high': 102, 'low': 100, 'close': 101, 'volume': 0},
        {'date': '2025-10-09T09:03:00+08:00', 'open': 101, 'high': 90, 'low': 100, 'close': 101, 'volume': -1},
        {'date': '2025-10-09T09:04:00', 'open': 101, 'high': 102, 'low': 100, 'close': 101, 'volume': 10},
    ]}
    serve_synthetic_minutes(monkeypatch, payload)
    response = client.post('/api/v1/minute-data/preflights', json={'codes': ['2330'], 'dates': ['2025-10-09']})
    assert response.status_code == 201, response.text
    report = response.json()
    quality = report['observations'][0]['quality']
    assert quality['bar_count'] == 4
    assert quality['granularity'] == '1m'
    assert quality['first_price_time'] == '2025-10-09T09:01:00+08:00'
    assert quality['last_price_time'] == '2025-10-09T09:03:00+08:00'
    assert quality['gaps'] == [{'after': '2025-10-09T09:01:00+08:00', 'before': '2025-10-09T09:03:00+08:00', 'missing_labels': 1, 'cause': 'unknown'}]
    assert {'duplicate_timestamp', 'invalid_ohlc', 'invalid_volume', 'unknown_timezone'} <= set(quality['issues'])
    assert quality['zero_volume_bars'] == 1
    assert quality['timestamp_label'] == 'unknown'
    assert quality['adjustment'] == 'unknown'
    assert report['status'] == 'insufficient_data' and report['ready_for_retention'] is False
    assert client.get('/api/v1/backtests').json() == []


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_declared_source_contract_and_complete_fixed_samples_produce_a_scoped_available_report(client, monkeypatch):
    from datetime import datetime, timedelta
    from backend.config import get_settings

    configure_synthetic_fugle(monkeypatch)
    monkeypatch.setenv('MME_MINUTE_TIMESTAMP_LABEL', 'end')
    monkeypatch.setenv('MME_MINUTE_PRICE_ADJUSTMENT', 'unadjusted')
    monkeypatch.setenv('MME_MINUTE_CONTRACT_REFERENCE', 'synthetic-provider-contract-v1')
    get_settings.cache_clear()

    def sample(code, day):
        # Entirely synthetic regular one-minute sessions, right-labelled. This
        # fixture verifies the checker, not a real provider's market coverage.
        start = datetime.fromisoformat(f'{day}T09:01:00+08:00')
        return {'symbol': code, 'timeframe': '1', 'type': 'EQUITY', 'market': 'TSE' if code == '2330' else 'OTC',
                'data': [{'date': (start + timedelta(minutes=index)).isoformat(), 'open': 100,
                          'high': 102, 'low': 99, 'close': 101, 'volume': 10} for index in range(270)]}

    serve_synthetic_minutes(monkeypatch, sample)
    request = {'codes': ['2330', '6488'], 'dates': ['2025-10-08', '2025-10-09']}
    response = client.post('/api/v1/minute-data/preflights', json=request)
    assert response.status_code == 201, response.text
    report = response.json()
    assert report['status'] == 'available'
    assert report['ready_for_retention'] is True
    assert report['availability_scope'] == 'requested_symbol_dates_only'
    assert report['contract']['basis'] == 'deployment_declaration'
    assert len(report['observations']) == 4
    for observation in report['observations']:
        quality = observation['quality']
        assert quality['bar_count'] == 270
        assert quality['issues'] == [] and quality['gaps'] == []
        assert quality['timestamp_label'] == 'end' and quality['adjustment'] == 'unadjusted'
        assert quality['session_boundaries_covered'] is True
        assert quality['volume_unit'] == 'board_lot'
    assert client.get(f"/api/v1/minute-data/preflights/{report['id']}").json() == report
    # An available preflight does not implement storage or intraday strategies.
    assert client.get('/api/v1/strategies/research-capabilities').json()['intraday']['backtest_available'] is False


@pytest.mark.parametrize('day,today', [('2025-10-09', '2025-10-08'), ('2025-10-11', '2025-10-13')])
def test_preflight_does_not_request_future_or_closed_session_minutes(client, monkeypatch, market_clock, day, today):
    from datetime import datetime
    import requests
    market_clock['now'] = datetime.fromisoformat(f'{today}T18:00:00+08:00')
    configure_synthetic_fugle(monkeypatch)
    original_get = requests.get

    def get(url, **kwargs):
        assert not url.startswith('https://api.fugle.tw/'), 'Invalid sessions must not request provider data.'
        return original_get(url, **kwargs)

    monkeypatch.setattr(requests, 'get', get)
    response = client.post('/api/v1/minute-data/preflights', json={'codes': ['2330'], 'dates': [day]})
    assert response.status_code == 201, response.text
    report = response.json()
    assert report['status'] == 'insufficient_data'
    assert report['external_check_performed'] is False
    assert report['error_code'] == 'invalid_sample_dates'


def test_unrepresentable_provider_price_is_reported_without_losing_the_preflight(client, monkeypatch):
    configure_synthetic_fugle(monkeypatch)
    serve_synthetic_minutes(monkeypatch, {'symbol': '2330', 'timeframe': '1', 'type': 'EQUITY', 'market': 'TSE', 'data': [
        {'date': '2025-10-09T09:01:00+08:00', 'open': 10 ** 400, 'high': 102, 'low': 99, 'close': 101, 'volume': 10},
    ]})
    response = client.post('/api/v1/minute-data/preflights', json={'codes': ['2330'], 'dates': ['2025-10-09']})
    assert response.status_code == 201, response.text
    report = response.json()
    assert report['status'] == 'insufficient_data'
    assert 'invalid_ohlc' in report['observations'][0]['quality']['issues']
    assert client.get(f"/api/v1/minute-data/preflights/{report['id']}").json() == report


def test_preflight_retains_its_nonsecret_permission_reference_after_deployment_changes(client, monkeypatch):
    from backend.config import get_settings

    monkeypatch.setenv('MME_MINUTE_DATA_SOURCE', 'fugle')
    monkeypatch.setenv('MME_MINUTE_PERMISSION_REFERENCE', 'workspace-license-v1')
    monkeypatch.setenv('MME_MINUTE_RETENTION_ALLOWED', 'true')
    get_settings.cache_clear()
    response = client.post('/api/v1/minute-data/preflights', json={'codes': ['2330'], 'dates': ['2025-10-09']})
    assert response.status_code == 201, response.text
    report = response.json()
    assert report['permission_declaration']['reference'] == 'workspace-license-v1'
    assert report['permission_declaration']['retention_confirmed'] is True
    assert report['permission_declaration']['member_sharing_confirmed'] is False
    monkeypatch.setenv('MME_MINUTE_PERMISSION_REFERENCE', 'workspace-license-v2')
    monkeypatch.setenv('MME_MINUTE_RETENTION_ALLOWED', 'false')
    get_settings.cache_clear()
    assert client.get('/api/v1/minute-data/capabilities').json()['permission_declaration']['reference'] == 'workspace-license-v2'
    assert client.get(f"/api/v1/minute-data/preflights/{report['id']}").json() == report
