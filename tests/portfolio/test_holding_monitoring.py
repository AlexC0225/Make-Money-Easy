from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.backtests.test_backtest_funds import seed_trend_entry_history


def prepare_holdings(client, market_clock, quote_source, *, entry_candidate=True):
    _, end = seed_trend_entry_history(('2330', '2317'))
    from sqlalchemy import select
    from backend.db.models.stock import Stock
    from backend.db.models.market_data import DailyPrice
    from backend.db.session import get_session_factory
    with get_session_factory()() as db:
        low_liquidity_codes = ['2330'] if entry_candidate else ['2330', '2317']
        ids = select(Stock.id).where(Stock.code.in_(low_liquidity_codes))
        db.query(DailyPrice).filter(DailyPrice.stock_id.in_(ids)).update({'turnover': 1_000_000}, synchronize_session=False)
        # The held stock has fallen below the 200-day mean. Entry liquidity
        # requirements must not suppress the exit evaluation.
        held_id = db.scalar(select(Stock.id).where(Stock.code == '2330'))
        db.query(DailyPrice).filter(DailyPrice.stock_id == held_id, DailyPrice.trade_date == end).update(
            {'low_price': 88, 'close_price': 89}, synchronize_session=False)
        db.commit()
    market_clock['now'] = datetime.combine(end + timedelta(days=1), datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=10)
    quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
    boot = client.post('/api/v1/portfolio/bootstrap', json={
        'username': 'monitor', 'email': 'monitor@example.com',
        'initial_cash': 91_000, 'available_cash': 1_000,
        'positions': [{'code': '2330', 'quantity': 1000, 'avg_cost': 90, 'market_price': 100}],
    })
    assert boot.status_code == 200, boot.text
    user_id = boot.json()['user_id']
    assert client.get(f'/api/v1/strategies/automation/{user_id}').status_code == 200
    added = client.post('/api/v1/watchlist', json={'user_id': user_id, 'code': '2330'})
    assert added.status_code == 201, added.text
    assert client.delete(f'/api/v1/watchlist/2330?user_id={user_id}').status_code == 204
    if entry_candidate:
        assert client.post('/api/v1/watchlist', json={'user_id': user_id, 'code': '2317'}).status_code == 201
    return user_id


def test_removed_watchlist_holding_is_in_sync_and_separate_from_entry_candidates(client, market_clock, quote_source):
    user_id = prepare_holdings(client, market_clock, quote_source)
    response = client.get(f'/api/v1/jobs/sync/targets?user_id={user_id}')
    assert response.status_code == 200
    selection = response.json()
    assert selection['holding_codes'] == ['2330']
    assert selection['entry_candidate_codes'] == ['2317']
    assert '2330' in selection['codes']
    assert '2330' not in selection['watchlist_codes']
    assert '2330' not in selection['tradable_pool_codes']


def test_out_of_pool_holding_sells_before_new_entry_and_persists_assessment(client, market_clock, quote_source):
    user_id = prepare_holdings(client, market_clock, quote_source)
    response = client.post('/api/v1/jobs/run/automation')
    assert response.status_code == 200, response.text
    details = response.json()['execution_details']
    assert [(item['code'], item['evaluation_scope']) for item in details] == [('2330', 'holding'), ('2317', 'entry')]
    assert details[0]['signal'] == 'SELL'
    assert details[0]['execution']['status'] == 'APPLIED'
    assert details[0]['assessment']['status'] == 'evaluated'
    assert details[1]['execution']['status'] == 'APPLIED'
    trades = client.get(f'/api/v1/portfolio/trades?user_id={user_id}').json()
    assert [(trade['stock_code'], trade['side']) for trade in reversed(trades)] == [('2330', 'SELL'), ('2317', 'BUY')]
    positions = client.get(f'/api/v1/portfolio/positions?user_id={user_id}&include_closed=true').json()
    closed = next(position for position in positions if position['stock_code'] == '2330')
    assert closed['quantity'] == 0
    assert closed['last_assessment'] == details[0]['assessment']
    assert datetime.fromisoformat(closed['last_assessment']['checked_at']) == market_clock['now']
    assert client.get(f'/api/v1/portfolio?user_id={user_id}').json()['available_cash'] == 416


