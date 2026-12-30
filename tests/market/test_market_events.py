from datetime import datetime, timedelta, timezone

import pytest
import requests

from backend.services.evidence import listed_disclosures as feed, research_archive as archive
from backend.services.market import daily_data_readiness


NOW = datetime(2026, 12, 30, 16, 5, tzinfo=timezone.utc)  # December 31 in Taipei


def notice(subject, symbol='2330', stamp='2026-12-30T10:00:00+08:00'):
    return dict(symbol=symbol, name='測試公司', subject=subject, description='存檔原文', announced_at=stamp)


def store(*rows, published='2026-12-30', fetched=NOW - timedelta(hours=2)):
    archive._store('disclosures', dict(source=feed.SOURCE, published=published, fetched_at=fetched.isoformat(),
                                       rows=list(rows)))


@pytest.fixture
def public_report(monkeypatch, tmp_path):
    monkeypatch.setattr(archive, 'ARCHIVE_DIR', tmp_path / 'archive')
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    monkeypatch.setattr(feed, '_now', lambda: NOW)
    monkeypatch.setattr(feed, '_cache', None)
    calls = []

    class Response:
        status_code = 200

        def json(self):
            row = {'出表日期': '1151231', '公司代號': '2330', '公司名稱': '測試公司',
                   '發言日期': '1151230', '發言時間': '100000', '主旨 ': '董事會通過財務報告', '說明': '更新版'}
            return [row, dict(row, 發言日期='1151231', 發言時間='00100', **{'主旨 ': '澄清股利報導'})]

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr(feed.requests, 'get', get)
    return calls


def test_events_combine_revisions_by_company_time_and_subject_without_writing(client, public_report):
    store(notice('已撤回內容'), fetched=NOW - timedelta(hours=3))
    store(notice('董事會通過財務報告'), notice('董事會通過財務報告', '2454'), notice('發言人異動'),
          notice('召開法人\n說明會'), notice('其他事項', stamp='2026-12-25T00:00:00+08:00'),
          notice('超出範圍', stamp='2026-12-24T23:59:59+08:00'))
    store(notice('未來版本'), published='2026-12-31', fetched=NOW + timedelta(seconds=1))
    path = archive.ARCHIVE_DIR / 'disclosures.sqlite3'
    original = path.read_bytes()
    response = client.get('/api/v1/market/events')
    assert response.status_code == 200
    data = response.json()
    assert data['live_available'] and data['archive_available'] and data['warning'] is None
    assert data['start_date'] == '2026-12-25' and data['end_date'] == data['published'] == '2026-12-31'
    assert data['source'] == feed.SOURCE and data['archive_days'] == ['2026-12-30']
    assert len(data['rows']) == 6 and data['rows'][0]['subject'] == '澄清股利報導'
    assert {r['category'] for r in data['rows']} == {'財報與股利', '公司治理', '營運', '澄清與更正', '其他'}
    by_code = {r['symbol']: r for r in data['rows'] if r['subject'] == '董事會通過財務報告'}
    assert by_code['2330']['description'] == '更新版' and by_code['2330']['origin'] == 'live'
    assert by_code['2454']['description'] == '存檔原文' and by_code['2454']['origin'] == 'archive'
    assert all(row['source'] == feed.SOURCE for row in data['rows'])
    assert data['rows'][-1]['announced_at'] == '2026-12-25T00:00:00+08:00'
    assert public_report == [(feed.SOURCE, dict(timeout=(3, 8), allow_redirects=False))]
    assert path.read_bytes() == original
    assert len(client.get('/api/v1/market/disclosures').json()['rows']) == 2


def test_live_only_and_corrupt_local_copy_still_show_sources(client, public_report):
    for corrupt in (False, True):
        if corrupt:
            archive.ARCHIVE_DIR.mkdir()
            (archive.ARCHIVE_DIR / 'disclosures.sqlite3').write_bytes(b'invalid')
        data = client.get('/api/v1/market/events').json()
        assert data['live_available'] and not data['archive_available'] and len(data['rows']) == 2
        assert '本機' in data['warning'] and all(row['origin'] == 'live' for row in data['rows'])


def test_outage_keeps_verified_archive_rows_or_explains_empty_view(client, public_report, monkeypatch):
    def timeout(*args, **kwargs):
        raise requests.Timeout

    monkeypatch.setattr(feed.requests, 'get', timeout)
    data = client.get('/api/v1/market/events').json()
    assert data['rows'] == [] and data['warning'] and data['published'] is None
    assert not data['archive_available'] and not data['live_available'] and not archive.ARCHIVE_DIR.exists()
    store(notice('股東會決議'), notice('晚於擷取時間', stamp='2026-12-30T23:00:00+08:00'))
    data = client.get('/api/v1/market/events').json()
    assert data['archive_available'] and not data['live_available'] and '本機存檔' in data['warning']
    assert data['published'] == '2026-12-30'
    assert [item['subject'] for item in data['rows']] == ['股東會決議']
