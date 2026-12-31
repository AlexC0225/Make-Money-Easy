from sqlalchemy import update
import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import run_trend_backtest, seed_trend_entry_history


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_saved_experiment_retains_actual_market_content_and_original_conditions(client):
    start, end = seed_trend_entry_history()
    original = run_trend_backtest(client, start, end, initial_cash=100_142)
    experiment = original['experiment']
    assert original['version_status'] == 'recorded'
    assert original['source_result_id'] is None
    assert experiment['request']['initial_cash'] == 100_142
    assert experiment['request']['codes'] == ['2330']
    assert experiment['strategy']['version'] == '1'
    assert experiment['strategy']['parameters']['minimum_required_history'] == 200
    assert experiment['execution_policy']['fee_rate'] == 0.001425
    snapshot_path = f"/api/v1/backtests/{original['id']}/snapshot"
    response = client.get(snapshot_path)
    assert response.status_code == 200
    snapshot = response.json()
    bars = snapshot['market']['2330']['prices']
    assert len(bars) == 201
    assert bars[-1]['trade_date'] == '2025-10-09'
    assert bars[-1]['open_price'] == 100
    assert bars[-1]['volume'] == 2_000_000
    assert snapshot['market']['2330']['stock']['name'] == 'Stock 2330'
    assert snapshot['market']['2330']['adjustment'] == 'unknown'
    assert snapshot['data_version'] == original['data_version']
    # Simulate a later provider correction and stock rename; saved research is
    # observed only through its public API, never from model internals.
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date == end).values(open_price=200))
        db.execute(update(Stock).where(Stock.code == '2330').values(name='Renamed stock'))
        db.commit()
    assert client.get(f"/api/v1/backtests/{original['id']}").json() == original
    assert client.get(snapshot_path).json() == snapshot


def test_rerun_uses_retained_prices_and_costs_and_creates_a_linked_result(client, monkeypatch):
    from sqlalchemy import delete
    from backend.config import get_settings

    start, end = seed_trend_entry_history()
    original = run_trend_backtest(client, start, end, initial_cash=100_142)
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice))
        db.execute(update(Stock).where(Stock.code == '2330').values(name='Renamed stock'))
        db.commit()
    monkeypatch.setattr(get_settings(), 'default_fee_rate', 0.1)
    monkeypatch.setattr(get_settings(), 'default_tax_rate', 0.2)
    monkeypatch.setattr(get_settings(), 'default_lot_size', 2000)
    response = client.post(f"/api/v1/backtests/{original['id']}/rerun")
    assert response.status_code == 201, response.text
    replay = response.json()
    assert replay['id'] != original['id']
    assert replay['source_result_id'] == original['id']
    assert replay['result'] == original['result']
    assert replay['experiment'] == original['experiment']
    assert replay['stock_name'] == 'Stock 2330'
    assert replay['result']['final_equity'] == 100_000
    assert client.get(f"/api/v1/backtests/{original['id']}").json() == original
    assert client.get(f"/api/v1/backtests/{replay['id']}/snapshot").json() == client.get(f"/api/v1/backtests/{original['id']}/snapshot").json()


@pytest.mark.parametrize('missing', [
    'strategy', 'engine', 'market_content', 'request', 'start_indices', 'lot_size_setting', 'mismatched_rule',
    'legacy_session_policy', 'damaged_sessions',
])
def test_rerun_refuses_unavailable_versions_or_incomplete_saved_prices(client, missing):
    from copy import deepcopy
    from backend.db.models.strategy import BacktestResult

    start, end = seed_trend_entry_history()
    original = run_trend_backtest(client, start, end, initial_cash=100_142)
    # Restore an experiment from a retired application version or a damaged
    # backup. This is fixture preparation, not a replacement strategy/engine.
    with get_session_factory()() as db:
        row = db.get(BacktestResult, original['id'])
        snapshot = deepcopy(row.experiment_json)
        if missing == 'market_content':
            snapshot['market']['2330']['prices'].pop()
        elif missing == 'legacy_session_policy':
            snapshot['schema_version'] = 1
            del snapshot['sessions']
        elif missing == 'damaged_sessions':
            snapshot['sessions'].pop()
        elif missing == 'request':
            del snapshot['request']['initial_cash']
        elif missing == 'mismatched_rule':
            snapshot['request']['strategy_name'] = 'donchian_20_10'
        elif missing == 'start_indices':
            del snapshot['start_indices']['2330']
        elif missing == 'lot_size_setting':
            del snapshot['settings']['default_lot_size']
        else:
            snapshot[missing]['version'] = 'retired'
        row.experiment_json = snapshot
        db.commit()
    response = client.post(f"/api/v1/backtests/{original['id']}/rerun")
    assert response.status_code == 409
    assert len(client.get('/api/v1/backtests').json()) == 1
    saved = client.get(f"/api/v1/backtests/{original['id']}").json()
    assert saved['rerun_available'] is False
    assert saved['rerun_unavailable_reason']
    assert saved['result'] == original['result']


