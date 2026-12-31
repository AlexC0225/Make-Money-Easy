import pytest

from tests.trading.test_atomic_orders import prepare_buy
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_repeated_strategy_execution_returns_original_without_second_trade(client, market_clock, quote_source):
    request = prepare_buy(client, market_clock, quote_source)
    first = client.post('/api/v1/strategies/run', json=request)
    assert first.status_code == 200
    assert first.json()['execution']['status'] == 'APPLIED'
    repeated = client.post('/api/v1/strategies/run', json=request)
    assert repeated.status_code == 200
    # The same daily signal must not become a fresh SELL after its BUY changed holdings.
    assert repeated.json()['id'] == first.json()['id']
    assert repeated.json()['signal'] == 'BUY'
    assert repeated.json()['execution_identity']['disposition'] == 'replayed'
    assert first.json()['execution_identity']['disposition'] == 'new'
    assert repeated.json()['execution_identity']['key'] == first.json()['execution_identity']['key']
    assert len(client.get('/api/v1/portfolio/trades').json()) == 1
    assert client.get('/api/v1/portfolio').json()['available_cash'] == 99_858
    assert client.get('/api/v1/portfolio/positions').json()[0]['quantity'] == 1000
    history = client.get('/api/v1/strategies/signals?scope=personal').json()
    assert len(history) == 1
    assert history[0]['execution_identity']['replay_count'] == 1


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
@pytest.mark.parametrize('codes', [('2330', '2330', '2330'), ('2330', '2317', '2454')], ids=['same_signal', 'shared_cash'])
def test_concurrent_executions_keep_one_fill_and_conserve_cash(client, market_clock, quote_source, codes):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from fastapi.testclient import TestClient
    from tests.backtests.test_backtest_funds import seed_trend_entry_history

    request = prepare_buy(client, market_clock, quote_source)
    extra_codes = tuple(code for code in codes if code != '2330')
    if extra_codes:
        seed_trend_entry_history(extra_codes)
    barrier = Barrier(3)

    def execute(code):
        with TestClient(client.app, cookies=client.cookies, headers={'X-MME-Request': '1'}) as caller:
            barrier.wait(timeout=15)
            return caller.post('/api/v1/strategies/run', json={**request, 'code': code})

    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(execute, codes))
    assert [response.status_code for response in responses] == [200, 200, 200]
    results = [response.json() for response in responses]
    if not extra_codes:
        assert len({result['id'] for result in results}) == 1
        assert sorted(result['execution_identity']['disposition'] for result in results) == ['new', 'replayed', 'replayed']
    else:
        assert sorted(result['execution']['status'] for result in results) == ['APPLIED', 'REJECTED', 'REJECTED']
    trades = client.get('/api/v1/portfolio/trades').json()
    assert len(trades) == 1
    assert trades[0]['fill_quantity'] == 1000
    assert trades[0]['fee'] == 142
    assert client.get('/api/v1/portfolio').json()['available_cash'] == 99_858
    positions = client.get('/api/v1/portfolio/positions').json()
    assert len(positions) == 1 and positions[0]['quantity'] == 1000


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_execution_identity_and_original_results_are_private_to_each_member(client, market_clock, quote_source):
    from tests.portfolio.test_member_portfolio import second_member

    request = prepare_buy(client, market_clock, quote_source)
    first = client.post('/api/v1/strategies/run', json=request).json()
    with second_member(client)[0] as member:
        assert member.post('/api/v1/strategies/run', json=request).status_code == 404
        second = member.post('/api/v1/strategies/run', json={**request, 'user_id': None}).json()
        assert second['execution_identity']['key'] != first['execution_identity']['key']
        assert second['execution']['status'] == 'APPLIED'
        assert member.get('/api/v1/strategies/signals?scope=personal').json()[0]['id'] == second['id']
        assert len(member.get('/api/v1/portfolio/trades').json()) == 1
    assert client.get('/api/v1/strategies/signals?scope=personal').json()[0]['id'] == first['id']


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_legacy_execution_upgrade_preserves_result_without_inventing_identity(client, market_clock, quote_source):
    from fastapi.testclient import TestClient
    from backend.db.session import get_engine
    from backend.main import create_app

    request = prepare_buy(client, market_clock, quote_source)
    original = client.post('/api/v1/strategies/run', json=request).json()
    trades = client.get('/api/v1/portfolio/trades').json()
    with get_engine().begin() as db:
        new_columns = ('execution_key', 'execution_attempt', 'retry_of_id', 'replay_count')
        if db.dialect.name == 'sqlite':
            # SQLite cannot DROP a column with a table-level foreign key. Build
            # the prior table shape, including its old keys and stored rows.
            from sqlalchemy import Column, ForeignKey, MetaData, Table, select
            metadata = MetaData()
            current = Table('strategy_runs', metadata, autoload_with=db)
            old_columns = [column for column in current.columns if column.name not in new_columns]
            legacy = Table('strategy_runs_legacy', metadata, *[
                Column(column.name, column.type,
                       *(ForeignKey(key.target_fullname) for key in column.foreign_keys),
                       primary_key=column.primary_key, nullable=column.nullable,
                       server_default=column.server_default)
                for column in old_columns
            ])
            legacy.create(db)
            db.execute(legacy.insert().from_select([column.name for column in old_columns], select(*old_columns)))
            current.drop(db)
            db.exec_driver_sql('ALTER TABLE strategy_runs_legacy RENAME TO strategy_runs')
        else:
            db.exec_driver_sql('DROP INDEX uq_strategy_execution_attempt')
            for column in new_columns:
                db.exec_driver_sql(f'ALTER TABLE strategy_runs DROP COLUMN {column}')
        db.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0022_execution_identity'")
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
        saved = upgraded.get('/api/v1/strategies/signals?scope=personal').json()[0]
        assert saved['id'] == original['id']
        assert saved['execution']['status'] == 'APPLIED'
        assert saved['execution']['order_id'] == original['execution']['order_id']
        assert saved['execution_identity'] is None
        assert upgraded.get('/api/v1/portfolio/trades').json() == trades


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_new_completed_daily_signal_on_same_calendar_day_is_not_a_replay(client, market_clock, quote_source):
    from sqlalchemy import select
    from backend.db.models.market_data import DailyPrice
    from backend.db.models.stock import Stock
    from backend.db.session import get_session_factory

    request = prepare_buy(client, market_clock, quote_source)
    original = client.post('/api/v1/strategies/run', json=request).json()
    assert original['signal'] == 'BUY'
    assert original['execution']['status'] == 'APPLIED'
    market_clock['now'] = market_clock['now'].replace(hour=18)
    with get_session_factory()() as db:
        stock_id = db.scalar(select(Stock.id).where(Stock.code == '2330'))
        db.add(DailyPrice(stock_id=stock_id, trade_date=market_clock['now'].date(),
                         open_price=100, high_price=101, low_price=89, close_price=90,
                         volume=100000, turnover=9500000, transaction_count=1000,
                         source_fetched_at=market_clock['now']))
        db.commit()
    current = client.post('/api/v1/strategies/run', json=request).json()
    assert current['id'] != original['id']
    assert current['execution_identity']['key'] != original['execution_identity']['key']
    assert current['execution_identity']['disposition'] == 'new'
    assert current['signal'] == 'SELL'
    assert current['execution']['status'] == 'REJECTED'
    assert current['execution']['rejection_code'] == 'quote_stale'
    assert len(client.get('/api/v1/portfolio/trades').json()) == 1
    assert original['data_readiness']['expected_data_date'] != current['data_readiness']['expected_data_date']
    assert current['data_readiness']['expected_data_date'] == market_clock['now'].date().isoformat()
