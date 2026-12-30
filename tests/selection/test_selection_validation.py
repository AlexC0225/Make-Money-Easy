"""Replay using the actual five-route screen on synthetic daily observations."""
from datetime import date, timedelta
import json
from types import SimpleNamespace

import pytest

from backend.services.selection import selection_validation as validation
from backend.services.selection.selection_rules import ROUTES
from backend.services.research.validation_market import ValidationBar


@pytest.fixture(autouse=True)
def costs(monkeypatch):
    settings = SimpleNamespace(default_fee_rate=0.001425, default_tax_rate=0.003)
    monkeypatch.setattr(validation, 'get_settings', lambda: settings)


class Market:
    def __init__(self, sessions=120, size=3):
        self.codes = [str(1100 + i) for i in range(size)]
        self.calendar = [date(2025, 1, 1) + timedelta(days=i) for i in range(64 + sessions)]
        self.dates = self.calendar[64:]
        self.bars = {
            day: {c: ValidationBar(day, 100, 100, 100, 100, 2_000_000, 200_000_000, None)
                  for c in self.codes} for day in self.calendar
        }
        self.signals = {}
        self.late = set()

    def eligible(self, day):
        i = self.calendar.index(day)
        window = self.calendar[i - 64:i + 1]
        return {c: dict(name=c, industry='上市', bars=[self.bars[d][c] for d in window])
                for c in self.codes if all(c in self.bars[d] for d in window)}

    def reports(self, day):
        index = self.dates.index(day)
        stamp = day + timedelta(days=int(index in self.late))
        tags = dict(published=day.isoformat(), fetched_at=f'{stamp}T18:00:00+08:00')
        return {
            'revenue': {c: dict(tags, yoy=.25, mom=.06) for c in self.signals.get(index, [])},
            'income': {c: dict(tags, revenue=100, operating_income=10) for c in self.codes},
        }


def test_chronological_windows_do_not_cross_the_split_or_use_future_reports():
    market = Market()
    market.signals = {i: market.codes for i in range(120)}
    market.late = {80}
    result = validation.replay(market)
    json.dumps(result, allow_nan=False)
    inside, outside = result['in_sample'], result['out_of_sample']
    assert inside['end'] == market.dates[79].isoformat()
    assert outside['start'] == market.dates[80].isoformat()
    assert outside['end'] == market.dates[-1].isoformat()
    assert inside['sessions'] == 80 and outside['sessions'] == 40
    for h in (5, 20):
        first = inside['routes']['growth'][str(h)]
        second = outside['routes']['growth'][str(h)]
        assert first['count'] == (80 - h) * 3
        assert first['pending'] == second['pending'] == h * 3
        assert second['count'] == (39 - h) * 3
        assert second['days'] == second['evaluated_days'] == 39 - h
        assert second['non_overlapping_windows'] == (39 - h + h - 1) // h
        assert second['sufficient']
        assert second['excess'] == pytest.approx(0)
        assert second['mean'] < 0 and second['win_rate'] == 0
        for route in set(ROUTES) - {'growth'}:
            other = outside['routes'][route][str(h)]
            assert other['count'] == 0 and other['mean'] is None and not other['sufficient']


def test_next_open_to_hth_close_with_slippage_whole_shares_fees_and_tax():
    market = Market(size=2)
    first = market.codes[0]
    market.signals[80] = [first]
    entry = market.bars[market.dates[81]][first]
    entry.open_price = entry.high_price = 125
    exit5 = market.bars[market.dates[85]][first]
    exit5.close_price = exit5.high_price = 150
    exit20 = market.bars[market.dates[100]][first]
    exit20.close_price = exit20.low_price = 70
    result = validation.replay(market)
    costs = result['costs']
    assert costs['minimum_fee'] == 1 and costs['slippage_bps'] == 10
    assert costs['capital'] == 100_000
    # 799 shares at 125.125 plus fees exceed the budget. Hold the cash remainder.
    paid = 798 * 125.125 + 142
    gain = (798 * 149.85 - 170 - 358 - paid) / 100_000
    loss = (798 * 69.93 - 79 - 167 - paid) / 100_000
    flat = (997 * 99.9 - 141 - 298 - (997 * 100.1 + 142)) / 100_000
    samples = result['out_of_sample']['routes']['growth']
    for sample, expected in [(samples['5'], gain), (samples['20'], loss)]:
        assert sample['mean'] == sample['median'] == sample['worst'] == pytest.approx(expected)
        assert sample['win_rate'] == int(expected > 0)
        assert sample['benchmark'] == pytest.approx((expected + flat) / 2)
        assert sample['excess'] == pytest.approx((expected - flat) / 2)
        assert sample['count'] == 1 and sample['days'] == 1 and not sample['sufficient']


