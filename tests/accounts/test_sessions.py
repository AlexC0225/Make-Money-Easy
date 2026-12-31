from backend.core.security import hash_password
from backend.db.repositories.user_repository import UserRepository
from backend.db.session import get_session_factory
from hashlib import sha256


PASSWORD = 'a-long-private-test-password'


def seed_member():
    with get_session_factory()() as db:
        repo = UserRepository(db)
        user = repo.create_user('researcher', 'researcher@example.com', hash_password(PASSWORD))
        user.login_enabled = True
        repo.create_account(user.id, 123_456)
        db.commit()
        return user.id


def test_password_login_and_logout_revoke_access(raw_client):
    user_id = seed_member()
    login = {'login': 'researcher@example.com', 'password': 'wrong-password'}
    assert raw_client.post('/api/v1/users/login', json=login).status_code == 401
    assert raw_client.get('/api/v1/portfolio', params={'user_id': user_id}).status_code == 401

    login['password'] = PASSWORD
    response = raw_client.post('/api/v1/users/login', json=login)
    assert response.status_code == 200
    assert response.json()['active_user_id'] == user_id
    cookie = response.headers['set-cookie']
    assert 'HttpOnly' in cookie and 'SameSite=strict' in cookie
    token = raw_client.cookies.get('mme_session')
    assert raw_client.get('/api/v1/portfolio', params={'user_id': user_id}).json()['available_cash'] == 123_456
    assert raw_client.post('/api/v1/users/logout').status_code == 204
    raw_client.cookies.set('mme_session', token)
    assert raw_client.get('/api/v1/portfolio', params={'user_id': user_id}).status_code == 401


def test_operator_initializes_legacy_credentials_and_reset_revokes_sessions(raw_client):
    legacy_password = 'passwordless::owner::owner@example.com'
    with get_session_factory()() as db:
        repo = UserRepository(db)
        user = repo.create_user('owner', 'owner@example.com', sha256(legacy_password.encode()).hexdigest())
        user_id = user.id
        repo.create_account(user_id, 654_321)
        db.commit()
    assert raw_client.post('/api/v1/users/login', json={'login': 'owner', 'password': legacy_password}).status_code == 401
    from backend.services.accounts.user_service import UserService
    with get_session_factory()() as db:
        UserService(db).initialize_credentials('owner', PASSWORD)
        db.commit()
    assert raw_client.post('/api/v1/users/login', json={'login': 'owner', 'password': PASSWORD}).status_code == 200
    assert raw_client.get('/api/v1/portfolio', params={'user_id': user_id}).json()['available_cash'] == 654_321
    with get_session_factory()() as db:
        UserService(db).initialize_credentials('owner', PASSWORD + '-reset')
        db.commit()
    assert raw_client.get('/api/v1/users/me').status_code == 401
    assert raw_client.post('/api/v1/users/login', json={'login': 'owner', 'password': PASSWORD}).status_code == 401
    assert raw_client.post('/api/v1/users/login', json={'login': 'owner', 'password': PASSWORD + '-reset'}).status_code == 200
    assert raw_client.get('/api/v1/portfolio', params={'user_id': user_id}).json()['available_cash'] == 654_321


def test_market_sync_requires_explicit_admin_role(raw_client):
    seed_member()
    assert raw_client.post('/api/v1/users/login', json={'login': 'researcher', 'password': PASSWORD}).status_code == 200
    assert raw_client.get('/api/v1/jobs/sync/progress/not-a-run').status_code == 403
    assert raw_client.post('/api/v1/stocks/2330/sync').status_code == 403


def test_cookie_mutations_reject_requests_without_csrf_header_or_with_foreign_origin(raw_client):
    seed_member()
    raw_client.headers['X-MME-Request'] = '1'
    credentials = {'login': 'researcher', 'password': PASSWORD}
    assert raw_client.post('/api/v1/users/login', json=credentials).status_code == 200
    raw_client.headers.pop('X-MME-Request')
    assert raw_client.post('/api/v1/users/logout').status_code == 403
    assert raw_client.get('/api/v1/users/me').status_code == 200
    raw_client.headers['X-MME-Request'] = '1'
    assert raw_client.post('/api/v1/users/logout', headers={'Origin': 'https://attacker.example'}).status_code == 403
    assert raw_client.post('/api/v1/users/logout').status_code == 204


