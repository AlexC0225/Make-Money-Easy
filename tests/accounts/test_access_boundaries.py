"""Identity-sensitive payloads and side effects in addition to the full route matrix."""

from fastapi.testclient import TestClient
import pytest

from backend.api.deps import get_twstock_client
from backend.config import get_settings
from backend.services.evidence import public_analysis
from backend.services.market import intraday
from backend.services.portfolio import personal_assets
from tests.accounts.test_local_mode import connect, workspace  # noqa: F401
from tests.auth_helpers import TEST_PASSWORD
from tests.market.test_intraday import chart, yahoo  # noqa: F401
from tests.market.test_stocks import FakeTwStockClient
from tests.portfolio.test_member_portfolio import second_member
from tests.portfolio.test_personal_assets import example, workbook
from tests.selection.test_scenario_history import market  # noqa: F401


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_password_admin_cannot_read_or_replace_local_snapshot(client, monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail('a forbidden request reached a model provider')

    monkeypatch.setattr(public_analysis, 'connection_state', fail)
    monkeypatch.setattr(public_analysis, '_ask', fail)
    personal_assets.import_google(example())
    before = personal_assets.SNAPSHOT_PATH.read_bytes()
    history = personal_assets.read_share_history()
    assets = '/api/v1/personal-assets'
    for suffix in ('', '/history', '/checks', '/research/status'):
        assert client.get(assets + suffix).status_code == 403
    assert client.post(assets + '/import', content=workbook(example())).status_code == 403
    assert personal_assets.SNAPSHOT_PATH.read_bytes() == before
    assert personal_assets.read_share_history() == history


def test_local_proxy_can_read_both_breakout_reports(market, tmp_path, monkeypatch):
    key = tmp_path / 'local-proxy.key'
    monkeypatch.setattr(get_settings(), 'local_proxy_key_file', key)
    with connect('172.23.0.7') as client:
        client.headers['X-MME-Local-Proxy'] = key.read_text(encoding='ascii').strip()
        history = client.get('/api/v1/desk/breakout/history?code=2330')
        forward = client.get('/api/v1/desk/breakout/forward')
        assert history.status_code == forward.status_code == 200
        assert len(history.json()['report']['trades']) == 2
        assert forward.json()['total'] == 0


def test_only_active_members_can_read_quotes_and_trigger_intraday_lookup(client, yahoo):
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    price = '/api/v1/market/intraday?market=TW&symbol=2330'
    quotes = '/api/v1/watchlist/quotes'

    def assert_denied(user):
        intraday._snapshot.cache_clear()
        before = (len(yahoo.calls), len(yahoo.page_calls))
        assert user.get(price).status_code == user.get(quotes).status_code == 401
        assert (len(yahoo.calls), len(yahoo.page_calls)) == before

    with TestClient(client.app, headers={'X-MME-Request': '1'}) as anonymous:
        assert_denied(anonymous)
    with second_member(client)[0] as member:
        assert client.post('/api/v1/watchlist', json={'code': '2330', 'note': 'private'}).status_code == 201
        yahoo.replies.append((200, chart()))
        for user in (client, member):
            response = user.get(price)
            assert response.status_code == 200 and response.json()['bars'][0]['close'] == 100
        quote, = client.get(quotes).json()
        assert quote['code'] == '2330' and 'note' not in quote
        assert member.get(quotes).json() == []
        assert member.get(quotes + '?user_id=1').status_code == 404
        assert member.post('/api/v1/users/logout').status_code == 204
        assert_denied(member)
        assert member.post('/api/v1/users/login', json={'login': 'second', 'password': TEST_PASSWORD}).status_code == 200
        assert client.patch('/api/v1/members/2', json={'login_enabled': False}).status_code == 200
        assert_denied(member)
