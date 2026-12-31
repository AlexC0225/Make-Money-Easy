from fastapi.testclient import TestClient
import pytest

from tests.auth_helpers import TEST_PASSWORD
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_admin_creates_a_fixed_member_without_receiving_their_private_account(client):
    before = client.get('/api/v1/portfolio').json()
    response = client.post('/api/v1/members', json={
        'username': 'colleague', 'email': 'colleague@example.com', 'password': TEST_PASSWORD,
    })
    assert response.status_code == 201
    member = response.json()
    assert set(member) == {'id', 'username', 'email', 'is_admin', 'login_enabled', 'created_at'}
    assert member['is_admin'] is False
    assert member['login_enabled'] is True
    assert client.get('/api/v1/members').json()[-1] == member
    assert client.get(f"/api/v1/users/{member['id']}").status_code == 404
    assert client.get('/api/v1/portfolio').json() == before
    with TestClient(client.app, headers={'X-MME-Request': '1'}) as colleague:
        login = colleague.post('/api/v1/users/login', json={
            'login': 'colleague@example.com', 'password': TEST_PASSWORD,
        })
        assert login.status_code == 200
        assert login.json()['active_user_id'] == member['id']
        assert colleague.get('/api/v1/portfolio').json()['available_cash'] == 1_000_000
        assert colleague.get('/api/v1/members').status_code == 403
        assert colleague.post('/api/v1/members', json={
            'username': 'outsider', 'email': 'outsider@example.com', 'password': TEST_PASSWORD,
        }).status_code == 403
        assert colleague.get('/api/v1/portfolio?user_id=1').status_code == 404
    assert client.post('/api/v1/users', json={
        'username': 'outsider', 'email': 'outsider@example.com', 'password': TEST_PASSWORD,
    }).status_code in (404, 405)


def test_disabled_member_loses_every_session_and_reenable_requires_a_new_login(client):
    member_id = client.post('/api/v1/members', json={
        'username': 'colleague', 'email': 'colleague@example.com', 'password': TEST_PASSWORD,
    }).json()['id']
    with TestClient(client.app, headers={'X-MME-Request': '1'}) as colleague:
        credentials = {'login': 'colleague', 'password': TEST_PASSWORD}
        assert colleague.post('/api/v1/users/login', json=credentials).status_code == 200
        old_cookie = colleague.cookies.get('mme_session')
        portfolio = colleague.get('/api/v1/portfolio').json()
        assert colleague.patch(f'/api/v1/members/{member_id}', json={'login_enabled': False}).status_code == 403
        response = client.patch(f'/api/v1/members/{member_id}', json={'login_enabled': False})
        assert response.status_code == 200
        assert response.json()['login_enabled'] is False
        assert colleague.get('/api/v1/users/me').status_code == 401
        assert colleague.get('/api/v1/portfolio').status_code == 401
        assert colleague.post('/api/v1/users/login', json=credentials).status_code == 401
        assert client.patch(f'/api/v1/members/{member_id}', json={'login_enabled': True}).status_code == 200
        assert colleague.get('/api/v1/portfolio').status_code == 401
        assert colleague.post('/api/v1/users/login', json=credentials).status_code == 200
        assert colleague.cookies.get('mme_session') != old_cookie
        assert colleague.get('/api/v1/portfolio').json() == portfolio
    assert client.patch('/api/v1/members/1', json={'login_enabled': False}).status_code == 409
    assert client.get('/api/v1/users/me').status_code == 200


