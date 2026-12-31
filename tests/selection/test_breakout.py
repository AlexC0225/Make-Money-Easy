"""A stored idea and a historical replay must agree on the exact entry and exit rules."""
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from backend.services.market.us_daily import Bar
from backend.services.research.validation_market import ValidationBar
from backend.services.selection.breakout import signal, simulate
from backend.services.selection.opportunity_signals import research_candidate

COSTS = SimpleNamespace(default_fee_rate=.001425, default_tax_rate=.003)
DAYS = [d for i in range(100) if (d := date(2026, 1, 5) + timedelta(days=i)).weekday() < 5]


def candle(i, opening=90, close=96, low=88, high=98, volume=1000):
    return ValidationBar(DAYS[i], opening, high, low, close, volume, 200_000_000, 'tradable')


def setup(volume=1500):
    return [candle(i) for i in range(20)] + [candle(20, 95, 100, 94, 104, volume)]


def run(bars, capital=100_000, **kwargs):
    return simulate('2330', DAYS[:len(bars)], bars, capital, COSTS, **kwargs)


@pytest.mark.parametrize('ratio,opening,expected', [
    (1.2, 100, None), (1.499, 100, None), (1.5, 98, 'skipped'), (1.5, 98.1, 'open'),
    (2, 102, 'skipped'), (2, 101, 'open'), (2, 100, 'open'),
])
def test_opening_band_and_volume_match_today_and_forward(ratio, opening, expected):
    bars = setup(round(ratio * 1000))
    idea = research_candidate('2330', '測試', 'TSEC', bars, [], 'source', DAYS[20])
    assert bool(idea['scenario']) == bool(expected)
    pending = run(bars)
    bars.append(candle(21, opening, 101, 97, 104))
    report = run(bars)
    assert report == run(bars, first_only=True)
    assert report['signal_count'] == int(bool(expected))
    if expected:
        assert pending['trades'][0]['status'] == 'pending'
        item, = report['trades']
        assert item['status'] == expected
        assert item['ratio'] == ratio
        assert item['floor'] == idea['scenario']['floor'] == 98
        assert item['ceiling'] == idea['scenario']['ceiling'] == 101
        assert item['entry_check_date'] == DAYS[21].isoformat() and item['opening'] == opening
        assert item['signal_date'] == DAYS[20].isoformat()
        assert item['buy_date'] == (DAYS[21].isoformat() if expected == 'open' else None)
    if expected != 'open':
        assert report['equity'] == 100_000
        assert report['fees'] == report['taxes'] == 0


def test_breakout_is_strict_and_us_research_can_still_use_quote_only_bars():
    bars = setup()
    bars[-1].close_price = 98
    assert signal(bars) is None
    bars[-1].close_price = 100
    us = [Bar(b.trade_date, b.open_price, b.high_price, b.low_price, b.close_price, b.volume) for b in bars]
    idea = research_candidate('XZY', 'US example', 'US', us, [], 'test', DAYS[20])
    assert idea['currency'] == 'USD' and idea['scenario']['rule'] == 'donchian_20_10'
    assert idea['scenario']['exit_reference'] == signal(bars)['exit_reference'] == 88
    assert signal(us)['ceiling'] == idea['scenario']['ceiling']


def test_turnover_is_required_to_screen_but_never_to_fill_or_exit():
    bars = setup()
    assert signal(bars[:20]) is None and signal([None, *bars[1:]]) is None
    assert signal([*bars[:-1], replace(bars[-1], high_price=97)]) is None
    for index in (0, 20):
        missing = bars.copy()
        missing[index] = replace(bars[index], turnover=None)
        assert signal(missing) is None
        report = run(missing)
        assert not report['trades'] and report['total_return'] is None
    full = bars + [candle(21, 100, 87, 86, 100), candle(22, 84, 94, 81)]
    assert run(full) == run(bars + [replace(b, turnover=None) for b in full[21:]])


def test_today_close_or_range_cannot_veto_an_already_scheduled_open():
    bars = setup() + [candle(21, 100, 87, 86, 100), candle(22, 84, 94, 81)]
    entry = run(bars[:21] + [replace(bars[21], close_price=None, low_price=None)])
    item, = entry['trades']
    assert item['status'] == 'open' and item['buy_price'] == 100 and item['quantity'] == 99
    assert entry['missing_days'] == entry['unchecked_days'] == 1
    assert entry['equity'] == 100_000 - item['buy_fee']
    sold = run(bars[:22] + [replace(bars[22], high_price=None, close_price=None)])
    assert sold['trades'] == run(bars)['trades']
    assert sold['missing_days'] == 1 and not sold['unchecked_days']


