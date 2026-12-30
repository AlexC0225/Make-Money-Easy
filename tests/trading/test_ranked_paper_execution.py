import pytest

from backend.api.deps import get_twstock_client
from tests.trading.test_atomic_orders import prepare_buy
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.market.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_imported_position_does_not_inherit_an_older_buy_price_or_date(client, market_clock, quote_source):
    request = prepare_buy(client, market_clock, quote_source)
    assert client.post('/api/v1/strategies/run', json=request).json()['execution']['status'] == 'APPLIED'
    original_trades = client.get('/api/v1/portfolio/trades').json()
    imported = client.post('/api/v1/portfolio/bootstrap', json={
        'user_id': request['user_id'], 'username': 'readiness', 'email': 'readiness@example.com',
        'initial_cash': 350_000, 'available_cash': 200_000,
        'positions': [{'code': '2330', 'quantity': 1000, 'avg_cost': 150, 'market_price': 100}],
    })
    assert imported.status_code == 200, imported.text
    analyzed = client.post('/api/v1/strategies/run', json={**request, 'execute_trade': False})
    assert analyzed.status_code == 200, analyzed.text
    context = analyzed.json()['portfolio_context']['position']
    assert context['entry_price'] == 150
    assert context['entry_date'] is None
    assert analyzed.json()['signal'] == 'HOLD'
    assert client.get('/api/v1/portfolio/trades').json() == original_trades


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_legacy_position_upgrade_does_not_invent_a_link_to_a_retained_trade(client, market_clock, quote_source):
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, ForeignKey, MetaData, Table, UniqueConstraint, select
    from backend.db.session import get_engine
    from backend.main import create_app

    request = prepare_buy(client, market_clock, quote_source)
    assert client.post('/api/v1/strategies/run', json=request).json()['execution']['status'] == 'APPLIED'
    original_trades = client.get('/api/v1/portfolio/trades').json()
    original_positions = client.get('/api/v1/portfolio/positions').json()
    with get_engine().begin() as db:
        if db.dialect.name == 'sqlite':
            metadata = MetaData()
            current = Table('positions', metadata, autoload_with=db)
            old_columns = [column for column in current.columns if column.name != 'entry_trade_id']
            legacy = Table('positions_legacy', metadata, *[
                Column(column.name, column.type,
                       *(ForeignKey(key.target_fullname) for key in column.foreign_keys),
                       primary_key=column.primary_key, nullable=column.nullable,
                       server_default=column.server_default) for column in old_columns
            ], UniqueConstraint('user_id', 'stock_id', name='uq_positions_user_stock'))
            legacy.create(db)
            db.execute(legacy.insert().from_select([column.name for column in old_columns], select(*old_columns)))
            current.drop(db)
            db.exec_driver_sql('ALTER TABLE positions_legacy RENAME TO positions')
        else:
            db.exec_driver_sql('ALTER TABLE positions DROP COLUMN entry_trade_id')
        db.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0024_position_entry_source'")
    for _ in range(2):
        with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
            analyzed = upgraded.post('/api/v1/strategies/run', json={**request, 'execute_trade': False})
            assert analyzed.status_code == 200, analyzed.text
            context = analyzed.json()['portfolio_context']['position']
            assert context['entry_price'] == 100.142
            assert context['entry_date'] is None
            assert upgraded.get('/api/v1/portfolio/trades').json() == original_trades
            assert upgraded.get('/api/v1/portfolio/positions').json() == original_positions


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
@pytest.mark.parametrize('watchlist_order', [('2317', '2330'), ('2330', '2317')])
def test_equal_rank_entries_allocate_cash_by_declared_code_order(client, market_clock, quote_source, watchlist_order):
    prepare_buy(client, market_clock, quote_source)
    seed_rsi_entry_history(('2317',))
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    for code in watchlist_order:
        assert client.post('/api/v1/watchlist', json={'code': code}).status_code == 201
    assert client.get('/api/v1/strategies/automation/1').status_code == 200
    response = client.post('/api/v1/jobs/run/automation')
    assert response.status_code == 200, response.text
    trades = client.get('/api/v1/portfolio/trades').json()
    assert [trade['stock_code'] for trade in trades] == ['2317']
    details = response.json()['execution_details']
    assert [detail['code'] for detail in details] == ['2317', '2330']
    assert details[0]['allocation']['ranking_policy']['version'] == 'entry_margin_v1'
    assert details[0]['allocation']['ranking']['rank'] == 1
    assert details[1]['allocation']['ranking']['rank'] == 2
    assert client.get('/api/v1/portfolio').json()['available_cash'] == 99_858
    assert client.get(f"/api/v1/jobs/automation/{response.json()['run_id']}").json()['execution_details'] == details
    assert client.get('/api/v1/strategies/candidate-batches').json() == []


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_inactive_entry_without_candidate_rank_cannot_receive_an_allocation(client, market_clock, quote_source):
    from sqlalchemy import update
    from backend.db.models.stock import Stock
    from backend.db.session import get_session_factory

    prepare_buy(client, market_clock, quote_source)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    assert client.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
    assert client.get('/api/v1/strategies/automation/1').status_code == 200
    with get_session_factory()() as db:
        db.execute(update(Stock).where(Stock.code == '2330').values(is_active=False))
        db.commit()
    result = client.post('/api/v1/jobs/run/automation').json()
    assert client.get('/api/v1/portfolio/trades').json() == []
    assert result['execution_details'] == []
    assert client.get('/api/v1/jobs/sync/targets').json()['entry_candidate_codes'] == []
    assert client.get('/api/v1/portfolio').json()['available_cash'] == 200_000


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_plan_retains_policies_and_refuses_a_silent_cost_policy_change(client, market_clock, quote_source, monkeypatch):
    from backend.config import get_settings

    prepare_buy(client, market_clock, quote_source)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    assert client.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
    config = client.get('/api/v1/strategies/automation/1').json()
    assert config['execution_policy']['id'] == 'paper_current_quote_v3'
    assert config['execution_policy']['minimum_fee'] == 1
    assert config['execution_policy']['slippage_bps'] == 0
    assert config['allocation_policy']['id'] == 'holdings_then_entry_rank_v1'
    assert config['allocation_policy']['entry_ranking']['version'] == 'entry_margin_v1'
    monkeypatch.setattr(get_settings(), 'default_fee_rate', 0.002)
    retained = client.get('/api/v1/strategies/automation/1').json()
    assert retained['execution_policy'] == config['execution_policy']
    refused = client.post('/api/v1/jobs/run/automation').json()
    assert refused['status'] == 'failed'
    assert client.get('/api/v1/portfolio/trades').json() == []
    saved = client.put('/api/v1/strategies/automation/1', json={
        'expected_version': config['version'], 'strategy_name': config['strategy_name'],
        'enabled': True, 'buy_quantity': 1000, 'position_sizing_mode': 'fixed_shares',
        'cash_allocation_pct': 10, 'max_open_positions': 20,
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()['execution_policy']['fee_rate'] == 0.002
    completed = client.post('/api/v1/jobs/run/automation').json()
    assert completed['counts']['applied'] == 1
    assert completed['execution_details'][0]['execution_policy'] == saved.json()['execution_policy']
    assert client.get('/api/v1/portfolio/trades').json()[0]['fee'] == 200


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_identical_fill_prices_and_costs_replay_the_same_buy_sell_ledger(client, market_clock, quote_source):
    from datetime import timedelta, timezone
    from sqlalchemy import select, update
    from backend.db.models.market_data import DailyPrice
    from backend.db.models.stock import Stock
    from backend.db.session import get_session_factory
    from tests.backtests.test_backtest_funds import run_rsi_backtest

    request = prepare_buy(client, market_clock, quote_source)
    exit_day = market_clock['now'].date()
    entry_day = exit_day - timedelta(days=1)
    with get_session_factory()() as db:
        stock_id = db.scalar(select(Stock.id).where(Stock.code == '2330'))
        # The next close is above the raw entry price (100), but below the
        # fee-inclusive average cost (100.142). Both paths must use the same
        # strategy entry-price definition, while the ledger still includes fees.
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == stock_id, DailyPrice.trade_date == entry_day)
                   .values(close_price=100.1, high_price=101))
        db.add(DailyPrice(stock_id=stock_id, trade_date=exit_day,
                         open_price=110, high_price=111, low_price=109, close_price=110,
                         volume=100000, turnover=11000000, transaction_count=1000,
                         source_fetched_at=market_clock['now'].replace(hour=18).astimezone(timezone.utc)))
        db.commit()
    market_clock['now'] = market_clock['now'].replace(hour=18)
    historical = run_rsi_backtest(client, entry_day - timedelta(days=1), exit_day, initial_cash=200000)['result']
    assert [row['side'] for row in historical['trades']] == ['BUY', 'SELL'], [
        (row['date'], row['signal'], row['snapshot']['close'], row['snapshot']['entry_price'])
        for row in historical['signals']]
    for day, price, side in [(entry_day, 100, 'BUY'), (exit_day, 110, 'SELL')]:
        market_clock['now'] = market_clock['now'].replace(year=day.year, month=day.month, day=day.day, hour=9, minute=0)
        quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
        quote_source['payload']['realtime']['latest_trade_price'] = str(price)
        assert client.get('/api/v1/stocks/2330/quote?force_refresh=true').status_code == 200
        executed = client.post('/api/v1/strategies/run', json=request).json()
        assert executed['signal'] == side and executed['execution']['status'] == 'APPLIED'
        assert client.post('/api/v1/strategies/run', json=request).json()['id'] == executed['id']
    trades = list(reversed(client.get('/api/v1/portfolio/trades').json()))
    assert [(row['side'], row['fill_price'], row['fill_quantity'], row['fee'], row['tax']) for row in trades] == [
        ('BUY', 100, 1000, 142, 0), ('SELL', 110, 1000, 156, 330)]
    assert [(row['side'], row['price'], row['quantity'], row['fee'], row['tax']) for row in historical['trades']] == [
        ('BUY', 100, 1000, 142, 0), ('SELL', 110, 1000, 156, 330)]
    assert historical['final_cash'] == 209372
    assert historical['realized_pnl'] == 9372
    assert client.get('/api/v1/portfolio').json()['available_cash'] == 209372
    assert client.get('/api/v1/portfolio/positions?include_closed=true').json()[0]['realized_pnl'] == 9372
    # Matching this controlled tape does not equate current-quote execution with
    # a historical daily-open policy in ordinary operation.
    assert historical['execution_policy']['id'] == 'daily_next_open_v1'
    assert executed['snapshot']['execution_policy']['id'] == 'paper_current_quote_v3'


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_paper_and_historical_execution_share_trading_day_holding_duration(client, market_clock, quote_source):
    from datetime import date, datetime, timezone
    from zoneinfo import ZoneInfo
    from sqlalchemy import select
    from backend.db.models.market_data import DailyPrice
    from backend.db.models.stock import Stock
    from backend.db.session import get_session_factory
    from tests.backtests.test_backtest_funds import run_rsi_backtest

    request = prepare_buy(client, market_clock, quote_source)
    sessions = [(date(2025, 10, 10), 100, 99), (date(2025, 10, 13), 98, 98),
                (date(2025, 10, 14), 97, 97), (date(2025, 10, 15), 96, 96)]
    with get_session_factory()() as db:
        stock_id = db.scalar(select(Stock.id).where(Stock.code == '2330'))
        for day, opening, close in sessions:
            db.add(DailyPrice(stock_id=stock_id, trade_date=day, open_price=opening,
                             high_price=opening + 1, low_price=close - 1, close_price=close,
                             volume=100000, turnover=10000000, transaction_count=1000,
                             source_fetched_at=datetime.combine(day, datetime.min.time(), ZoneInfo('Asia/Taipei'))
                             .replace(hour=18).astimezone(timezone.utc)))
        db.commit()
    market_clock['now'] = datetime(2025, 10, 15, 18, tzinfo=ZoneInfo('Asia/Taipei'))
    historical = run_rsi_backtest(client, date(2025, 10, 9), date(2025, 10, 15), initial_cash=200000)['result']
    assert [(trade['side'], trade['date']) for trade in historical['trades']] == [('BUY', '2025-10-10'), ('SELL', '2025-10-15')]
    for (day, opening, _), expected in zip(sessions, ['BUY', 'HOLD', 'HOLD', 'SELL']):
        market_clock['now'] = datetime.combine(day, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=9)
        quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
        quote_source['payload']['realtime']['latest_trade_price'] = str(opening)
        assert client.get('/api/v1/stocks/2330/quote?force_refresh=true').status_code == 200
        result = client.post('/api/v1/strategies/run', json=request).json()
        assert result['signal'] == expected
    assert result['signal_reason'] == 'max_hold_2_days'
    trades = list(reversed(client.get('/api/v1/portfolio/trades').json()))
    assert all(datetime.fromisoformat(trade['executed_at']).tzinfo is not None for trade in trades)
    assert [datetime.fromisoformat(trade['executed_at']).astimezone(ZoneInfo('Asia/Taipei')).date().isoformat()
            for trade in trades] == ['2025-10-10', '2025-10-15']
    assert historical['final_cash'] == 195434
    assert client.get('/api/v1/portfolio').json()['available_cash'] == 195434


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_replay_after_policy_update_identifies_the_original_fill_policy(client, market_clock, quote_source, monkeypatch):
    from backend.config import get_settings
    from tests.trading.test_automation_editing import update_payload

    prepare_buy(client, market_clock, quote_source)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    assert client.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
    config = client.get('/api/v1/strategies/automation/1').json()
    original = client.post('/api/v1/jobs/run/automation').json()
    assert original['counts']['applied'] == 1
    monkeypatch.setattr(get_settings(), 'default_fee_rate', 0.002)
    assert client.put('/api/v1/strategies/automation/1', json=update_payload(config)).status_code == 200
    repeated = client.post('/api/v1/jobs/run/automation').json()
    assert repeated['counts']['applied'] == 0
    detail = repeated['execution_details'][0]
    assert detail['execution_identity']['disposition'] == 'replayed'
    assert detail['execution_policy'] == original['execution_details'][0]['execution_policy']
    assert detail['execution_policy']['fee_rate'] == 0.001425
    assert detail['allocation'] == original['execution_details'][0]['allocation']
    assert len(client.get('/api/v1/portfolio/trades').json()) == 1


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_stronger_candidate_precedes_lower_code_and_obeys_position_limit(client, market_clock, quote_source):
    from datetime import timedelta
    from tests.research.test_candidate_ranking import seed_ranked_rsi_candidates
    from tests.market.test_daily_data_readiness import workspace_user
    from tests.trading.test_automation_editing import update_payload

    seed_ranked_rsi_candidates(market_clock)
    market_clock['now'] = (market_clock['now'] + timedelta(days=1)).replace(hour=9)
    quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
    workspace_user(client)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    for code in ('2454', '2330'):
        assert client.post('/api/v1/watchlist', json={'code': code}).status_code == 201
    assert client.put('/api/v1/watchlist/exclusions/2317').status_code == 204
    config = client.get('/api/v1/strategies/automation/1').json()
    assert client.put('/api/v1/strategies/automation/1', json=update_payload(config, max_open_positions=1)).status_code == 200
    result = client.post('/api/v1/jobs/run/automation').json()
    assert [row['code'] for row in result['execution_details']] == ['2454', '2330']
    assert [row['allocation']['ranking']['score'] for row in result['execution_details']] == [100, 50]
    assert result['execution_details'][1]['execution']['status'] == 'SKIPPED'
    assert [trade['stock_code'] for trade in client.get('/api/v1/portfolio/trades').json()] == ['2454']


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_old_automation_policy_upgrade_preserves_settings_as_unknown(client):
    from fastapi.testclient import TestClient
    from backend.db.session import get_engine
    from backend.main import create_app
    from tests.trading.test_automation_editing import update_payload

    original = client.get('/api/v1/strategies/automation/1').json()
    with get_engine().begin() as db:
        for column in ('execution_policy', 'allocation_policy'):
            db.exec_driver_sql(f'ALTER TABLE automation_configs DROP COLUMN {column}')
        db.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0023_automation_policies'")
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
        legacy = upgraded.get('/api/v1/strategies/automation/1').json()
        assert legacy['execution_policy'] is None and legacy['allocation_policy'] is None
        assert legacy['policy_compatible'] is False
        assert legacy['version'] == original['version']
        assert legacy['buy_quantity'] == original['buy_quantity']
        assert legacy['current_policies']['execution_policy']['id'] == 'paper_current_quote_v3'
        saved = upgraded.put('/api/v1/strategies/automation/1', json=update_payload(legacy)).json()
        assert saved['policy_compatible'] is True
        assert saved['version'] == legacy['version'] + 1