def test_benchmark_is_paired_to_each_signal_and_excludes_unrelated_sessions():
    market = Market()
    a, b, c = market.codes
    market.signals = {80: [a, b], 81: [a]}
    bar = market.bars[market.dates[85]][c]
    bar.close_price = bar.high_price = 125
    result = validation.replay(market)['out_of_sample']['routes']['growth']['5']
    flat = result['mean']
    jump = (997 * 124.875 - 177 - 373 - (997 * 100.1 + 142)) / 100_000
    assert result['count'] == 3 and result['days'] == 2
    assert result['benchmark'] == pytest.approx((7 * flat + 2 * jump) / 9)
    assert result['excess'] == pytest.approx(2 * (flat - jump) / 9)


def test_cost_configuration_preserves_minimum_commissions(monkeypatch):
    monkeypatch.setattr(validation, 'get_settings', lambda: SimpleNamespace(default_fee_rate=0, default_tax_rate=0))
    market = Market(sessions=18)
    market.signals[12] = market.codes
    sample = validation.replay(market)['out_of_sample']['routes']['growth']['5']
    assert sample['mean'] == pytest.approx((998 * (99.9 - 100.1) - 2) / 100_000)


def test_missing_entries_exits_and_unaffordable_shares_are_not_imputed():
    market = Market()
    a, b, c = market.codes
    market.signals[80] = market.codes
    del market.bars[market.dates[81]][a]
    del market.bars[market.dates[85]][b]
    entry = market.bars[market.dates[81]][c]
    entry.open_price = entry.high_price = 100_000
    results = validation.replay(market)['out_of_sample']['routes']['growth']
    five, twenty = results['5'], results['20']
    assert five['count'] == 0 and five['missing'] == 3 and five['pending'] == 0
    assert five['mean'] is five['benchmark'] is five['excess'] is None
    assert five['coverage'] == five['benchmark_coverage'] == 0
    assert twenty['count'] == 1 and twenty['missing'] == 2
    assert twenty['coverage'] == twenty['benchmark_coverage'] == pytest.approx(1 / 3)
    assert not five['sufficient'] and not twenty['sufficient']


def test_screen_keeps_top_twenty_and_requires_distinct_dates_and_pool_coverage():
    market = Market(size=30)
    market.signals = {80: market.codes, 81: market.codes}
    sample = validation.replay(market)['out_of_sample']['routes']['growth']['5']
    assert sample['count'] == 40 and sample['days'] == 2
    assert not sample['sufficient']
    market.signals = {i: market.codes for i in range(80, 90)}
    for i in range(90, 95):
        for code in market.codes[-9:]:
            del market.bars[market.dates[i]][code]
    sample = validation.replay(market)['out_of_sample']['routes']['growth']['5']
    assert sample['count'] == 200 and sample['coverage'] == 1
    assert sample['benchmark_coverage'] == pytest.approx(.85)
    assert not sample['sufficient']


def test_short_history_has_explicit_pending_counts_and_no_invented_performance():
    market = Market(sessions=1)
    market.signals[0] = market.codes
    result = validation.replay(market)
    assert result['in_sample']['start'] is result['in_sample']['end'] is None
    sample = result['out_of_sample']['routes']['growth']['5']
    assert sample['pending'] == 3 and sample['count'] == sample['missing'] == 0
    assert sample['mean'] is sample['coverage'] is sample['benchmark_coverage'] is None
    assert not sample['sufficient']
