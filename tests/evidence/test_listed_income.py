from datetime import datetime, timedelta, timezone

import pytest
import requests

from backend.services.evidence import listed_income as income


def _batch(stamp='1151230', year='115', quarter='3'):
    return [{'出表日期': stamp, '年度': year, '季別': quarter,
             '公司代號': str(1000 + i), '公司名稱': '範例公司', '營業收入': '800.00',
             '營業毛利（毛損）': '100.04', '營業毛利（毛損）淨額': '300.00',
             '營業利益（損失）': '-40.00'} for i in range(1000)]


@pytest.fixture
def source(monkeypatch):
    state = dict(items=_batch(), now=datetime(2026, 12, 30, 8, tzinfo=timezone.utc),
                 ticks=10, calls=0, offline=False)

    class Report:
        status_code = 200

        def json(self):
            return state['items']

    def get(url, **kwargs):
        assert url == 'https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci'
        assert kwargs == {'timeout': (3, 8), 'allow_redirects': False}
        state['calls'] += 1
        if state['offline']:
            raise requests.Timeout
        return Report()

    monkeypatch.setattr(income.requests, 'get', get)
    monkeypatch.setattr(income, '_cache', None)
    monkeypatch.setattr(income, '_now', lambda: state['now'])
    monkeypatch.setattr(income, 'monotonic', lambda: state['ticks'])
    return state


def test_stable_report_ratios_and_dates_are_separate(source):
    report = income.listed_income()
    assert report['published'] == '2026-12-30'
    assert report['fetched_at'] == source['now'].isoformat() and report['source'] == income.SOURCE
    assert report['period'] == '2026-Q3'
    original = ('範例公司 上市一般業綜合損益表（2026 年度，季別 3）。'
                '此報表比率為毛利率 12.51%、營益率 -5.00%，不能據此判斷單季改善。')
    assert report['rows'][0] == dict(symbol='1000', name='範例公司', text=original,
                                     revenue='800.00', gross_profit='100.04', operating_income='-40.00')
    report['rows'][0]['text'] = '修改'
    assert income.listed_income()['rows'][0]['text'] == original and source['calls'] == 1
    source.update(items=_batch('1151231'), now=source['now'] + timedelta(hours=8))
    second = income.listed_income()
    assert second['published'] == '2026-12-31' and second['rows'][0]['text'] == original
    assert source['calls'] == 2


def test_no_invalid_or_missing_ratio_treated_as_zero(source):
    rows = source['items']
    for row, value in zip(rows, ['0', '-15', None, 'NaN', '--']):
        row['營業收入'] = value
    rows[5].update({'營業毛利（毛損）': '', '營業利益（損失）': '0.00'})
    rows[6].pop('營業利益（損失）')
    rows[7].update({'營業毛利（毛損）': None, '營業利益（損失）': 'Infinity'})
    by_symbol = {row['symbol']: row['text'] for row in income.listed_income()['rows']}
    assert all(str(code) not in by_symbol for code in (1000, 1001, 1002, 1003, 1004, 1007))
    assert '毛利率' not in by_symbol['1005'] and '營益率 0.00%' in by_symbol['1005']
    assert '營益率' not in by_symbol['1006'] and '毛利率 12.51%' in by_symbol['1006']
    first, second = income.listed_income()['rows'][:2]
    assert first['gross_profit'] is None and first['operating_income'] == '0.00'
    assert second['gross_profit'] == '100.04' and second['operating_income'] is None


@pytest.mark.parametrize('invalid', [
    [], {}, _batch()[:12], _batch('1151231'), _batch('1151111'), _batch(year='114'),
    _batch(quarter='4'), _batch(quarter='5'), _batch(quarter='1'),
    {'出表日期': '1151229'}, {'公司代號': '1001'}, {'年度': '114'},
    {'公司名稱': ''}, {'公司代號': 'TEST'}, {'季別': '2'},
])
def test_reject_invalid_stale_partial_or_inconsistent_batch(source, invalid):
    if isinstance(invalid, dict) and invalid:
        source['items'][0].update(invalid)
    else:
        source['items'] = invalid
    with pytest.raises(income.IncomeUnavailable):
        income.listed_income()


def test_expired_cache_does_not_mask_outage_and_backoff(source):
    income.listed_income()
    source.update(ticks=source['ticks'] + 900, offline=True)
    for _ in range(2):
        with pytest.raises(income.IncomeUnavailable):
            income.listed_income()
    assert source['calls'] == 2
    source.update(ticks=source['ticks'] + 30, offline=False)
    assert income.listed_income()['rows'] and source['calls'] == 3
