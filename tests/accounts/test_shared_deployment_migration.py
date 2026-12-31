import os
from datetime import date
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from backend.config import get_settings
from backend.db.session import create_db_and_tables, get_engine, get_session_factory
from backend.main import create_app
from backend.services.backtests.legacy_backtest_ownership import assign_legacy_backtests
from backend.services.accounts.user_service import UserService
from tests.auth_helpers import TEST_PASSWORD
from tests.trading.test_atomic_orders import prepare_buy
from tests.backtests.test_backtest_funds import seed_legacy_backtest, run_trend_backtest
from tests.market.test_daily_data_readiness import market_clock
from tests.backtests.test_member_backtests import downgrade_backtest_ownership
from tests.market.test_quote_freshness import quote_source


@pytest.mark.parametrize('database_url', ['postgresql'], indirect=True)
def test_postgresql_restored_copy_preserves_ledger_and_quarantines_unverified_research(
    client, tmp_path, monkeypatch, market_clock, quote_source,
):
    binary_dir = os.environ.get('MME_PG_BIN')
    pg_dump = str(Path(binary_dir) / 'pg_dump.exe') if binary_dir else shutil.which('pg_dump')
    pg_restore = str(Path(binary_dir) / 'pg_restore.exe') if binary_dir else shutil.which('pg_restore')
    if not pg_dump or not pg_restore:
        pytest.skip('Set MME_PG_BIN or PATH to PostgreSQL pg_dump/pg_restore for the restore acceptance gate.')
    request = prepare_buy(client, market_clock, quote_source)
    assert client.post('/api/v1/strategies/run', json=request).json()['execution']['status'] == 'APPLIED'
    assert client.post('/api/v1/watchlist', json={'code': '2330', 'note': 'original private research'}).status_code == 201
    confirmed_id = seed_legacy_backtest()
    unknown_id = seed_legacy_backtest(owner_id=None)
    paths = ('/portfolio', '/portfolio/positions', '/portfolio/orders', '/portfolio/trades', '/watchlist')
    before = {path: client.get('/api/v1' + path).json() for path in paths}
    original_result = client.get(f'/api/v1/backtests/{confirmed_id}').json()
    source_url = make_url(get_settings().database_url)
    schema = source_url.query['options'].removeprefix('-csearch_path=')
    assert schema.startswith('mme_test_') and schema.removeprefix('mme_test_').isalnum()
    copy_name = 'mme_restore_' + uuid4().hex
    admin = create_engine(source_url.set(query={}), isolation_level='AUTOCOMMIT')
    dump_path = tmp_path / 'synthetic-workspace.dump'
    pg_env = {**os.environ, 'PGHOST': source_url.host or '127.0.0.1',
              'PGPORT': str(source_url.port or 5432), 'PGUSER': source_url.username or '',
              'PGPASSWORD': source_url.password or '', 'PGDATABASE': source_url.database or '',
              'PGOPTIONS': ''}

    def switch_database(url):
        get_engine().dispose()
        monkeypatch.setenv('MME_DATABASE_URL', url.render_as_string(hide_password=False))
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_session_factory.cache_clear()

    try:
        subprocess.run([pg_dump, '--format=custom', '--no-owner', '--no-acl',
                        f'--schema={schema}', f'--file={dump_path}'], env=pg_env, check=True, capture_output=True)
        with admin.connect() as db:
            db.exec_driver_sql(f'CREATE DATABASE "{copy_name}"')
        subprocess.run([pg_restore, '--exit-on-error', '--no-owner', '--no-acl',
                        f'--dbname={copy_name}', str(dump_path)], env=pg_env, check=True, capture_output=True)
        switch_database(source_url.set(database=copy_name))
        # Reconstruct the previously deployed single-member schema on the copy
        # only. The source continues to serve the same API-visible data.
        downgrade_backtest_ownership(get_engine())
        with get_engine().begin() as db:
            db.exec_driver_sql('ALTER TABLE users DROP COLUMN login_enabled')
            db.exec_driver_sql('ALTER TABLE users DROP COLUMN is_admin')
            for column in ('scope', 'owner_id', 'portfolio_context', 'strategy_version', 'analysis_context', 'analysis_batch_id'):
                db.exec_driver_sql(f'ALTER TABLE strategy_runs DROP COLUMN {column}')
            db.exec_driver_sql("DELETE FROM schema_revisions WHERE revision IN ('0011_member_admin_role', '0013_member_login_enabled', '0015_signal_context')")
        with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as copy:
            copy.app.dependency_overrides.update(client.app.dependency_overrides)
            assert {path: copy.get('/api/v1' + path).json() for path in paths} == before
            assert copy.get('/api/v1/backtests').json() == []
            assert copy.get('/api/v1/strategies/signals?scope=market').json() == []
            assert copy.get('/api/v1/strategies/signals?scope=personal').json() == []
            with get_session_factory()() as db:
                assign_legacy_backtests(db, login='readiness', result_ids=[confirmed_id],
                                       evidence='Confirmed against original member export on synthetic restored copy.')
                UserService(db).initialize_credentials('readiness', TEST_PASSWORD)
                db.commit()
            assert copy.post('/api/v1/users/login', json={'login': 'readiness', 'password': TEST_PASSWORD}).status_code == 200
            assert copy.get(f'/api/v1/backtests/{confirmed_id}').json() == original_result
            assert copy.get(f'/api/v1/backtests/{unknown_id}').status_code == 404
            created = copy.post('/api/v1/members', json={
                'username': 'colleague', 'email': 'colleague@example.com', 'password': TEST_PASSWORD,
            })
            assert created.status_code == 201
            member_id = created.json()['id']
            with TestClient(copy.app, headers={'X-MME-Request': '1'}) as member:
                assert member.post('/api/v1/users/login', json={'login': 'colleague', 'password': TEST_PASSWORD}).status_code == 200
                assert member.get('/api/v1/portfolio?user_id=1').status_code == 404
                assert member.get('/api/v1/watchlist').json() == []
                assert member.get(f'/api/v1/backtests/{confirmed_id}').status_code == 404
                assert member.get(f'/api/v1/backtests/{unknown_id}').status_code == 404
                research = run_trend_backtest(member, date(2025, 10, 8), date(2025, 10, 9), initial_cash=10_000)
                assert copy.get(f"/api/v1/backtests/{research['id']}").status_code == 404
                assert copy.patch(f'/api/v1/members/{member_id}', json={'login_enabled': False}).status_code == 200
                assert member.get('/api/v1/users/me').status_code == 401
                assert copy.patch(f'/api/v1/members/{member_id}', json={'login_enabled': True}).status_code == 200
                assert member.get('/api/v1/users/me').status_code == 401
                assert member.post('/api/v1/users/login', json={'login': 'colleague', 'password': TEST_PASSWORD}).status_code == 200
                assert member.get(f"/api/v1/backtests/{research['id']}").json() == research
            create_db_and_tables()
            assert {path: copy.get('/api/v1' + path).json() for path in paths} == before
            # Enable the explicit shared mode only after this restored copy has
            # passed migration, ownership and membership flows.
            monkeypatch.setenv('MME_SHARED_DEPLOYMENT', 'true')
            monkeypatch.setenv('MME_DEBUG', 'false')
            monkeypatch.setenv('MME_SESSION_COOKIE_SECURE', 'true')
            monkeypatch.setenv('MME_CORS_ORIGINS', '["https://testserver"]')
            get_settings.cache_clear()
            with TestClient(create_app(), base_url='https://testserver', headers={'X-MME-Request': '1'}) as shared:
                assert shared.get('/api/v1/users/me').status_code == 401
                assert shared.get('/api/v1/portfolio').status_code == 401
                response = shared.post('/api/v1/users/login', json={'login': 'colleague', 'password': TEST_PASSWORD})
                assert response.status_code == 200
                assert 'Secure' in response.headers['set-cookie']
                assert shared.get('/api/v1/users/me').json()['local_personal_mode'] is False
                assert shared.get('/api/v1/personal-assets').status_code == 403
                assert shared.get(f'/api/v1/backtests/{unknown_id}').status_code == 404
                assert shared.get(f"/api/v1/backtests/{research['id']}").json() == research
                assert shared.get('/api/v1/members').status_code == 403
                assert shared.get('/api/v1/portfolio?user_id=1').status_code == 404
    finally:
        switch_database(source_url)
        # Only the UUID database allocated above is eligible for teardown.
        assert copy_name.startswith('mme_restore_') and len(copy_name) == 44
        with admin.connect() as db:
            db.exec_driver_sql(f'DROP DATABASE IF EXISTS "{copy_name}"')
        admin.dispose()
    assert {path: client.get('/api/v1' + path).json() for path in paths} == before
    assert client.get(f'/api/v1/backtests/{confirmed_id}').json() == original_result
    assert len(client.get('/api/v1/members').json()) == 1
