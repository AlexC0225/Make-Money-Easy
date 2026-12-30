from copy import deepcopy
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from backend.services.selection.selection_rules import ROUTES, screen


DAY = date(2026, 12, 30)
META = dict(published='2026-12-30', fetched_at='2026-12-30T14:00:00+00:00')


def stock(close=100, volume=1000, industry=None, base=100):
    # The preceding range and volume are independent of the signal day's bar.
    bars = [
        SimpleNamespace(trade_date=DAY - timedelta(days=i), close_price=base, open_price=base,
                        high_price=base + 1, low_price=base - 1, volume=1000, turnover=150_000_000)
        for i in reversed(range(65))
    ]
    bars[-1].close_price = close
    bars[-1].high_price = max(base + 1, close + 1)
    bars[-1].low_price = min(base - 1, close - 1)
    bars[-1].volume = volume
    return dict(name='測試', industry=industry, bars=bars)


def reports():
    return dict(
        revenue={'1001': dict(META, period='2026-11', revenue=115, yoy=.15, mom=.20)},
        income={'1001': dict(META, period='2026-Q3', revenue='200', gross_profit='120', operating_income='10')},
    )


def announcement(subject='本公司取得重大訂單', at='2026-12-30T18:00:00+08:00', **changes):
    return dict(dict(META, subject=subject, description='詳細內容', announced_at=at), **changes)


def event(*rows):
    return screen({'1001': stock()}, {'disclosures': {'1001': rows}}, DAY)['event']


def test_exact_contract_overlapping_routes_and_totals():
    stocks = {'1001': stock(112, 1800, '電子'), '1002': stock(109, industry='電子'),
              '1003': stock(108, industry='電子'), **{str(i): stock() for i in range(2001, 2005)}}
    facts = reports()
    facts['disclosures'] = {'1001': [announcement()]}
    before = deepcopy((stocks, facts))
    results = screen(stocks, facts, DAY)
    assert (stocks, facts) == before
    assert ROUTES == {'growth': '基本面成長', 'industry': '產業趨勢', 'event': '事件驅動',
                      'momentum': '動能交易', 'pattern': '技術型態'}
    assert results.keys() == ROUTES.keys()
    for result in results.values():
        assert set(result) == {'evaluated', 'excluded', 'qualified', 'rows'}
        assert result['qualified'] + sum(result['excluded'].values()) == len(stocks)
        assert result['rows'][0]['code'] == '1001'
        for row in result['rows']:
            assert set(row) == {'code', 'score', 'reasons', 'risks'}
            assert row['reasons'] and row['risks']
            assert 0 <= row['score'] <= 100
    assert results['industry']['evaluated'] == 3
    assert results['industry']['qualified'] == 2
    assert results['growth']['evaluated'] == results['event']['evaluated'] == 1
    assert results['growth']['rows'][0]['score'] == 40
    assert results['industry']['rows'][0]['score'] == 61.5
    assert results['momentum']['rows'][0]['score'] == 54
    assert results['event']['rows'][0]['score'] == 94


def test_empty_or_insufficient_market_and_missing_reports():
    assert all(result == dict(evaluated=0, qualified=0, excluded={}, rows=[])
               for result in screen({}, {}, DAY).values())
    stocks = {'1001': stock(), '1002': stock()}
    stocks['1001']['bars'].pop(0)
    stocks['1002']['bars'][-1].trade_date = DAY + timedelta(days=1)
    for result in screen(stocks, reports(), DAY).values():
        assert not result['evaluated'] and not result['rows']
        assert sum(result['excluded'].values()) == 2
    results = screen({'1001': stock()}, {}, DAY)
    for route in ('growth', 'industry', 'event'):
        assert results[route]['evaluated'] == 0
    assert results['momentum']['evaluated'] == results['pattern']['evaluated'] == 1


@pytest.mark.parametrize(('target', 'changes', 'evaluated'), [
    ('revenue', {'yoy': .149}, 1),
    ('revenue', {'mom': 0}, 1),
    ('income', {'operating_income': '-1'}, 1),
    ('income', {'operating_income': None, 'gross_profit': '39'}, 1),
    ('income', {'operating_income': 'NaN'}, 0),
    ('income', {'operating_income': None, 'gross_profit': None}, 0),
    ('income', {'revenue': '0'}, 0),
    ('revenue', {'yoy': None}, 0),
    ('revenue', {'symbol': '1002'}, 0),
    ('revenue', {'published': '2026-12-31'}, 0),
    ('income', {'fetched_at': '2026-12-30T16:00:00+00:00'}, 0),
    ('income', {'fetched_at': '2026-12-30T14:00:00'}, 0),
])
def test_growth_distinguishes_missing_or_future_data_from_failed_checks(target, changes, evaluated):
    facts = reports()
    facts[target]['1001'].update(changes)
    result = screen({'1001': stock()}, facts, DAY)['growth']
    assert result['evaluated'] == evaluated
    assert not result['rows']


