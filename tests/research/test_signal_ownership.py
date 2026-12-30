from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_member_portfolio import second_member


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_market_analysis_is_shared_but_member_holding_actions_are_private(client, market_clock):
    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    request = {'code': '2330', 'strategy_name': 'connors_rsi2_long'}
    with second_member(client)[0] as member:
        assert member.post('/api/v1/portfolio/bootstrap', json={
            'username': 'second', 'email': 'second@example.com',
            'initial_cash': 777_000, 'available_cash': 687_000,
            'positions': [{'code': '2330', 'quantity': 1000, 'avg_cost': 90, 'market_price': 100}],
        }).status_code == 200
        market = client.post('/api/v1/strategies/run', json={**request, 'scope': 'market'})
        assert market.status_code == 200
        assert market.json()['signal'] == 'BUY'
        first = client.post('/api/v1/strategies/run', json={**request, 'scope': 'personal'})
        second = member.post('/api/v1/strategies/run', json={**request, 'scope': 'personal'})
        assert first.json()['signal'] == 'BUY'
        assert second.json()['signal'] == 'SELL'
        shared_path = '/api/v1/strategies/signals?scope=market&latest_only=true'
        shared = client.get(shared_path).json()
        assert [row['id'] for row in shared] == [market.json()['id']]
        assert member.get(shared_path).json() == shared
        assert shared[0]['scope'] == 'market'
        assert shared[0]['portfolio_context'] is None
        assert shared[0]['execution'] is None
        personal_path = '/api/v1/strategies/signals?scope=personal&latest_only=true'
        assert [row['id'] for row in client.get(personal_path).json()] == [first.json()['id']]
        assert [row['id'] for row in client.get(personal_path + '&user_id=2').json()] == [first.json()['id']]
        assert client.post('/api/v1/strategies/run', json={**request, 'scope': 'personal', 'user_id': 2}).status_code == 404
        own = member.get(personal_path).json()
        assert [row['id'] for row in own] == [second.json()['id']]
        assert own[0]['portfolio_context']['position']['quantity'] == 1000
        assert own[0]['portfolio_context']['position']['entry_price'] == 90


def test_latest_market_list_keeps_context_version_and_batch_boundaries(client, market_clock):
    from backend.db.models.stock import Stock
    from backend.db.models.strategy import StrategyRun
    from backend.db.session import get_session_factory

    _, end = seed_rsi_entry_history(('2330', '2317'))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as db:
        stocks = {stock.code: stock.id for stock in db.query(Stock).all()}
        for code, batch, version, context in (
            ('2330', 'old', '1', 'after_close'), ('2317', 'old', '1', 'after_close'),
            ('2330', 'latest', '1', 'after_close'), ('2317', 'other-version', 'future', 'after_close'),
            ('2317', 'other-context', '1', 'intraday'),
        ):
            db.add(StrategyRun(scope='market', strategy_name='connors_rsi2_long', stock_id=stocks[code],
                               strategy_version=version, analysis_context=context, analysis_batch_id=batch,
                               signal='BUY', signal_reason=batch, signal_time=market_clock['now']))
        db.commit()
    path = '/api/v1/strategies/signals?scope=market&latest_only=true'
    latest = client.get(path).json()
    assert [(row['stock_code'], row['signal_reason']) for row in latest] == [('2330', 'latest')]
    other_version = client.get(path + '&strategy_version=future').json()
    assert [row['signal_reason'] for row in other_version] == ['other-version']
    assert other_version[0]['actionable'] is False
    intraday = client.get(path + '&analysis_context=intraday').json()
    assert [row['signal_reason'] for row in intraday] == ['other-context']
    assert intraday[0]['actionable'] is False


def test_unknown_legacy_signal_context_is_quarantined_and_market_analysis_never_trades(client, market_clock):
    from backend.db.models.stock import Stock
    from backend.db.models.strategy import StrategyRun
    from backend.db.session import create_db_and_tables, get_session_factory

    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as db:
        stock = db.query(Stock).filter_by(code='2330').one()
        db.add(StrategyRun(stock_id=stock.id, strategy_name='connors_rsi2_long', signal='SELL',
                           signal_time=market_clock['now'], snapshot_json={'entry_price': 90, 'execution_quantity': 1000}))
        db.commit()
    create_db_and_tables()
    for scope in ('market', 'personal'):
        assert client.get(f'/api/v1/strategies/signals?scope={scope}').json() == []
    request = {'scope': 'market', 'code': '2330', 'strategy_name': 'connors_rsi2_long'}
    assert client.post('/api/v1/strategies/run', json={**request, 'execute_trade': True}).status_code == 422
    assert client.get('/api/v1/portfolio/trades').json() == []
    rebuilt = client.post('/api/v1/strategies/run', json=request)
    assert rebuilt.status_code == 200
    assert rebuilt.json()['signal'] == 'BUY'
    assert len(client.get('/api/v1/strategies/signals?scope=market').json()) == 1
    assert client.get('/api/v1/strategies/signals?scope=personal').json() == []


def test_blocked_personal_execution_keeps_the_attempt_without_publishing_market_signal(client, market_clock):
    from datetime import timedelta

    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end + timedelta(days=1), datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    response = client.post('/api/v1/strategies/run', json={
        'scope': 'personal', 'code': '2330', 'strategy_name': 'connors_rsi2_long', 'execute_trade': True,
    })
    assert response.status_code == 200
    assert response.json()['execution']['status'] == 'BLOCKED'
    saved = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true').json()
    assert saved[0]['execution']['status'] == 'BLOCKED'
    assert saved[0]['signal_reason'] == response.json()['signal_reason']
    assert client.get('/api/v1/strategies/signals?scope=market').json() == []


def test_legacy_signal_schema_upgrade_keeps_ambiguous_records_out_of_both_lists(client, market_clock):
    from sqlalchemy import Column, ForeignKeyConstraint, MetaData, Table, select
    from backend.db.session import create_db_and_tables, get_engine

    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    request = {'scope': 'market', 'code': '2330', 'strategy_name': 'connors_rsi2_long'}
    original = client.post('/api/v1/strategies/run', json=request).json()
    context_columns = ('scope', 'owner_id', 'portfolio_context', 'strategy_version', 'analysis_context', 'analysis_batch_id')
    with get_engine().begin() as db:
        if db.dialect.name == 'sqlite':
            metadata = MetaData()
            current = Table('strategy_runs', metadata, autoload_with=db)
            legacy = Table('strategy_runs_legacy', metadata, *[
                Column(column.name, column.type, primary_key=column.primary_key, nullable=column.nullable,
                       server_default=column.server_default)
                for column in current.columns if column.name not in context_columns
            ], ForeignKeyConstraint(['stock_id'], ['stocks.id']))
            legacy.create(db)
            names = list(legacy.columns.keys())
            db.execute(legacy.insert().from_select(names, select(*[current.c[name] for name in names])))
            current.drop(db)
            db.exec_driver_sql('ALTER TABLE strategy_runs_legacy RENAME TO strategy_runs')
        else:
            for name in context_columns:
                db.exec_driver_sql(f'ALTER TABLE strategy_runs DROP COLUMN {name}')
        db.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0015_signal_context'")
    create_db_and_tables()
    create_db_and_tables()
    for scope in ('market', 'personal'):
        assert client.get(f'/api/v1/strategies/signals?scope={scope}').json() == []
    recalculated = client.post('/api/v1/strategies/run', json=request)
    assert recalculated.status_code == 200
    assert recalculated.json()['id'] != original['id']
    assert recalculated.json()['signal_reason'] == original['signal_reason']