def test_exact_default_cash_costs_and_opening_exit_use_prior_lows_only():
    bars = setup() + [candle(21, 100, 87, 86, 100)]
    pending = run(bars)
    item, = pending['trades']
    assert item['status'] == 'exit_pending'
    assert item['quantity'] == 99 and item['buy_fee'] == 14
    assert item['exit_reference'] == 88 and item['exit_signal_date'] == DAYS[21].isoformat()
    assert pending['equity'] == 100_000 - 9914 + 99 * 87
    assert pending['equity'] == 100_000 + item['pnl'] and not pending['taxes']
    assert pending['win_rate'] is None
    report = run(bars + [candle(22, 84, 94, 81)])
    item, = report['trades']
    assert report['curve'][:-1] == pending['curve']
    assert item['status'] == 'closed' and item['sell_date'] == DAYS[22].isoformat()
    assert item['sell_price'] == 84 and item['sell_fee'] == 11 and item['tax'] == 24
    assert report['fees'] == 25 and report['taxes'] == 24 and report['slippage'] == 0
    assert report['equity'] == 100_000 + item['pnl'] == 98_367
    assert report['total_return'] == pytest.approx(-.01633)
    assert report['max_drawdown'] == pytest.approx(.01633)
    assert report['closed_count'] == 1 and report['win_rate'] == 0
    assert item['return_rate'] == pytest.approx(-1633 / 9914)


def test_missing_sessions_and_unreliable_openings_are_never_carried_forward():
    bars = setup()
    no_history = run([None, *bars[1:]])
    assert no_history['warmup_gaps'] == 1 and not no_history['trades']
    assert no_history['total_return'] is no_history['max_drawdown'] is None
    for missing in [None, candle(21, volume=0), replace(candle(21), trading_status='suspended')]:
        report = run(bars + [missing, candle(22, 99, 98, 97, 104)])
        skipped, = report['trades']
        assert skipped['reason_code'] == 'missing_open' and skipped['buy_date'] is None
        assert report['missing_days'] == 1 and report['equity'] == 100_000

    report = run(bars + [candle(21, 100, 87, 86, 100), None, candle(23, 84, 80, 78)])
    item, = report['trades']
    assert report['curve'][1]['equity'] == report['curve'][2]['equity']
    assert item['status'] == 'open' and item['sell_date'] is None
    assert report['missing_days'] == 1 and report['unchecked_days'] == 2
    assert item['exit_misses'][0]['date'] == DAYS[22].isoformat()


def test_a_late_observation_cannot_backfill_the_exit_but_a_new_signal_can_exit():
    bars = setup() + [candle(21, 100, 87, 86, 100), candle(22, 84, 80, 78), candle(23, 79, 77, 76)]
    report = run(bars, first_only=True, late_exits={DAYS[22]})
    item, = report['trades']
    assert item['status'] == 'closed'
    assert item['exit_misses'][0]['signal_date'] == DAYS[21].isoformat()
    assert item['exit_signal_date'] == DAYS[22].isoformat() and item['sell_price'] == 79


def test_rolling_exit_waits_for_ten_valid_prior_sessions_after_a_gap():
    bars = setup() + [candle(21, 100, 88, 86, 101), None]
    assert run(bars[:-1])['trades'][0]['status'] == 'open'  # Equal to the low, not below it.
    bars.extend(candle(i) for i in range(23, 33))
    prefix = run(bars)
    assert prefix['unchecked_days'] == 11  # Missing close plus ten days with the gap in the window.
    bars.extend([candle(33, 90, 87, 86), candle(34, 90, 94, 88)])
    report = run(bars)
    assert report['curve'][:len(prefix['curve'])] == prefix['curve']
    assert report['unchecked_days'] == 11 and report['closed_count'] == 1
    assert report['trades'][0]['exit_signal_date'] == DAYS[33].isoformat()


def test_no_pyramiding_reentry_only_for_independent_history_and_no_free_capacity():
    bars = setup() + [candle(21, 101, 106, 99, 108, 3000), candle(22, 105, 105, 98, 108)]
    assert run(bars)['signal_count'] == 1  # Another breakout occurred during an open position.
    assert run(bars, capital=100, first_only=True)['trades'][0]['reason_code'] == 'budget'
    bars[1] = None  # Neither signal has clean history now.
    assert run(bars)['signal_count'] == 0
    bars = setup() + [candle(21, 102, 106, 99, 108, 3000), candle(22, 105, 105, 98, 108)]
    assert run(bars, first_only=True)['signal_count'] == 1
    assert [t['status'] for t in run(bars)['trades']] == ['skipped', 'open']


def test_slippage_changes_costs_not_the_price_band_and_volume_only_flags_conflicts():
    bars = setup() + [candle(21, 101, 87, 86, 101), candle(22, 84, 84, 80)]
    base = run(bars)
    stress = run(bars, slippage_bps=30)
    trade, = stress['trades']
    assert trade['buy_price'] > trade['ceiling'] and trade['sell_price'] < 84
    assert stress['slippage'] > 0 and stress['equity'] < base['equity']
    bars[-1].volume = bars[-2].volume = 1
    thin = run(bars)
    assert thin['volume_conflicts'] == 2 and thin['curve'] == base['curve']


def test_calendar_alignment_and_unadjusted_split_are_rejected():
    bars = setup()
    with pytest.raises(ValueError, match='配對'):
        run([bars[1], *bars[1:]])
    with pytest.raises(ValueError, match='20 個'):
        run(bars[:20])
    days = [date(2025, 6, 18) - timedelta(days=20-i) for i in range(21)]
    with pytest.raises(ValueError, match='一拆四'):
        simulate('0050', days, [None] * 21, 100_000, COSTS)
