import sqlite3

from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.db.session import create_db_and_tables, get_engine, get_session_factory
from backend.main import create_app
from backend.services.backtests.legacy_backtest_ownership import assign_legacy_backtests
from tests.backtests.test_backtest_funds import seed_legacy_backtest, seed_trend_entry_history
from tests.backtests.test_member_backtests import downgrade_backtest_ownership


def test_copied_legacy_results_keep_values_and_only_verified_owner_can_read(client, tmp_path, monkeypatch):
    seed_trend_entry_history()
    result_id = seed_legacy_backtest()
    before = client.get(f'/api/v1/backtests/{result_id}').json()
    source_url = get_settings().database_url
    copy_path = tmp_path / 'backtest-legacy-copy.db'
    with sqlite3.connect(get_engine().url.database) as source, sqlite3.connect(copy_path) as copy:
        source.backup(copy)

    def switch_database(url):
        get_engine().dispose()
        monkeypatch.setenv('MME_DATABASE_URL', url)
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_session_factory.cache_clear()

    switch_database(f'sqlite:///{copy_path.as_posix()}')
    try:
        downgrade_backtest_ownership(get_engine())
        with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
            assert upgraded.get('/api/v1/backtests').json() == []
            assert upgraded.get(f'/api/v1/backtests/{result_id}').status_code == 404
            with get_session_factory()() as db:
                assign_legacy_backtests(db, login='researcher', result_ids=[result_id], evidence='Matched original member export on the copied workspace.')
                db.commit()
            assert upgraded.get(f'/api/v1/backtests/{result_id}').json() == before
            create_db_and_tables()
            assert upgraded.get(f'/api/v1/backtests/{result_id}').json() == before
    finally:
        switch_database(source_url)
    assert client.get(f'/api/v1/backtests/{result_id}').json() == before
