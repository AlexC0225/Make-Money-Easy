from datetime import datetime, timedelta, timezone

import pytest
import requests

from backend.services.evidence import listed_revenue as revenue


def _batch(period='11511', published='1151217', size=1000):
    return [{'資料年月': period, '出表日期': published, '公司代號': str(1000 + n),
             '公司名稱': f'測試 {n}', '產業別': '電子工業',
             '營業收入-當月營收': '110', '營業收入-去年當月營收': '100', '營業收入-上月營收': '125',
             '營業收入-上月比較增減(%)': '99', '營業收入-去年同月增減(%)': '-99'} for n in range(size)]


@pytest.fixture
def source(monkeypatch):
    state = dict(now=datetime(2026, 12, 30, 1, tzinfo=timezone.utc),
                 ticks=100, payload=_batch(), calls=0, offline=False)

    class Response:
        def raise_for_status(self):
            if state['offline']:
                raise requests.HTTPError('503')

        def json(self):
            return state['payload']

    def fetch(url, **kwargs):
        assert url == 'https://openapi.twse.com.tw/v1/opendata/t187ap05_L'
        assert kwargs.get('timeout') and not kwargs.get('params')
        state['calls'] += 1
        return Response()

    monkeypatch.setattr(revenue, '_cache', None)
    monkeypatch.setattr(revenue, 'monotonic', lambda: state['ticks'])
    monkeypatch.setattr(revenue, '_utc_now', lambda: state['now'])
    monkeypatch.setattr(revenue.requests, 'get', fetch)
    return state


def test_growth_recomputed_from_amounts_and_mutation_does_not_change_cache(source):
    source['payload'][1].update({'營業收入-去年當月營收': '-100', '營業收入-上月營收': '0'})
    source['payload'][2].update({'營業收入-去年當月營收': None, '營業收入-上月營收': '--'})
    source['payload'][3]['營業收入-當月營收'] = '-25'
    report = revenue.listed_revenues()
    assert report['period'] == '2026-11' and report['published'] == '2026-12-17'
    assert report['stale'] is False and report['fetched_at'] == source['now'].isoformat()
    assert report['source'] == revenue.SOURCE
    rows = report['rows']
    assert rows[0] == dict(symbol='1000', name='測試 0', industry='電子工業', revenue=110,
                           prior_year_revenue=100, prior_month_revenue=125, mom=-.12, yoy=.1)
    assert rows[1]['yoy'] is rows[1]['mom'] is rows[2]['yoy'] is rows[2]['mom'] is None
    assert rows[3]['yoy'] == -1.25
    rows[0]['revenue'] = 0
    assert revenue.listed_revenues()['rows'][0]['revenue'] == 110 and source['calls'] == 1


def test_taipei_month_boundary_and_partial_new_period_never_mix_reports(source):
    source['now'] = datetime(2026, 12, 31, 15, 59, tzinfo=timezone.utc)
    assert revenue.listed_revenues()['stale'] is False
    source['now'] += timedelta(minutes=1)
    assert revenue.listed_revenues()['stale'] is True
    assert source['calls'] == 2
    source['now'] += timedelta(days=12)
    source['payload'] += _batch('11512', '1160112', 10)
    result = revenue.listed_revenues()
    assert result['period'] == '2026-11' and result['stale'] and len(result['rows']) == 1000
    source['now'] += timedelta(days=1)
    source['payload'] += _batch('11512', '1160114')
    result = revenue.listed_revenues()
    assert result['period'] == '2026-12' and not result['stale']
    assert result['published'] == '2027-01-14' and len(result['rows']) == 1000


def test_old_report_hidden_after_grace_period(source):
    source['now'] = datetime(2027, 1, 20, 16, tzinfo=timezone.utc)
    with pytest.raises(revenue.RevenueUnavailable):
        revenue.listed_revenues()


@pytest.mark.parametrize('invalid', [
    [], {}, [None], _batch(size=2), _batch('11510', '1151117', 1),
    {'營業收入-當月營收': 'NaN'}, {'公司名稱': ''}, {'公司代號': '1001'}, {'資料年月': '11513'},
])
def test_invalid_payload_does_not_create_a_partial_report(source, invalid):
    if isinstance(invalid, dict) and invalid:
        source['payload'][0].update(invalid)
    else:
        source['payload'] = invalid
    with pytest.raises(revenue.RevenueUnavailable):
        revenue.listed_revenues()


@pytest.mark.parametrize('period,published', [('11511', '1151231'), ('11511', '1151130'),
                                             ('11512', '1151230'), ('11510', '1151117')])
def test_rejects_stale_future_and_unfinished_reports(source, period, published):
    source['payload'] = _batch(period, published)
    with pytest.raises(revenue.RevenueUnavailable):
        revenue.listed_revenues()


def test_expired_report_not_reused_during_outage(source):
    revenue.listed_revenues()
    source.update(offline=True, ticks=source['ticks'] + revenue._CACHE_SECONDS)
    for _ in range(2):
        with pytest.raises(revenue.RevenueUnavailable):
            revenue.listed_revenues()
    assert source['calls'] == 2
    source.update(offline=False, ticks=source['ticks'] + revenue._RETRY_SECONDS)
    assert revenue.listed_revenues()['period'] == '2026-11'
    assert source['calls'] == 3
