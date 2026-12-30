from datetime import datetime, timedelta, timezone

import pytest
import requests

from backend.services.evidence import listed_disclosures as feed


NOW = datetime(2026, 12, 30, 12, 30, tzinfo=timezone.utc)


def row(**changes):
    return {'出表日期': '1151230', '發言日期': '1151229', '發言時間': '63812', '公司代號': '1234',
            '公司名稱': '甲公司', '主旨 ': '第一行\r\n第二行', '事實發生日': '1151201',
            '說明': '1. 公告原文\n2. 其他事項', **changes}


@pytest.fixture
def report(monkeypatch):
    class Response:
        status_code = 200
        payload = [row(), row(發言時間=142205, 公司代號='5678')]
        calls = []

        def json(self):
            return self.payload

    response = Response()

    def fetch(url, **kwargs):
        response.calls.append((url, kwargs))
        return response

    monkeypatch.setattr(feed, '_cache', None)
    monkeypatch.setattr(feed, '_now', lambda: NOW)
    monkeypatch.setattr(feed.requests, 'get', fetch)
    return response


def test_public_report_preserves_announcements_and_uses_taipei_time(report):
    result = feed.listed_disclosures()
    assert report.calls == [(feed.SOURCE, dict(timeout=(3, 8), allow_redirects=False))]
    assert result['published'] == '2026-12-30'
    assert result['source'] == 'https://openapi.twse.com.tw/v1/opendata/t187ap04_L'
    assert result['fetched_at'] == NOW.isoformat()
    assert [r['symbol'] for r in result['rows']] == ['5678', '1234']
    assert result['rows'][1] == dict(symbol='1234', name='甲公司', subject='第一行\n第二行',
                                    description='1. 公告原文\n2. 其他事項', announced_at='2026-12-29T06:38:12+08:00')
    result['rows'].clear()
    assert len(feed.listed_disclosures()['rows']) == 2
    assert len(report.calls) == 1


@pytest.mark.parametrize('payload', [
    None, [], {}, [None], [row(出表日期='1151301')], [row(發言日期='1151231')],
    [row(出表日期='1151229', 發言日期='1151230')], [row(出表日期='1151231')],
    [row(發言日期='1151230', 發言時間='203001')], [row(發言時間='240000')],
    [row(發言時間='126060')], [row(發言日期='1151201')], [row(公司代號='BAD')],
    [row(公司名稱=' ')], [row(說明=['錯誤欄位'])], [row(主旨='重複欄位')],
    [row(), row(出表日期='1151229')], [row(**{'主旨 ': None})],
    [{k: v for k, v in row().items() if k != '發言日期'}],
])
def test_reject_invalid_dates_unverified_shape_and_mixed_reports(report, payload):
    report.payload = payload
    with pytest.raises(feed.DisclosureUnavailable):
        feed.listed_disclosures()


def test_does_not_serve_expired_cache_on_failure(report, monkeypatch):
    feed.listed_disclosures()
    monkeypatch.setattr(feed, '_now', lambda: NOW + timedelta(minutes=5))
    report.status_code = 302
    with pytest.raises(feed.DisclosureUnavailable):
        feed.listed_disclosures()
    report.status_code = 200
    assert feed.listed_disclosures()['fetched_at'] == (NOW + timedelta(minutes=5)).isoformat()
    assert len(report.calls) == 3


def test_local_midnight_refreshes_even_when_utc_date_has_not_changed(report, monkeypatch):
    midnight = datetime(2026, 12, 30, 16, tzinfo=timezone.utc)
    monkeypatch.setattr(feed, '_now', lambda: midnight - timedelta(seconds=1))
    feed.listed_disclosures()
    monkeypatch.setattr(feed, '_now', lambda: midnight)
    report.payload = [row(出表日期='1151231', 發言日期='1151231', 發言時間=0)]
    assert feed.listed_disclosures()['rows'][0]['announced_at'] == '2026-12-31T00:00:00+08:00'
    assert len(report.calls) == 2


def test_timeout_does_not_cache_empty_report(report, monkeypatch):
    def timeout(*args, **kwargs):
        raise requests.Timeout

    monkeypatch.setattr(feed.requests, 'get', timeout)
    with pytest.raises(feed.DisclosureUnavailable):
        feed.listed_disclosures()
    assert feed._cache is None
