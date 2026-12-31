"""Personal access must depend on each request's transport, never on a copied cookie."""
from contextlib import contextmanager
from datetime import timedelta

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.config import Settings, get_settings
from backend.db.models.auth import AuthSession
from backend.db.models.user import User
from backend.db.session import create_db_and_tables, get_engine, get_session_factory
from backend.main import create_app
from backend.schemas.user import MemberCreate, UserCreate
from backend.services.accounts.auth_service import auth_now
from backend.services.accounts.user_service import UserService
from tests.auth_helpers import TEST_PASSWORD


ME = '/api/v1/users/me'
LOCAL_ORIGIN = 'http://127.0.0.1:5173'


@pytest.fixture
def workspace(database_url, monkeypatch):
    monkeypatch.setenv('MME_DATABASE_URL', database_url)
    monkeypatch.setenv('MME_SCHEDULER_ENABLED', 'false')
    monkeypatch.setenv('MME_BACKTEST_WORKER_ENABLED', 'false')
    monkeypatch.setenv('MME_SHARED_DEPLOYMENT', 'false')
    monkeypatch.setenv('MME_LOCAL_PERSONAL_MODE', 'true')
    monkeypatch.setenv('MME_SESSION_COOKIE_SECURE', 'false')
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()
    monkeypatch.setattr(get_settings(), 'local_proxy_key_file', None)
    create_db_and_tables()
    try:
        yield
    finally:
        get_engine().dispose()
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_session_factory.cache_clear()


@contextmanager
def connect(peer='127.0.0.1', origin=LOCAL_ORIGIN):
    app = create_app()
    with TestClient(app, base_url=origin, client=(peer, 50000), headers={'X-MME-Request': '1'}) as client:
        yield client


def seed_owner():
    with get_session_factory()() as db:
        owner = UserService(db).create_user(UserCreate(
            username='owner', email='owner@example.com', initial_cash=143_271), TEST_PASSWORD)
        db.commit()
        return owner.id, owner.hashed_password


def test_default_local_mode_bootstraps_once_without_issuing_a_session(workspace, monkeypatch):
    monkeypatch.delenv('MME_LOCAL_PERSONAL_MODE')
    assert Settings(_env_file=None).local_personal_mode is True
    with connect() as client:
        response = client.get(ME)
        assert response.status_code == 200
        body = response.json()
        assert body['local_personal_mode'] is True
        assert body['user']['is_admin'] is True
        assert 'set-cookie' not in response.headers and response.headers['cache-control'] == 'no-store'
        assert client.get('/api/v1/portfolio').json()['available_cash'] == 1_000_000
        assert client.get('/api/v1/portfolio?user_id=200').status_code == 404
        assert client.get('/api/v1/jobs/sync/progress').status_code == 200
        assert client.get('/api/v1/members').status_code == 403
        assert client.post('/api/v1/members', json={
            'username': 'another', 'email': 'another@example.com', 'password': TEST_PASSWORD,
        }).status_code == 403
    with connect('::1', 'http://localhost:5173') as restarted:
        assert restarted.get(ME).json() == body
        assert restarted.get(ME, headers={'Host': '[::1]:5173'}).json() == body
    with get_session_factory()() as db:
        owner = db.scalars(select(User)).one()
        assert owner.id == body['active_user_id'] and owner.hashed_password.startswith('scrypt_v1$')
        assert db.scalar(select(AuthSession)) is None


def test_local_proxy_restarts_keep_one_owner_and_no_browser_session(workspace, tmp_path, monkeypatch):
    key = tmp_path / 'local-proxy.key'
    monkeypatch.setattr(get_settings(), 'local_proxy_key_file', key)
    identities = []
    for _ in range(2):
        with connect('172.23.0.7') as client:
            client.headers['X-MME-Local-Proxy'] = key.read_text(encoding='ascii').strip()
            response = client.get(ME)
            assert response.status_code == 200
            body = response.json()
            assert body['local_personal_mode'] is True
            assert body['user']['username'] == 'local' and body['user']['is_admin'] is True
            assert 'set-cookie' not in response.headers
            assert client.get('/api/v1/portfolio').json()['available_cash'] == 1_000_000
            assert client.get('/api/v1/members').status_code == 403
            identities.append(body['active_user_id'])
    with get_session_factory()() as db:
        assert identities == [db.scalars(select(User)).one().id] * 2
        assert db.scalar(select(AuthSession)) is None


