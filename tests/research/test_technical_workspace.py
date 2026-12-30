from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from backend.api.deps import get_twstock_client
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_member_portfolio import second_member
from tests.market.test_quote_freshness import quote_source
from tests.market.test_stocks import FakeTwStockClient


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)

TREND = 'sma200_trend'
BREAKOUT = 'donchian_20_10'
MOMENTUM = 'momentum_12_1'


def seed_pattern(clock, strategy=TREND):
    """The third-last session is the signal. Two more sessions exercise next-open fills."""
    seed_trend_entry_history(closes=[100 + i * 2 for i in range(306)])
    with get_session_factory()() as db:
        bars = db.query(DailyPrice).order_by(DailyPrice.trade_date).all()
        start, end = bars[-3].trade_date, bars[-1].trade_date
        clock['now'] = datetime.combine(start, time(18), ZoneInfo('Asia/Taipei'))
    return start, end


@pytest.mark.parametrize('strategy,rank_keys', [
    (TREND, {TREND}), (BREAKOUT, {BREAKOUT}), (MOMENTUM, {MOMENTUM}),
])
def test_same_pattern_explains_candidates_chart_and_next_open_backtest(client, market_clock, strategy, rank_keys):
    start, end = seed_pattern(market_clock, strategy)
    catalog = client.get('/api/v1/strategies/catalog').json()
    assert any(row['name'] == strategy and row['title'] for row in catalog)
    created = client.post('/api/v1/strategies/candidate-batches', json={'strategy_name': strategy, 'codes': ['2330']})
    assert created.status_code == 201, created.text
    candidate = created.json()['results'][0]
    assert candidate['signal'] == 'BUY'
    assert {c['key'] for c in candidate['ranking']['components']} == rank_keys
    assert candidate['ranking']['rank'] == 1
    response = client.get('/api/v1/technicals/2330', params={'strategy_name': strategy})
    assert response.status_code == 200, response.text
    analysis = response.json()
    assert analysis['entry']['conditions'] == candidate['evidence']['conditions']
    assert analysis['entry']['signal'] == 'BUY'
    assert analysis['holding'] is None
    assert analysis['bars'][-1]['trade_date'] == start.isoformat()
    assert analysis['bars'][-1]['volume_ma20'] == 2_000_000
    assert analysis['entry']['trigger'] == analysis['entry']['conditions'][0]['threshold']
    assert analysis['entry']['structure_level'] <= analysis['entry']['trigger']
    assert analysis['entry']['hold_reason']
    assert analysis['entry']['exit_rule']
    market_clock['now'] = datetime.combine(end, time(18), ZoneInfo('Asia/Taipei'))
    result = client.post('/api/v1/backtests/run', json={
        'code': '2330', 'strategy_name': strategy, 'start_date': start.isoformat(),
        'end_date': end.isoformat(), 'initial_cash': 1_000_000,
    })
    assert result.status_code == 201, result.text
    assert result.json()['result']['trades'][0]['signal_date'] == start.isoformat()
    assert result.json()['result']['trades'][0]['date'] != start.isoformat()


@pytest.mark.parametrize('strategy', [TREND, BREAKOUT, MOMENTUM])
def test_persistent_trend_has_no_age_exit_and_rule_failure_exits(client, market_clock, strategy):
    start, end = seed_pattern(market_clock, strategy)
    with get_session_factory()() as db:
        bars = db.query(DailyPrice).order_by(DailyPrice.trade_date).all()
        # Momentum must see the change only 21 sessions after it happened.
        index = -23 if strategy == MOMENTUM else -2
        bar = bars[index]
        bar.open_price = bar.close_price = 50
        bar.low_price, bar.high_price = 49, 51
        start = bars[252].trade_date
        db.commit()
    market_clock['now'] = datetime.combine(end, time(18), ZoneInfo('Asia/Taipei'))
    result = client.post('/api/v1/backtests/run', json={
        'code': '2330', 'strategy_name': strategy, 'start_date': start.isoformat(),
        'end_date': end.isoformat(), 'initial_cash': 1_000_000,
    })
    assert result.status_code == 201, result.text
    data = result.json()['result']
    assert [trade['side'] for trade in data['trades']] == ['BUY', 'SELL']
    assert data['trades'][1]['date'] == end.isoformat()
    assert data['signals'][-3]['signal'] == 'HOLD'
    assert data['signals'][-3]['snapshot']['thesis_intact'] is True
    assert data['signals'][-2]['snapshot']['thesis_intact'] is False
    assert data['signals'][-2]['snapshot']['exit_rule'] == data['trades'][1]['reason']


def test_expired_data_never_becomes_current_or_fabricated(client, market_clock):
    _, end = seed_pattern(market_clock)
    market_clock['now'] += timedelta(days=12)
    response = client.get('/api/v1/technicals/2330', params={'strategy_name': TREND})
    assert response.status_code == 200
    data = response.json()
    assert data['entry'] is None and data['readiness']['ready'] is False
    assert data['bars'][-1]['trade_date'] == end.isoformat()
    historical = client.get('/api/v1/technicals/2330', params={'strategy_name': TREND, 'end_date': end.isoformat()}).json()
    assert historical['historical'] and historical['holding'] is None
    assert historical['entry'] is not None
    with get_session_factory()() as db:
        db.query(DailyPrice).filter_by(trade_date=end).update({'low_price': None})
        db.commit()
    incomplete = client.get('/api/v1/technicals/2330', params={'strategy_name': TREND, 'end_date': end.isoformat()}).json()
    assert incomplete['entry'] is None
    assert incomplete['bars'][-1]['low_price'] is None


