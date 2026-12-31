from copy import deepcopy
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from backend.services.selection.selection_rules import ROUTES, screen
from backend.strategies.classic import STRATEGIES, assessment


DAY = date(2026, 12, 30)
TREND = 'sma200_trend'
BREAKOUT = 'donchian_20_10'
MOMENTUM = 'momentum_12_1'


def stock(close=100, volume=1000, industry=None, base=100):
    # The preceding range and volume are independent of the signal day's bar.
    bars = [
        SimpleNamespace(trade_date=DAY - timedelta(days=i), close_price=base, open_price=base,
                        high_price=base + 1, low_price=base - 1, volume=1000, turnover=150_000_000)
        for i in reversed(range(253))
    ]
    bars[-1].close_price = close
    bars[-1].high_price = max(base + 1, close + 1)
    bars[-1].low_price = min(base - 1, close - 1)
    bars[-1].volume = volume
    return dict(name='測試', industry=industry, bars=bars)


def test_exact_contract_overlapping_strategies_and_totals():
    stocks = {'1001': stock(112, 1800, '電子'), '1002': stock(109, industry='電子'),
              '1003': stock(108, industry='電子'), **{str(i): stock() for i in range(2001, 2005)}}
    stocks['1001']['bars'][-22].close_price = 101
    before = deepcopy(stocks)
    results = screen(stocks, DAY)
    assert stocks == before
    assert ROUTES == {TREND: '200 日均線趨勢', BREAKOUT: '唐奇安通道突破（20／10 日）', MOMENTUM: '12−1 個月動能'}
    assert results.keys() == ROUTES.keys()
    for result in results.values():
        assert result['pool'] == stocks.keys()
        assert result['evaluated'] == result['qualified'] + sum(result['excluded'].values()) == len(stocks)
        assert result['rows'][0]['code'] == '1001'
        for row in result['rows']:
            assert set(row) == {'code', 'score', 'reasons', 'risks', 'assessment'}
            assert row['reasons'] and row['risks']
            assert row['assessment']['signal'] == 'BUY'
            assert row['score'] > 0
    assert results[TREND]['qualified'] == results[BREAKOUT]['qualified'] == 3
    assert results[MOMENTUM]['qualified'] == 1
    assert results[TREND]['rows'][0]['score'] == pytest.approx((112 / 100.065 - 1) * 100)
    assert results[BREAKOUT]['rows'][0]['score'] == pytest.approx((112 / 101 - 1) * 100)
    assert results[MOMENTUM]['rows'][0]['score'] == 1


def test_empty_or_insufficient_market_and_wrong_dates():
    assert all(result == dict(pool=set(), evaluated=0, qualified=0, excluded={}, rows=[])
               for result in screen({}, DAY).values())
    stocks = {'1001': stock(), '1002': stock()}
    stocks['1001']['bars'] = stocks['1001']['bars'][-20:]
    stocks['1002']['bars'][-1].trade_date = DAY + timedelta(days=1)
    for result in screen(stocks, DAY).values():
        assert not result['evaluated'] and not result['rows']
        assert sum(result['excluded'].values()) == 2


@pytest.mark.parametrize(('name', 'minimum'), [(TREND, 200), (BREAKOUT, 21), (MOMENTUM, 253)])
def test_lookback_includes_signal_day_and_does_not_depend_on_other_strategies(name, minimum):
    sample = stock(110)
    bars = sample['bars'] = sample['bars'][-minimum:]
    assert screen({'a': sample}, DAY)[name]['evaluated'] == 1
    bars.pop(0)
    with pytest.raises(ValueError, match=str(minimum)):
        STRATEGIES[name].evaluate(bars)
    assert screen({'a': sample}, DAY)[name]['evaluated'] == 0


@pytest.mark.parametrize(('name', 'offset', 'field'), [
    (TREND, -200, 'close_price'), (TREND, -1, 'close_price'),
    (MOMENTUM, -22, 'close_price'), (MOMENTUM, -253, 'close_price'),
    (BREAKOUT, -21, 'high_price'), (BREAKOUT, -11, 'low_price'),
])
@pytest.mark.parametrize('invalid', [None, 0, float('inf'), float('nan')])
def test_invalid_inputs_do_not_cancel_other_stocks(name, offset, field, invalid):
    samples = {'a': stock(), 'b': stock()}
    setattr(samples['a']['bars'][offset], field, invalid)
    result = screen(samples, DAY)[name]
    assert result['evaluated'] == 1 and result['pool'] == {'b'}
    assert not result['qualified'] and sum(result['excluded'].values()) == 2


@pytest.mark.parametrize(('today', 'entry', 'holding'), [
    (99, 'HOLD', 'SELL'), (100, 'HOLD', 'SELL'), (101, 'BUY', 'HOLD'), (120, 'BUY', 'HOLD'),
])
def test_trend_uses_200_closes_including_today_and_exits_at_equality(today, entry, holding):
    bars = stock(today)['bars']
    bars[-201].close_price = 50000
    strategy = STRATEGIES[TREND]
    decision = strategy.evaluate(bars)
    assert decision.signal == entry
    assert decision.snapshot['trigger'] == (199 * 100 + today) / 200
    with pytest.raises(ValueError, match='200'):
        strategy.evaluate(bars[-200:-1])
    assert strategy.evaluate(bars[-200:]).signal == entry
    assert strategy.evaluate(bars, {'quantity': 1}).signal == holding
    assert assessment(decision)['holding_signal'] == holding