def test_member_creation_and_profile_edits_cannot_make_login_identities_ambiguous(client):
    from backend.api.deps import get_twstock_client
    from tests.market.test_stocks import FakeTwStockClient

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    payload = {'username': 'colleague', 'email': 'colleague@example.com', 'password': TEST_PASSWORD}
    assert client.post('/api/v1/members', json=payload).status_code == 201
    for collision in (
        {'username': 'researcher'}, {'email': 'researcher@example.com'},
        {'username': 'researcher@example.com'},
    ):
        assert client.post('/api/v1/members', json={**payload, 'username': 'third',
            'email': 'third@example.com', **collision}).status_code == 409
    with TestClient(client.app, headers={'X-MME-Request': '1'}) as colleague:
        assert colleague.post('/api/v1/users/login', json={
            'login': 'colleague', 'password': TEST_PASSWORD,
        }).status_code == 200
        before = colleague.get('/api/v1/portfolio').json()
        response = colleague.post('/api/v1/portfolio/bootstrap', json={
            'username': 'researcher@example.com', 'email': 'colleague@example.com',
            'initial_cash': 123_000, 'available_cash': 123_000, 'positions': [],
        })
        assert response.status_code == 400
        assert colleague.get('/api/v1/portfolio').json() == before
        assert colleague.get('/api/v1/users/me').json()['user']['username'] == 'colleague'
    assert len(client.get('/api/v1/members').json()) == 2


def test_disabling_member_pauses_their_plan_without_erasing_configuration_or_ledger(client, market_clock, quote_source):
    from backend.jobs.run_automation import run_daily_workspace_automation_job
    from tests.trading.test_atomic_orders import prepare_buy
    from tests.portfolio.test_member_portfolio import second_member

    prepare_buy(client, market_clock, quote_source)
    with second_member(client)[0] as colleague, TestClient(client.app, headers={'X-MME-Request': '1'}) as other:
        assert other.post('/api/v1/users/login', json={'login': 'second', 'password': TEST_PASSWORD}).status_code == 200
        assert colleague.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
        config = colleague.get('/api/v1/strategies/automation/2').json()
        assert config['enabled'] is True
        before = colleague.get('/api/v1/portfolio').json()
        assert other.get('/api/v1/portfolio').json() == before
        assert client.patch('/api/v1/members/2', json={'login_enabled': False}).status_code == 200
        for session in (colleague, other):
            assert session.get('/api/v1/portfolio').status_code == 401
        run_daily_workspace_automation_job()
        assert client.patch('/api/v1/members/2', json={'login_enabled': True}).status_code == 200
        for session in (colleague, other):
            assert session.get('/api/v1/portfolio').status_code == 401
        assert colleague.post('/api/v1/users/login', json={'login': 'second', 'password': TEST_PASSWORD}).status_code == 200
        assert colleague.get('/api/v1/portfolio').json() == before
        assert colleague.get('/api/v1/portfolio/orders').json() == []
        paused = colleague.get('/api/v1/strategies/automation/2').json()
        assert {key: value for key, value in paused.items() if key != 'updated_at'} == {
            **{key: value for key, value in config.items() if key != 'updated_at'},
            'enabled': False, 'version': config['version'] + 1,
        }


def test_local_password_recovery_for_a_member_preserves_role_and_disabled_status(client):
    from backend.db.session import get_session_factory
    from backend.services.accounts.user_service import UserService

    client.post('/api/v1/members', json={
        'username': 'colleague', 'email': 'colleague@example.com', 'password': TEST_PASSWORD,
    })
    assert client.patch('/api/v1/members/2', json={'login_enabled': False}).status_code == 200
    # The operator's local credential command is the existing recovery entry point.
    with get_session_factory()() as db:
        UserService(db).initialize_credentials('colleague', TEST_PASSWORD + '-reset')
        db.commit()
    assert client.get('/api/v1/members').json()[1]['login_enabled'] is False
    assert client.get('/api/v1/members').json()[1]['is_admin'] is False
    assert client.patch('/api/v1/members/2', json={'login_enabled': True}).status_code == 200
    with TestClient(client.app, headers={'X-MME-Request': '1'}) as colleague:
        assert colleague.post('/api/v1/users/login', json={'login': 'colleague', 'password': TEST_PASSWORD}).status_code == 401
        assert colleague.post('/api/v1/users/login', json={'login': 'colleague', 'password': TEST_PASSWORD + '-reset'}).status_code == 200
        assert colleague.get('/api/v1/members').status_code == 403