def test_anonymous_and_expired_sessions_cannot_use_identity_shortcuts(raw_client, monkeypatch):
    from datetime import timedelta
    from backend.services.accounts import auth_service
    user_id = seed_member()
    for path in ('/users/singleton', f'/users/{user_id}', '/strategies/catalog', '/backtests', '/market/overview'):
        assert raw_client.get(f'/api/v1{path}').status_code == 401
    assert raw_client.post('/api/v1/users', json={'username': 'guest', 'email': 'guest@example.com'}).status_code in (404, 405)
    assert raw_client.post('/api/v1/users/login', json={'login': 'researcher'}).status_code == 422
    assert raw_client.post('/api/v1/portfolio/bootstrap', json={'user_id': user_id}).status_code == 401
    credentials = {'login': 'researcher', 'password': PASSWORD}
    assert raw_client.post('/api/v1/users/login', json=credentials).status_code == 200
    now = auth_service.auth_now()
    monkeypatch.setattr(auth_service, 'auth_now', lambda: now + timedelta(hours=9))
    assert raw_client.get('/api/v1/users/me').status_code == 401
    assert raw_client.get('/api/v1/portfolio', params={'user_id': user_id}).status_code == 401


def test_private_responses_and_session_cookie_have_safe_transport_defaults(client, monkeypatch):
    from backend.config import get_settings
    response = client.get('/api/v1/users/me')
    assert response.headers.get('cache-control') == 'no-store'
    assert client.get('/api/v1/portfolio?user_id=1').headers.get('cache-control') == 'no-store'
    monkeypatch.setattr(get_settings(), 'session_cookie_secure', True)
    response = client.post('/api/v1/users/login', json={'login': 'researcher', 'password': PASSWORD})
    assert response.status_code == 200
    assert 'Secure' in response.headers['set-cookie']


def test_secure_password_session_logout_and_expiry(raw_client, monkeypatch):
    from datetime import timedelta
    from fastapi.testclient import TestClient
    from backend.config import get_settings
    from backend.services.accounts import auth_service

    seed_member()
    monkeypatch.setattr(get_settings(), 'session_cookie_secure', True)
    monkeypatch.setattr(get_settings(), 'session_max_age_seconds', 28_800)
    login = {'login': 'researcher', 'password': PASSWORD}
    with TestClient(raw_client.app, base_url='https://testserver', headers={'X-MME-Request': '1'}) as browser:
        response = browser.post('/api/v1/users/login', json=login)
        assert response.status_code == 200
        flags = response.headers['set-cookie'].lower().split('; ')[1:]
        assert {'httponly', 'secure', 'samesite=strict', 'max-age=28800'} <= set(flags)
        portfolio = browser.get('/api/v1/portfolio')
        assert portfolio.status_code == 200 and portfolio.headers['cache-control'] == 'no-store'
        assert browser.post('/api/v1/users/logout').status_code == 204
        assert browser.get('/api/v1/users/me').status_code == 401
        assert browser.post('/api/v1/users/login', json=login).status_code == 200
        now = auth_service.auth_now()
        monkeypatch.setattr(auth_service, 'auth_now', lambda: now + timedelta(hours=9))
        assert browser.get('/api/v1/users/me').status_code == 401


def test_repeated_bad_passwords_are_limited_until_cooldown(raw_client, monkeypatch):
    from datetime import timedelta
    from backend.services.accounts import auth_service
    seed_member()
    now = auth_service.auth_now()
    monkeypatch.setattr(auth_service, 'auth_now', lambda: now)
    for _ in range(5):
        assert raw_client.post('/api/v1/users/login', json={'login': 'researcher', 'password': 'wrong'}).status_code == 401
    credentials = {'login': 'researcher@example.com', 'password': PASSWORD}
    assert raw_client.post('/api/v1/users/login', json=credentials).status_code == 429
    monkeypatch.setattr(auth_service, 'auth_now', lambda: now + timedelta(minutes=16))
    assert raw_client.post('/api/v1/users/login', json=credentials).status_code == 200
