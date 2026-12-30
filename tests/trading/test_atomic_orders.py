from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pytest

from tests.market.test_daily_data_readiness import market_clock, workspace_user
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_quote_freshness import quote_source


def prepare_buy(client, market_clock, quote_source):
    return _prepare_order(client, market_clock, quote_source, closes=None)


def _prepare_order(client, market_clock, quote_source, *, closes):
    _, end = seed_trend_entry_history(closes=closes)
    market_clock['now'] = datetime.combine(end + timedelta(days=1), datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=10)
    quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
    user_id = workspace_user(client)
    return {'user_id': user_id, 'code': '2330', 'strategy_name': 'sma200_trend', 'execute_trade': True}


def test_insufficient_cash_records_rejection_without_fill_or_balance_change(client, market_clock, quote_source):
    request = prepare_buy(client, market_clock, quote_source)
    quote_source['payload']['realtime']['latest_trade_price'] = '300'
    response = client.post('/api/v1/strategies/run', json=request)
    assert response.status_code == 200
    assert '高於200 日簡單移動平均線' in response.json()['signal_reason']
    assert response.json()['execution']['status'] == 'REJECTED'
    user_id = request['user_id']
    orders = client.get(f'/api/v1/portfolio/orders?user_id={user_id}')
    assert orders.status_code == 200
    assert len(orders.json()) == 1
    assert orders.json()[0]['status'] == 'REJECTED'
    assert orders.json()[0]['rejection_code'] == 'insufficient_cash'
    assert orders.json()[0]['filled_quantity'] == 0
    assert orders.json()[0]['avg_fill_price'] is None
    assert client.get(f'/api/v1/portfolio/trades?user_id={user_id}').json() == []
    assert client.get(f'/api/v1/portfolio/positions?user_id={user_id}').json() == []
    assert client.get(f'/api/v1/portfolio?user_id={user_id}').json()['available_cash'] == 200_000
    saved = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true').json()[0]
    assert saved['execution']['status'] == 'REJECTED'
    assert saved['signal_reason'] == response.json()['signal_reason']


def test_personal_signal_diagnostics_keep_balances_out_of_execution_summary(client, market_clock, quote_source):
    request = prepare_buy(client, market_clock, quote_source)
    executed = client.post('/api/v1/strategies/run', json=request).json()
    assert executed['execution']['available_cash'] == 99_858
    saved = client.get('/api/v1/strategies/signals?scope=personal&latest_only=true').json()[0]
    assert saved['execution']['status'] == 'APPLIED'
    for field in ('available_cash', 'market_value', 'total_equity'):
        assert saved['execution'][field] is None
        assert field not in saved['snapshot']['execution_result']


@pytest.mark.parametrize('failure_stage', ['trade_insert', 'final_order_status', 'account_update'])
def test_storage_failure_rolls_back_whole_fill_and_later_retry_succeeds(client, market_clock, quote_source, failure_stage):
    from backend.db.session import get_engine

    request = prepare_buy(client, market_clock, quote_source)
    triggers = {
        'trade_insert': "BEFORE INSERT ON trades",
        'final_order_status': "BEFORE UPDATE ON orders WHEN NEW.status='FILLED'",
        'account_update': 'BEFORE UPDATE ON accounts',
    }
    with get_engine().begin() as connection:
        connection.exec_driver_sql(f"CREATE TRIGGER fail_fill {triggers[failure_stage]} BEGIN SELECT RAISE(ABORT, 'test storage failure'); END")
    response = client.post('/api/v1/strategies/run', json=request)
    assert response.status_code == 200, response.text
    assert response.json()['execution']['status'] == 'REJECTED'
    assert response.json()['execution']['rejection_code'] == 'storage_error'
    user_id = request['user_id']
    assert client.get(f'/api/v1/portfolio/trades?user_id={user_id}').json() == []
    assert client.get(f'/api/v1/portfolio/positions?user_id={user_id}&include_closed=true').json() == []
    assert client.get(f'/api/v1/portfolio?user_id={user_id}').json()['available_cash'] == 200_000
    orders = client.get(f'/api/v1/portfolio/orders?user_id={user_id}').json()
    assert [order['status'] for order in orders] == ['REJECTED']
    assert orders[0]['filled_quantity'] == 0
    with get_engine().begin() as connection:
        connection.exec_driver_sql('DROP TRIGGER fail_fill')
    retry = client.post('/api/v1/strategies/run', json=request)
    assert retry.status_code == 200
    assert retry.json()['execution']['status'] == 'APPLIED'
    assert retry.json()['id'] != response.json()['id']
    assert retry.json()['execution_identity']['key'] == response.json()['execution_identity']['key']
    assert retry.json()['execution_identity']['disposition'] == 'retry'
    assert retry.json()['execution_identity']['retry_of_id'] == response.json()['id']
    assert retry.json()['execution_identity']['attempt'] == 2
    repeated = client.post('/api/v1/strategies/run', json=request).json()
    assert repeated['id'] == retry.json()['id']
    assert repeated['execution_identity']['disposition'] == 'replayed'
    history = client.get('/api/v1/strategies/signals?scope=personal').json()
    assert len(history) == 2
    assert history[1]['execution']['status'] == 'REJECTED'
    trades = client.get(f'/api/v1/portfolio/trades?user_id={user_id}').json()
    assert len(trades) == 1
    assert trades[0]['fill_quantity'] == 1000
    assert client.get(f'/api/v1/portfolio?user_id={user_id}').json()['available_cash'] == 99_858
    assert [order['status'] for order in client.get(f'/api/v1/portfolio/orders?user_id={user_id}').json()] == ['FILLED', 'REJECTED']