def test_growth_allows_gross_margin_only_when_operating_income_unavailable():
    facts = reports()
    facts['income']['1001'].update(operating_income=None, gross_profit='40')
    result = screen({'1001': stock()}, facts, DAY)['growth']
    assert '毛利率 20.00%' in result['rows'][0]['reasons'][1]
    assert '缺營業利益' in result['rows'][0]['risks'][0]


def test_industry_needs_peers_positive_relative_return_and_breadth():
    stocks = {str(i): stock() for i in range(6)}
    stocks['a'] = stock(120, industry='電子')
    stocks['b'] = stock(110, industry='電子')
    assert screen(stocks, {}, DAY)['industry']['evaluated'] == 0
    stocks['c'] = stock(101, industry='電子')
    stocks['d'] = stock(101, industry='電子')
    # Prices rose from 20 sessions ago, but only two of four trade above MA20.
    for code in ('c', 'd'):
        for bar in stocks[code]['bars'][-20:-1]:
            bar.close_price = bar.high_price = 102
    result = screen(stocks, {}, DAY)['industry']
    assert result['evaluated'] == 4 and not result['qualified']
    assert result['excluded']['產業站上 20 日線比率未達 60%'] == 4
    for i in range(6):
        stocks[str(i)] = stock(115)
    result = screen(stocks, {}, DAY)['industry']
    assert not result['qualified']
    assert any('領先不足' in key for key in result['excluded'])


def test_momentum_relative_strength_and_volume_thresholds():
    stocks = {'a': stock(105, 1200), 'b': stock(102), 'c': stock(102)}
    assert screen(stocks, {}, DAY)['momentum']['qualified'] == 1
    stocks['a'] = stock(105, 1199)
    assert screen(stocks, {}, DAY)['momentum']['qualified'] == 0
    stocks['a'] = stock(105, 1200)
    stocks['b'] = stock(103)
    assert screen(stocks, {}, DAY)['momentum']['qualified'] == 0


def test_pattern_requires_close_above_previous_high_and_narrow_range():
    stocks = {'a': stock(102, 1500), 'b': stock(101, 1500), 'c': stock(102, 1499), 'd': stock(102, 2000)}
    stocks['d']['bars'][-21].low_price = 80
    result = screen(stocks, {}, DAY)['pattern']
    assert [row['code'] for row in result['rows']] == ['a']
    assert result['rows'][0]['score'] == 55.21
    assert '101' in result['rows'][0]['risks'][0]


@pytest.mark.parametrize('subject', ['董事會決議', '預計正式量產', '尚未取得重大訂單', '本公司並非得標廠商',
                                      '澄清媒體報導本公司得標重大標案', '取得藥品許可證申請資格'])
def test_event_cannot_be_inferred_from_description_or_tentative_subject(subject):
    result = event(announcement(subject, description='去年本公司正式量產'))
    assert result['evaluated'] == 1 and not result['qualified']


@pytest.mark.parametrize('subject', ['公告本公司得標重大工程', '本公司取得新藥藥品許可證',
                                      '本公司新產品正式量產', '本公司上修全年財務預測'])
def test_event_accepts_only_explicit_catalysts_in_published_subject(subject):
    row = event(announcement(subject))['rows'][0]
    assert subject in row['reasons']
    assert '2026-12-30 18:00:00' in row['reasons'][0]


def test_event_checks_announcement_publication_and_collection_time_independently():
    assert event(announcement(at='2026-12-23T16:00:00+00:00'))['qualified'] == 1
    for invalid in [
        announcement(at='2026-12-23T15:59:59+00:00'),
        announcement(at='2026-12-30T14:00:01+00:00'),
        announcement(at='2026-12-30'),
        announcement(published='2026-12-29'),
        announcement(fetched_at='2026-12-30T16:00:00+00:00'),
    ]:
        assert event(invalid)['evaluated'] == 0


def test_event_reverse_evidence_veto_and_latest_only():
    earlier = announcement(at='2026-12-29T10:00:00+08:00')
    later = announcement('公告本公司得標重大標案')
    assert event(later, earlier)['rows'][0]['reasons'][1] == later['subject']
    assert event(earlier, announcement('終止重大合約'))['qualified'] == 0
    assert event(announcement(description='本公司尚未簽訂合約'))['qualified'] == 0
    assert event(announcement(description='本公司未取得訂單'))['qualified'] == 0
    assert event(earlier, announcement('終止重大合約', fetched_at='2026-12-31T00:00:00+08:00'))['qualified'] == 1


def test_top_twenty_uses_score_then_code_independent_of_input_order():
    stocks = {str(i): stock(102, 1600) for i in reversed(range(1000, 1022))}
    stocks['9999'] = stock(120, 3000)
    result = screen(stocks, {}, DAY)['pattern']
    assert result['evaluated'] == result['qualified'] == 23
    assert result['excluded'] == {}
    assert [row['code'] for row in result['rows']] == ['9999', *map(str, range(1000, 1019))]
    assert result == screen(dict(reversed(stocks.items())), {}, DAY)['pattern']