@pytest.mark.parametrize('failure', ['missing_history', 'stale_quote', 'storage_failure'])
def test_monitoring_records_unevaluated_or_rejected_without_losing_holding(client, market_clock, quote_source, failure):
    from backend.db.session import get_engine

    user_id = prepare_holdings(client, market_clock, quote_source, entry_candidate=False)
    if failure == 'missing_history':
        with get_engine().begin() as connection:
            connection.exec_driver_sql('DELETE FROM daily_prices')
    elif failure == 'stale_quote':
        quote_source['payload']['timestamp'] -= 121
    else:
        with get_engine().begin() as connection:
            connection.exec_driver_sql("CREATE TRIGGER fail_exit BEFORE INSERT ON trades BEGIN SELECT RAISE(ABORT, 'exit failed'); END")
    result = client.post('/api/v1/jobs/run/automation')
    assert result.status_code == 200, result.text
    detail = result.json()['execution_details'][0]
    assert detail['evaluation_scope'] == 'holding'
    assert detail['assessment']['status'] == ('unevaluated' if failure == 'missing_history' else 'evaluated')
    assert detail['execution']['status'] == ('BLOCKED' if failure == 'missing_history' else 'REJECTED')
    positions = client.get(f'/api/v1/portfolio/positions?user_id={user_id}').json()
    assert positions[0]['quantity'] == 1000
    assert positions[0]['last_assessment'] == detail['assessment']
    assert positions[0]['last_assessment']['reason']
    assert client.get(f'/api/v1/portfolio/trades?user_id={user_id}').json() == []
    assert client.get(f'/api/v1/portfolio?user_id={user_id}').json()['available_cash'] == 1000


def test_inactive_holding_is_still_in_default_history_sync(client, market_clock, quote_source, monkeypatch):
    from backend.db.session import get_engine
    from backend.services.market.twstock_client import TwStockClient

    user_id = prepare_holdings(client, market_clock, quote_source, entry_candidate=False)
    with get_engine().begin() as connection:
        connection.exec_driver_sql('UPDATE stocks SET is_active=0')
    monkeypatch.setattr(TwStockClient, 'get_history', lambda self, **kwargs: [])
    response = client.post('/api/v1/jobs/sync/history', json={'user_id': user_id, 'year': 2025, 'month': 11})
    assert response.status_code == 200, response.text
    assert response.json()['holding_codes'] == ['2330']
    assert response.json()['codes'] == ['2330']
    assert response.json()['entry_candidate_codes'] == []
    assert '2330' in response.json()['readiness']
    custom = client.post('/api/v1/jobs/sync/history', json={'user_id': user_id, 'codes': ['2317'], 'year': 2025, 'month': 11})
    assert custom.status_code == 200
    assert custom.json()['codes'] == ['2330', '2317']
    assert custom.json()['holding_codes'] == ['2330']


def test_strategy_evaluation_failure_records_reason_for_held_stock(client, market_clock, quote_source):
    from backend.db.session import get_engine

    user_id = prepare_holdings(client, market_clock, quote_source, entry_candidate=False)
    # Legacy config may refer to a removed strategy; new editors reject this.
    with get_engine().begin() as connection:
        connection.exec_driver_sql("UPDATE automation_configs SET strategy_name='unavailable_strategy'")
    result = client.post('/api/v1/jobs/run/automation')
    assert result.status_code == 200, result.text
    assessment = client.get(f'/api/v1/portfolio/positions?user_id={user_id}').json()[0]['last_assessment']
    assert assessment['status'] == 'unevaluated'
    assert assessment['signal'] is None
    assert assessment['reason'] == 'Unknown strategy: unavailable_strategy'


def test_existing_positions_upgrade_without_inventing_monitoring_result(client, market_clock, quote_source):
    from fastapi.testclient import TestClient
    from backend.main import create_app
    from backend.db.session import get_engine

    user_id = prepare_holdings(client, market_clock, quote_source, entry_candidate=False)
    with get_engine().begin() as connection:
        connection.exec_driver_sql('ALTER TABLE positions DROP COLUMN last_assessment')
        connection.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0008_position_assessment'")
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
        position = upgraded.get(f'/api/v1/portfolio/positions?user_id={user_id}').json()[0]
        assert position['quantity'] == 1000
        assert position['avg_cost'] == 90
        assert position['last_assessment'] is None