def test_only_active_member_sees_own_holding_and_review_creates_no_signal(client, market_clock):
    start, _ = seed_pattern(market_clock)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    response = client.post('/api/v1/portfolio/bootstrap', json={
        'username': 'researcher', 'email': 'researcher@example.com',
        'initial_cash': 1_000_000, 'available_cash': 845_000,
        'positions': [{'code': '2330', 'quantity': 1000, 'avg_cost': 155, 'market_price': 149}],
    })
    assert response.status_code == 200
    path = f'/api/v1/technicals/2330?strategy_name={TREND}'
    result = client.get(path).json()
    assert result['holding']['quantity'] == 1000
    assert result['holding']['entry_date'] is None
    assert result['entry']['signal'] == 'BUY'
    assert result['holding']['signal'] == 'HOLD'
    assert result['holding']['structure_level'] == result['entry']['trigger']
    assert result['holding_strategy']['source'] == 'plan'
    assert client.get('/api/v1/strategies/signals?scope=personal').json() == []
    assert client.get('/api/v1/portfolio/trades').json() == []
    with second_member(client)[0] as member:
        assert member.get(path + '&user_id=1').json()['holding'] is None
    market_clock['now'] += timedelta(days=2)
    assert client.get(path + f'&end_date={start}').json()['holding'] is None


def test_chart_checks_the_opening_rules_history_separately_from_entry(client, market_clock, quote_source):
    from tests.trading.test_atomic_orders import prepare_buy

    order = prepare_buy(client, market_clock, quote_source)
    opened = client.post('/api/v1/strategies/run', json=order).json()
    assert opened['execution']['status'] == 'APPLIED'
    path = '/api/v1/technicals/2330?strategy_name='
    # The opening rule already has its 200 prices, the new selector needs 253.
    chart = client.get(path + MOMENTUM).json()
    assert chart['readiness']['status'] == 'insufficient_history'
    assert chart['entry'] is None
    assert chart['holding_strategy']['strategy_name'] == TREND
    assert chart['holding']['signal'] == 'HOLD'
    # Short history still allows a 21-session entry preview, but no SMA exit.
    with get_session_factory()() as db:
        dates = db.query(DailyPrice.trade_date).order_by(DailyPrice.trade_date).all()
        db.query(DailyPrice).filter(DailyPrice.trade_date < dates[-21][0]).delete()
        db.commit()
    chart = client.get(path + BREAKOUT).json()
    assert chart['entry'] and chart['readiness']['ready']
    assert chart['holding_strategy']['strategy_name'] == TREND
    assert chart['holding']['signal'] == 'BLOCKED'
    assert '200' in chart['holding']['reason']
    assert len(client.get('/api/v1/portfolio/trades').json()) == 1


@pytest.mark.parametrize('gap', ['missing', 'invalid'])
def test_old_gap_during_holding_blocks_assessment_until_repaired(client, market_clock, quote_source, gap):
    seed_pattern(market_clock)
    with get_session_factory()() as db:
        bars = db.query(DailyPrice).order_by(DailyPrice.trade_date).all()
        first, through = bars[201].trade_date, bars[-1].trade_date
        damaged_day = bars[220].trade_date
    market_clock['now'] = datetime.combine(first, time(10), ZoneInfo('Asia/Taipei'))
    quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
    quote_source['payload']['realtime']['latest_trade_price'] = '95.5'
    payload = {'scope': 'personal', 'code': '2330', 'strategy_name': TREND, 'execute_trade': True}
    buy = client.post('/api/v1/strategies/run', json=payload)
    assert buy.status_code == 200, buy.text
    assert buy.json()['execution']['status'] == 'APPLIED', buy.text
    market_clock['now'] = datetime.combine(through, time(18), ZoneInfo('Asia/Taipei'))
    path = f'/api/v1/technicals/2330?strategy_name={TREND}'
    original = client.get(path).json()['holding']
    assert original['signal'] == 'HOLD'
    with get_session_factory()() as db:
        bar = db.query(DailyPrice).filter_by(trade_date=damaged_day).one()
        saved = {col.name: getattr(bar, col.name) for col in DailyPrice.__table__.columns}
        if gap == 'missing':
            db.delete(bar)
        else:
            bar.high_price = None
        db.commit()
    blocked = client.post('/api/v1/strategies/run', json={**payload, 'execute_trade': False})
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()['signal'] == 'BLOCKED'
    assert not client.get(path).json()['readiness']['ready']
    with get_session_factory()() as db:
        db.merge(DailyPrice(**saved))
        db.commit()
    restored = client.get(path).json()['holding']
    assert restored['signal'] == 'HOLD'
    assert restored['structure_level'] == original['structure_level']