@pytest.mark.parametrize('scenario', ['success', 'insufficient_position', 'stale_quote'])
def test_sell_validates_current_position_and_quote_with_atomic_accounting(client, market_clock, quote_source, scenario):
    from backend.db.session import get_engine

    # The prior close crosses below SMA200. Execution must still use the fresh quote.
    request = _prepare_order(client, market_clock, quote_source, closes=[90] * 200 + [89])
    user_id = request['user_id']
    boot = client.post('/api/v1/portfolio/bootstrap', json={
        'user_id': user_id, 'username': 'readiness', 'email': 'readiness@example.com',
        'initial_cash': 290_000, 'available_cash': 200_000,
        'positions': [{'code': '2330', 'quantity': 1000, 'avg_cost': 90, 'market_price': 100}],
    })
    assert boot.status_code == 200
    if scenario == 'insufficient_position':
        # A real database trigger changes the position after signal evaluation;
        # the fill boundary must read current storage and roll back all side effects.
        with get_engine().begin() as connection:
            connection.exec_driver_sql("CREATE TRIGGER reduce_position BEFORE INSERT ON orders WHEN NEW.status='PENDING' BEGIN UPDATE positions SET quantity=999 WHERE user_id=NEW.user_id AND stock_id=NEW.stock_id; END")
    elif scenario == 'stale_quote':
        quote_source['payload']['timestamp'] -= 121
    result = client.post('/api/v1/strategies/run', json=request)
    assert result.status_code == 200, result.text
    assert result.json()['signal'] == 'SELL'
    execution = result.json()['execution']
    summary = client.get(f'/api/v1/portfolio?user_id={user_id}').json()
    trades = client.get(f'/api/v1/portfolio/trades?user_id={user_id}').json()
    positions = client.get(f'/api/v1/portfolio/positions?user_id={user_id}&include_closed=true').json()
    orders = client.get(f'/api/v1/portfolio/orders?user_id={user_id}').json()
    if scenario == 'success':
        assert execution['status'] == 'APPLIED'
        assert len(trades) == 1
        assert trades[0]['side'] == 'SELL'
        assert trades[0]['fee'] == 142 and trades[0]['tax'] == 300
        assert summary['available_cash'] == 299_558
        assert positions[0]['quantity'] == 0
        assert positions[0]['realized_pnl'] == 9558
        assert orders[0]['status'] == 'FILLED'
    else:
        assert execution['status'] == 'REJECTED'
        assert execution['rejection_code'] == ('insufficient_position' if scenario == 'insufficient_position' else 'quote_stale')
        assert trades == []
        assert summary['available_cash'] == 200_000
        assert positions[0]['quantity'] == 1000
        assert positions[0]['realized_pnl'] == 0
        assert orders[0]['status'] == 'REJECTED'


def test_legacy_order_upgrade_keeps_fill_and_unknown_rejection_fields(client, market_clock, quote_source):
    from fastapi.testclient import TestClient
    from backend.main import create_app
    from backend.db.session import get_engine

    request = prepare_buy(client, market_clock, quote_source)
    executed = client.post('/api/v1/strategies/run', json=request).json()
    assert executed['execution']['applied'] is True
    with get_engine().begin() as connection:
        connection.exec_driver_sql('ALTER TABLE orders DROP COLUMN rejection_code')
        connection.exec_driver_sql('ALTER TABLE orders DROP COLUMN rejection_reason')
        connection.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0007_order_rejection'")
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
        response = upgraded.get(f'/api/v1/portfolio/orders?user_id={request["user_id"]}')
        assert response.status_code == 200
        order = response.json()[0]
        assert order['id'] == executed['execution']['order_id']
        assert order['status'] == 'FILLED'
        assert order['filled_quantity'] == 1000
        assert order['avg_fill_price'] == 100
        assert order['rejection_code'] is None
        assert order['rejection_reason'] is None