def test_momentum_return_is_independent_of_today_even_after_a_sharp_fall():
    sample = stock()
    bars = sample['bars']
    bars[-22].close_price = bars[-22].high_price = 110
    strategy = STRATEGIES[MOMENTUM]
    for current in (100, 50):
        bars[-1].close_price = bars[-1].low_price = current
        assert strategy.evaluate(bars).signal == 'BUY'
        assert screen({'2330': sample}, DAY)[MOMENTUM]['rows'][0]['score'] == 10
    bars[-22].close_price = 100
    assert strategy.evaluate(bars, {'quantity': 1}).signal == 'SELL'
    with pytest.raises(ValueError, match='253'):
        strategy.evaluate(bars[1:])


def test_momentum_ignores_recent_month_and_exits_when_earlier_gains_disappear():
    strategy = STRATEGIES[MOMENTUM]
    bars = stock(1)['bars']
    bars[-22].close_price = 102
    assert strategy.evaluate(bars).signal == 'BUY'
    for day in bars[-21:]:
        day.close_price = 900
    current = strategy.evaluate(bars)
    assert current.signal == 'BUY'
    assert current.snapshot['research_evidence']['conditions'][0]['value'] == 102
    bars[-253].close_price = 102
    assert strategy.evaluate(bars).signal == 'HOLD'
    assert strategy.evaluate(bars, {'quantity': 1}).signal == 'SELL'
    exit_check = assessment(strategy.evaluate(bars), currency='USD')['exit_condition']
    assert exit_check['passed'] and exit_check['unit'] == 'USD'
    assert exit_check['value'] == exit_check['threshold'] == 102
    bars[-253].close_price = 103
    assert strategy.evaluate(bars, {'quantity': 1}).signal == 'SELL'


def test_momentum_ranks_large_returns_by_strength_without_clipping():
    stocks = {'2317': stock(), '2330': stock()}
    stocks['2317']['bars'][-253].close_price = 40
    stocks['2330']['bars'][-253].close_price = 25
    rows = screen(stocks, DAY)[MOMENTUM]['rows']
    assert [(row['code'], row['score']) for row in rows] == [('2330', 300), ('2317', 150)]


def test_breakout_requires_strict_crossing_with_exactly_21_bars():
    bars = stock()['bars'][-21:]
    for bar in bars[:-1]:
        bar.high_price, bar.low_price = 100, 90
    bars[-1].high_price, bars[-1].low_price = 110, 80
    strategy = STRATEGIES[BREAKOUT]
    for close, position, expected in ((100, None, 'HOLD'), (101, None, 'BUY'),
                                      (90, {'quantity': 1}, 'HOLD'), (89, {'quantity': 1}, 'SELL')):
        bars[-1].close_price = close
        decision = strategy.evaluate(bars, position)
        assert decision.signal == expected
        assert decision.snapshot['trigger'] == 100
        assert decision.snapshot['structure_level'] == 90
    with pytest.raises(ValueError, match='21'):
        strategy.evaluate(bars[1:])


def test_breakout_both_channels_exclude_signal_day_and_prior_low_outside_window():
    bars = stock(102)['bars']
    bars[-1].high_price = 500
    bars[-1].low_price = bars[-12].low_price = 1
    strategy = STRATEGIES[BREAKOUT]
    entry = strategy.evaluate(bars)
    assert entry.signal == 'BUY'
    assert entry.snapshot['trigger'] == 101
    assert entry.snapshot['structure_level'] == 99
    bars[-1].close_price = 101
    assert strategy.evaluate(bars).signal == 'HOLD'
    bars[-1].close_price = 99
    assert strategy.evaluate(bars, {'quantity': 1}).signal == 'HOLD'
    check = assessment(strategy.evaluate(bars))['exit_condition']
    assert check['comparison'] == '<' and not check['passed'] and check['threshold'] == 99
    bars[-1].close_price = 98
    assert strategy.evaluate(bars, {'quantity': 1}).signal == 'SELL'
    assert assessment(strategy.evaluate(bars))['holding_signal'] == 'SELL'


@pytest.mark.parametrize('strategy', [TREND, BREAKOUT, MOMENTUM])
def test_top_twenty_uses_score_then_code_independent_of_input_order(strategy):
    stocks = {str(i): stock(102, 1600) for i in reversed(range(1000, 1022))}
    stocks['9999'] = stock(120, 3000)
    for code, item in stocks.items():
        item['bars'][-253].close_price = 80 if code == '9999' else 90
    result = screen(stocks, DAY)[strategy]
    assert result['evaluated'] == result['qualified'] == 23
    assert result['excluded'] == {}
    assert [row['code'] for row in result['rows']] == ['9999', *map(str, range(1000, 1019))]
    assert result == screen(dict(reversed(stocks.items())), DAY)[strategy]


@pytest.mark.parametrize('name', [TREND, BREAKOUT, MOMENTUM])
def test_screen_evidence_scores_and_rank_match_the_daily_portfolio_simulation(name):
    from backend.services.research.strategy_validation import DailySelection

    stocks = {'2330': stock(110), '2317': stock(115)}
    strategy = STRATEGIES[name]
    selector = DailySelection(strategy, set(), lambda _: None)
    for code, item in stocks.items():
        bars = item['bars']
        bars[-253].close_price = 90
        bars[-1].valid_days, bars[-1].liquid_days = 253, 20
        selector.evaluate(code, bars, None)
    picks = selector.select(DAY, {}, set())
    rows = screen(stocks, DAY)[name]['rows']
    assert [(r['code'], r['score']) for r in rows] == [
        (r['code'], r['score']) for r in selector.days[0]['selected']]
    assert [r['assessment'] for r in rows] == [assessment(signal) for signal in picks.values()]