def test_local_session_rechecks_origin_peer_and_forwarding_on_every_request(workspace):
    with connect() as client:
        assert client.get(ME, headers={'Origin': LOCAL_ORIGIN, 'Sec-Fetch-Site': 'same-origin'}).status_code == 200
        for headers in (
            {'Origin': 'https://other.example.com'}, {'Origin': 'http://127.0.0.1:5555'},
            {'Host': 'attacker.example'}, {'Host': 'localhost.evil.example'},
            {'X-Forwarded-For': '127.0.0.1'}, {'Forwarded': 'for=127.0.0.1'},
            {'X-Real-IP': '127.0.0.1'}, {'Sec-Fetch-Site': 'cross-site'}, {'X-MME-Request': ''},
        ):
            assert client.get(ME, headers=headers).status_code == 401
            assert client.get('/api/v1/portfolio', headers=headers).status_code == 401
        client.headers.pop('X-MME-Request')
        assert client.get(ME).status_code == 401
        assert client.post('/api/v1/portfolio/bootstrap', json={}).status_code == 403
    with connect('192.0.2.40') as remote:
        assert remote.get(ME).status_code == 401
        assert remote.get('/api/v1/portfolio', headers={'X-Forwarded-For': '127.0.0.1'}).status_code == 401


def test_existing_owner_preserves_credentials_ledger_and_login_flow(workspace, monkeypatch):
    owner_id, password = seed_owner()
    with connect() as client:
        response = client.get(ME).json()
        assert response['local_personal_mode'] is True and response['active_user_id'] == owner_id
        assert client.get('/api/v1/portfolio').json()['available_cash'] == 143_271
        monkeypatch.setattr(get_settings(), 'local_personal_mode', False)
        assert client.get(ME).status_code == 401
        login = client.post('/api/v1/users/login', json={'login': 'owner', 'password': TEST_PASSWORD})
        assert login.status_code == 200
        assert client.get(ME).json()['local_personal_mode'] is False
        assert client.get('/api/v1/members').status_code == 200
    with get_session_factory()() as db:
        assert db.get(User, owner_id).hashed_password == password


@pytest.mark.parametrize('condition', ['second-disabled', 'disabled', 'locked', 'non-admin'])
def test_personal_mode_never_selects_a_member_or_reactivates_an_account(workspace, condition):
    def accounts(db):
        return [(user.id, user.is_admin, user.login_enabled, user.account.available_cash)
                for user in db.scalars(select(User).order_by(User.id))]

    owner_id, password = seed_owner()
    with get_session_factory()() as db:
        if condition == 'second-disabled':
            other = UserService(db).create_member(MemberCreate(
                username='other', email='other@example.com', password=TEST_PASSWORD))
            other.login_enabled = False
        else:
            owner = db.get(User, owner_id)
            if condition == 'disabled':
                owner.login_enabled = False
            elif condition == 'locked':
                owner.login_locked_until = auth_now() + timedelta(minutes=10)
            else:
                owner.is_admin = False
        db.commit()
        before = accounts(db)
    with connect() as client:
        assert client.get(ME).status_code == 401
        assert client.get('/api/v1/portfolio').status_code == 401
        with get_session_factory()() as db:
            assert accounts(db) == before
        if condition == 'second-disabled':
            assert client.post('/api/v1/users/login', json={'login': 'owner', 'password': TEST_PASSWORD}).status_code == 200
            assert client.get(ME).json()['local_personal_mode'] is False
    with get_session_factory()() as db:
        assert db.get(User, owner_id).hashed_password == password


def test_proxy_key_is_server_only_and_cannot_enable_personal_access_in_shared_mode(workspace, tmp_path, monkeypatch):
    from backend.api.deps import require_local_personal
    path = tmp_path / 'local-proxy.key'
    monkeypatch.setattr(get_settings(), 'local_proxy_key_file', path)
    with connect('172.23.0.7') as client:
        @client.app.get('/private')
        def private(owner=Depends(require_local_personal)):
            return owner.id

        assert client.get(ME).status_code == 401
        assert client.get(ME, headers={'X-MME-Local-Proxy': 'wrong'}).status_code == 401
        key = path.read_text(encoding='ascii').strip()
        assert len(key) >= 40
        client.headers['X-MME-Local-Proxy'] = key
        response = client.get(ME)
        assert response.status_code == 200 and key not in response.text
        assert client.get('/private').json() == response.json()['active_user_id']
        assert client.get('/private', headers={'Origin': 'https://remote.example'}).status_code == 401
        monkeypatch.setattr(get_settings(), 'shared_deployment', True)
        assert client.get(ME).status_code == 401
        assert client.get('/private').status_code == 401


def test_valid_password_session_cannot_access_private_data_remotely(workspace):
    from backend.api.deps import require_local_personal
    seed_owner()
    with connect('192.0.2.40') as client:
        @client.app.get('/private')
        def private(owner=Depends(require_local_personal)):
            return owner.id
        assert client.post('/api/v1/users/login', json={'login': 'owner', 'password': TEST_PASSWORD}).status_code == 200
        assert client.get(ME).json()['local_personal_mode'] is False
        assert client.get('/private').status_code == 403
