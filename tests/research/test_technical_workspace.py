from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from backend.api.deps import get_twstock_client
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_member_portfolio import second_member
from tests.market.test_quote_freshness import quote_source
from tests.market.test_stocks import FakeTwStockClient


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)

TREND = 'tw_trend_strength_long'
BREAKOUT = 'tw_base_breakout_long'
PULLBACK = 'tw_trend_pullback_long'


def seed_pattern(clock, strategy=TREND):
    """The third-last session is the signal. Two more sessions exercise next-open fills."""
    seed_rsi_entry_history()
    with get_session_factory()() as db:
        bars = db.query(DailyPrice).order_by(DailyPrice.trade_date).all()
        for i, bar in enumerate(bars):
            close = 50 + i * .5
            bar.volume = 2_000_000
            if strategy == BREAKOUT and 178 <= i < 198:
                close = 140 + i % 2
            if strategy == PULLBACK and i == 197:
                close = 144
                bar.volume = 1_200_000
            if i == 198:
                bar.volume = 4_000_000
            bar.open_price = bar.close_price = close
            bar.low_price, bar.high_price = close - 1, close + 1
            bar.turnover = close * bar.volume
        start, end = bars[-3].trade_date, bars[-1].trade_date
        clock['now'] = datetime.combine(start, time(18), ZoneInfo('Asia/Taipei'))
        db.commit()
    return start, end


@pytest.mark.parametrize('strategy,rank_keys', [
    (TREND, {'return20', 'relative_volume'}),
    (BREAKOUT, {'base_width', 'relative_volume', 'breakout'}),
    (PULLBACK, {'pullback_distance', 'pullback_volume', 'reclaim'}),
])
def test_same_pattern_explains_candidates_chart_and_next_open_backtest(client, market_clock, strategy, rank_keys):
    start, end = seed_pattern(market_clock, strategy)
    catalog = client.get('/api/v1/strategies/catalog').json()
    assert any(row['name'] == strategy and '研究中' in row['title'] for row in catalog)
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
    assert analysis['bars'][-1]['volume_ma20'] == pytest.approx(
        2_060_000 if strategy == PULLBACK else 2_100_000)
    assert 0 < analysis['entry']['protective_stop'] < 149
    assert analysis['entry']['structure_level'] < 149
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


@pytest.mark.parametrize('strategy', [TREND, BREAKOUT, PULLBACK])
def test_persistent_trend_has_no_age_exit_and_structural_failure_exits(client, market_clock, strategy):
    start, end = seed_pattern(market_clock, strategy)
    with get_session_factory()() as db:
        bars = db.query(DailyPrice).order_by(DailyPrice.trade_date).all()
        for i, bar in enumerate(bars):
            close = 100 + i * .5
            if i == 145:
                close = 173.25
            if i == 199:
                close = 176
            bar.open_price = bar.close_price = close
            bar.low_price, bar.high_price = close - 1, close + 1
            bar.volume = 4_000_000 if i == 145 else 2_000_000
            if strategy == PULLBACK and i == 144:
                bar.open_price = bar.close_price = 167
                bar.low_price, bar.high_price = 166, 168
                bar.volume = 1_200_000
        start = bars[145].trade_date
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
    active = [row['snapshot'] for row in data['signals'][1:-1]]
    stops = [row['protective_stop'] for row in active]
    assert stops == sorted(stops)
    assert active[-1]['atr14'] > active[0]['atr14']
    assert {row['protection_atr'] for row in active} == {data['signals'][0]['snapshot']['atr14']}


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
    assert result['holding']['signal'] == 'BLOCKED'
    assert result['holding']['protective_stop'] is None
    assert '進場日' in result['holding']['reason']
    assert client.get('/api/v1/strategies/signals?scope=personal').json() == []
    assert client.get('/api/v1/portfolio/trades').json() == []
    with second_member(client)[0] as member:
        assert member.get(path + '&user_id=1').json()['holding'] is None
    market_clock['now'] += timedelta(days=2)
    assert client.get(path + f'&end_date={start}').json()['holding'] is None


@pytest.mark.parametrize('gap', ['missing', 'invalid'])
def test_old_gap_during_holding_blocks_assessment_until_repaired(client, market_clock, quote_source, gap):
    seed_pattern(market_clock)
    with get_session_factory()() as db:
        bars = db.query(DailyPrice).order_by(DailyPrice.trade_date).all()
        first, through = bars[91].trade_date, bars[-1].trade_date
        damaged_day = bars[104].trade_date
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
    assert client.get(path).json()['holding']['signal'] == 'BLOCKED'
    with get_session_factory()() as db:
        db.merge(DailyPrice(**saved))
        db.commit()
    restored = client.get(path).json()['holding']
    assert restored['signal'] == 'HOLD'
    assert restored['protective_stop'] == original['protective_stop']