def test_pagination_snapshot_and_rerun_never_cross_member_ownership(client):
    from tests.portfolio.test_member_portfolio import second_member

    start, end = seed_trend_entry_history()
    first = run_trend_backtest(client, start, end, initial_cash=100_142)
    middle = run_trend_backtest(client, start, end, initial_cash=10_000)
    latest = run_trend_backtest(client, start, end, initial_cash=20_000)
    with second_member(client)[0] as member:
        other = run_trend_backtest(member, start, end, initial_cash=777_000)
        assert [row['id'] for row in client.get('/api/v1/backtests?limit=2').json()] == [latest['id'], middle['id']]
        older = client.get(f"/api/v1/backtests?limit=2&before_id={middle['id']}")
        assert [row['id'] for row in older.json()] == [first['id']]
        assert member.get(f"/api/v1/backtests?before_id={middle['id']}").json() == []
        for actor, foreign in ((client, other), (member, first)):
            assert actor.get(f"/api/v1/backtests/{foreign['id']}/snapshot").status_code == 404
            assert actor.post(f"/api/v1/backtests/{foreign['id']}/rerun").status_code == 404
        assert len(client.get('/api/v1/backtests').json()) == 3
        assert len(member.get('/api/v1/backtests').json()) == 1
    assert client.get('/api/v1/backtests?limit=-1').status_code == 422
    assert client.get('/api/v1/backtests?limit=10000').status_code == 422


@pytest.mark.parametrize('strategy', ['sma200_trend', 'donchian_20_10', 'momentum_12_1'])
def test_each_available_strategy_can_reproduce_a_retained_portfolio(client, strategy):
    from sqlalchemy import delete
    from tests.backtests.test_backtest_execution_policy import run_policy_backtest

    start, end = seed_trend_entry_history(('2330', '2317'), closes=[80] * 230 + [90] * 22 + [100, 100])
    original = run_policy_backtest(client, start, end, codes='2330,2317', portfolio=True, strategy=strategy)
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice))
        db.commit()
    response = client.post(f"/api/v1/backtests/{original['id']}/rerun")
    assert response.status_code == 201, response.text
    replay = response.json()
    assert replay['result'] == original['result']
    assert replay['portfolio_codes'] == ['2330', '2317']
    assert replay['source_result_id'] == original['id']
    assert replay['result']['trades'], 'Every strategy must reproduce actual fills.'


def test_experiment_migration_preserves_legacy_results_without_inventing_inputs(client):
    from backend.db.session import get_engine, create_db_and_tables
    from tests.backtests.test_backtest_funds import seed_legacy_backtest

    seed_trend_entry_history()
    result_id = seed_legacy_backtest()
    original = client.get(f'/api/v1/backtests/{result_id}').json()
    with get_engine().begin() as db:
        if db.dialect.name == 'sqlite':
            from sqlalchemy import Column, ForeignKeyConstraint, MetaData, Table, select
            metadata = MetaData()
            current = Table('backtest_results', metadata, autoload_with=db)
            legacy = Table('backtest_results_legacy', metadata, *[
                Column(column.name, column.type, primary_key=column.primary_key, nullable=column.nullable,
                       server_default=column.server_default)
                for column in current.columns if column.name not in ('source_result_id', 'experiment_json')
            ], ForeignKeyConstraint(['stock_id'], ['stocks.id']), ForeignKeyConstraint(['owner_id'], ['users.id']))
            legacy.create(db)
            names = list(legacy.columns.keys())
            db.execute(legacy.insert().from_select(names, select(*[current.c[name] for name in names])))
            current.drop(db)
            db.exec_driver_sql('ALTER TABLE backtest_results_legacy RENAME TO backtest_results')
            db.exec_driver_sql('CREATE INDEX ix_backtest_results_owner_id ON backtest_results(owner_id)')
        else:
            db.exec_driver_sql('ALTER TABLE backtest_results DROP COLUMN source_result_id')
            db.exec_driver_sql('ALTER TABLE backtest_results DROP COLUMN experiment_json')
        db.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0016_backtest_experiments'")
    for _ in range(2):
        create_db_and_tables()
        saved = client.get(f'/api/v1/backtests/{result_id}').json()
        assert saved == original
        assert saved['experiment'] is None
        assert saved['rerun_available'] is False
        assert client.get(f'/api/v1/backtests/{result_id}/snapshot').status_code == 404
        assert client.post(f'/api/v1/backtests/{result_id}/rerun').status_code == 409
        assert len(client.get('/api/v1/backtests').json()) == 1
