import sqlite3

from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.db.session import create_db_and_tables, get_engine, get_session_factory
from backend.main import create_app
from backend.services.accounts.user_service import UserService
from tests.auth_helpers import TEST_PASSWORD
from tests.trading.test_atomic_orders import prepare_buy
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source


def test_copied_legacy_workspace_preserves_ledger_and_ownership_after_credential_initialization(
    client, market_clock, quote_source, tmp_path, monkeypatch,
):
    request = prepare_buy(client, market_clock, quote_source)
    user_id = request['user_id']
    assert client.post('/api/v1/strategies/run', json=request).json()['execution']['status'] == 'APPLIED'
    assert client.post('/api/v1/watchlist', json={'user_id': user_id, 'code': '2330'}).status_code == 201
    paths = [f'/api/v1/users/{user_id}', f'/api/v1/portfolio?user_id={user_id}',
             f'/api/v1/portfolio/positions?user_id={user_id}', f'/api/v1/portfolio/orders?user_id={user_id}',
             f'/api/v1/portfolio/trades?user_id={user_id}', f'/api/v1/watchlist?user_id={user_id}',
             f'/api/v1/strategies/automation/{user_id}']
    before = {path: client.get(path).json() for path in paths}
    source_url = get_settings().database_url
    copy_path = tmp_path / 'legacy-copy.db'
    with sqlite3.connect(get_engine().url.database) as source, sqlite3.connect(copy_path) as copy:
        source.backup(copy)
        copy.execute('DROP TABLE auth_sessions')
        for column in ('is_admin', 'failed_login_count', 'login_locked_until', 'login_enabled'):
            copy.execute(f'ALTER TABLE users DROP COLUMN {column}')
        copy.execute("UPDATE users SET hashed_password='legacy-sha256-placeholder'")
        copy.execute("DELETE FROM schema_revisions WHERE revision IN ('0010_verified_sessions', '0011_member_admin_role', '0012_login_throttle', '0013_member_login_enabled')")
        copy.commit()

    def switch_database(url):
        get_engine().dispose()
        monkeypatch.setenv('MME_DATABASE_URL', url)
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_session_factory.cache_clear()

    switch_database(f'sqlite:///{copy_path.as_posix()}')
    try:
        with TestClient(create_app(), headers={'X-MME-Request': '1'}) as upgraded:
            assert upgraded.get('/api/v1/users/me').status_code == 401
            login = before[paths[0]]['email']
            with get_session_factory()() as db:
                UserService(db).initialize_credentials(login, TEST_PASSWORD)
                db.commit()
            assert upgraded.post('/api/v1/users/login', json={'login': login, 'password': TEST_PASSWORD}).status_code == 200
            assert {path: upgraded.get(path).json() for path in paths} == before
            create_db_and_tables()
            assert {path: upgraded.get(path).json() for path in paths} == before
    finally:
        switch_database(source_url)
    assert {path: client.get(path).json() for path in paths} == before
