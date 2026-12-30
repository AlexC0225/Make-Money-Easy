import pytest

from tests.backtests.test_backtest_funds import run_trend_backtest, seed_trend_entry_history
from tests.portfolio.test_member_portfolio import second_member


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def downgrade_backtest_ownership(engine):
    """Prepare the pre-ownership schema without changing original result values."""
    with engine.begin() as db:
        if db.dialect.name == 'sqlite':
            from sqlalchemy import Column, ForeignKeyConstraint, MetaData, Table, select
            metadata = MetaData()
            old = Table('backtest_results', metadata, autoload_with=db)
            legacy = Table('backtest_results_legacy', metadata, *[
                Column(column.name, column.type, primary_key=column.primary_key, nullable=column.nullable,
                       server_default=column.server_default)
                for column in old.columns if column.name not in ('owner_id', 'ownership_evidence')
            ], ForeignKeyConstraint(['stock_id'], ['stocks.id']))
            legacy.create(db)
            names = list(legacy.columns.keys())
            db.execute(legacy.insert().from_select(names, select(*[old.c[name] for name in names])))
            old.drop(db)
            db.exec_driver_sql('ALTER TABLE backtest_results_legacy RENAME TO backtest_results')
        else:
            db.exec_driver_sql('ALTER TABLE backtest_results DROP COLUMN owner_id')
            db.exec_driver_sql('ALTER TABLE backtest_results DROP COLUMN ownership_evidence')
        db.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0014_backtest_owner'")


def test_members_only_list_and_read_their_own_backtest_results(client):
    start, end = seed_trend_entry_history()
    first = run_trend_backtest(client, start, end, initial_cash=100_142)
    with second_member(client)[0] as member:
        assert member.get('/api/v1/backtests').json() == []
        assert member.get(f"/api/v1/backtests/{first['id']}").status_code == 404
        second = run_trend_backtest(member, start, end, initial_cash=10_000)
        assert [row['id'] for row in member.get('/api/v1/backtests').json()] == [second['id']]
        assert member.get(f"/api/v1/backtests/{second['id']}").json()['result']['final_equity'] == 10_000
        assert client.get(f"/api/v1/backtests/{second['id']}").status_code == 404
        assert [row['id'] for row in client.get('/api/v1/backtests').json()] == [first['id']]
        assert client.get(f"/api/v1/backtests/{first['id']}").json()['result']['final_equity'] == 100_000


def test_legacy_results_keep_unknown_versions_and_original_values(client):
    from tests.backtests.test_backtest_funds import seed_legacy_backtest

    seed_trend_entry_history()
    result_id = seed_legacy_backtest()
    response = client.get(f'/api/v1/backtests/{result_id}')
    assert response.status_code == 200
    result = response.json()
    assert result['engine_version'] is None
    assert result['data_version'] is None
    assert result['version_status'] == 'unknown'
    assert result['result']['final_equity'] == 10_000
    assert 'execution_policy' not in result['result']


def test_migration_quarantines_unknown_owners_until_operator_confirms_provenance(client):
    from backend.db.session import create_db_and_tables, get_engine, get_session_factory
    from tests.backtests.test_backtest_funds import seed_legacy_backtest

    seed_trend_entry_history()
    confirmed = seed_legacy_backtest()
    uncertain = seed_legacy_backtest()
    original = client.get(f'/api/v1/backtests/{confirmed}').json()
    # Recreate the previous schema, which never recorded a trustworthy owner.
    downgrade_backtest_ownership(get_engine())
    create_db_and_tables()
    create_db_and_tables()
    assert client.get('/api/v1/backtests').json() == []
    assert client.get(f'/api/v1/backtests/{confirmed}').status_code == 404
    assert client.get(f'/api/v1/backtests/{uncertain}').status_code == 404

    from backend.services.backtests.legacy_backtest_ownership import assign_legacy_backtests
    with get_session_factory()() as db:
        assign_legacy_backtests(db, login='researcher', result_ids=[confirmed], evidence='Original member verified exported result identifier.')
        db.commit()
    assert client.get(f'/api/v1/backtests/{confirmed}').json() == original
    assert client.get(f'/api/v1/backtests/{uncertain}').status_code == 404
    with second_member(client)[0] as member:
        assert member.get('/api/v1/backtests').json() == []
        assert member.get(f'/api/v1/backtests/{confirmed}').status_code == 404


def test_member_cannot_create_backtests_for_another_member(client):
    start, end = seed_trend_entry_history()
    with second_member(client)[0] as member:
        for caller, claimed in ((client, 2), (member, 1)):
            response = caller.post('/api/v1/backtests/run', json={
                'user_id': claimed, 'code': '2330', 'strategy_name': 'sma200_trend',
                'start_date': start.isoformat(), 'end_date': end.isoformat(), 'initial_cash': 10_000,
            })
            assert response.status_code == 404
            assert caller.get('/api/v1/backtests').json() == []


def test_operator_recovery_cannot_reassign_results_or_partially_apply_invalid_ids(client):
    from backend.db.session import get_session_factory
    from backend.services.backtests.legacy_backtest_ownership import assign_legacy_backtests
    from tests.backtests.test_backtest_funds import seed_legacy_backtest

    seed_trend_entry_history()
    owned = seed_legacy_backtest()
    unknown = seed_legacy_backtest(owner_id=None)
    with second_member(client)[0] as member:
        for invalid_ids in ([unknown, owned], [unknown, 999999]):
            with get_session_factory()() as db:
                with pytest.raises(ValueError, match='Every result must exist'):
                    assign_legacy_backtests(db, login='second', result_ids=invalid_ids, evidence='Operator supplied invalid mapping.')
                db.commit()
            assert member.get('/api/v1/backtests').json() == []
            assert member.get(f'/api/v1/backtests/{unknown}').status_code == 404
            assert client.get(f'/api/v1/backtests/{owned}').status_code == 200


def test_operator_recovery_requires_successful_outer_commit(client):
    from backend.db.session import get_session_factory
    from backend.services.backtests.legacy_backtest_ownership import assign_legacy_backtests
    from tests.backtests.test_backtest_funds import seed_legacy_backtest

    seed_trend_entry_history()
    unknown = seed_legacy_backtest(owner_id=None)
    with get_session_factory()() as db:
        assign_legacy_backtests(db, login='researcher', result_ids=[unknown], evidence='Verified result, but operator transaction was cancelled.')
        db.rollback()
    assert client.get('/api/v1/backtests').json() == []
    assert client.get(f'/api/v1/backtests/{unknown}').status_code == 404
