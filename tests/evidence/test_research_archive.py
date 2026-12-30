from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import sqlite3

import pytest

from backend.jobs.scheduler import build_scheduler
from backend.services.evidence import research_archive as archive
from backend.services.evidence.listed_disclosures import DisclosureUnavailable, SOURCE
from backend.services.evidence.listed_revenue import SOURCE as REVENUE_SOURCE


NOW = datetime(2026, 12, 30, 16, 5, tzinfo=timezone.utc)  # 12/31 in Taipei


def statement(at='2026-12-30T09:00:00+08:00', subject='股東會', symbol='9999'):
    return dict(symbol=symbol, name='測試公司', announced_at=at, subject=subject, description='原文')


@pytest.fixture
def reports(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, 'ARCHIVE_DIR', tmp_path / 'archive')
    monkeypatch.setattr(archive, '_now', lambda: NOW)
    batch = dict(source=SOURCE, published='2026-12-30', fetched_at=(NOW - timedelta(hours=2)).isoformat(),
                 rows=[statement(), statement(symbol='1111')])
    revenue = dict(source=REVENUE_SOURCE, published='2026-12-17', fetched_at=batch['fetched_at'],
                   period='2026-11', stale=False, rows=[{'symbol': '9999', 'revenue': 400}])
    monkeypatch.setattr(archive, 'listed_disclosures', lambda: batch)
    monkeypatch.setattr(archive, 'listed_revenues', lambda: revenue)
    monkeypatch.setattr(archive, 'listed_income', lambda: dict(
        published='2026-12-30', fetched_at=batch['fetched_at'], source='https://example.org/income',
        rows=[dict(symbol='9999', text='財報')]))
    return batch, revenue


def counts(feed):
    with closing(sqlite3.connect(archive.ARCHIVE_DIR / f'{feed}.sqlite3')) as db:
        return db.execute('SELECT (SELECT COUNT(*) FROM reports), (SELECT COUNT(*) FROM observations)').fetchone()


def test_scheduler_archives_by_taipei_day_and_read_never_fetches(reports, monkeypatch):
    job = build_scheduler().get_job('archive-twse-research')
    assert job.trigger.get_next_fire_time(None, NOW).isoformat() == '2026-12-31T21:30:00+08:00'
    assert archive.recent_disclosures('9999') == []
    assert not archive.ARCHIVE_DIR.exists()
    assert job.func() == {'revenue': 'saved', 'disclosures': 'saved', 'income': 'saved'}
    batch, revenue = reports
    original = batch['fetched_at']
    batch['fetched_at'] = revenue['fetched_at'] = NOW.isoformat()
    batch['rows'].reverse()
    revenue['stale'] = True
    assert archive.archive_reports() == {'revenue': 'unchanged', 'disclosures': 'unchanged', 'income': 'unchanged'}
    assert counts('revenue') == counts('disclosures') == (1, 1)
    monkeypatch.setattr(archive, 'listed_disclosures', lambda: pytest.fail('Unexpected network request'))
    assert archive.recent_disclosures('9999') == [
        dict(statement(), source=SOURCE, published='2026-12-30', fetched_at=original)
    ]
    assert not archive.recent_disclosures('1112')


def test_same_day_corrections_and_reversions_are_reproducible(reports, monkeypatch):
    batch, revenue = reports
    archive.archive_reports()
    revision = NOW - timedelta(hours=1)
    batch['fetched_at'] = revenue['fetched_at'] = revision.isoformat()
    batch['rows'][0]['description'] = '更正'
    revenue['rows'][0]['revenue'] = 750
    assert archive.archive_reports() == {'revenue': 'saved', 'disclosures': 'saved', 'income': 'unchanged'}
    assert counts('disclosures') == counts('revenue') == (2, 2)
    assert archive.recent_disclosures('9999')[0]['description'] == '更正'
    batch['fetched_at'] = NOW.isoformat()
    batch['rows'][0]['description'] = '原文'
    assert archive.archive_reports()['disclosures'] == 'saved'
    assert counts('disclosures') == (2, 3)
    assert archive.recent_disclosures('9999')[0]['description'] == '原文'
    monkeypatch.setattr(archive, '_now', lambda: revision)
    assert archive.recent_disclosures('9999')[0]['description'] == '更正'


def test_announcement_dates_not_report_dates_determine_coverage(reports):
    batch, _ = reports
    batch.update(published='2026-12-02', fetched_at='2026-12-02T10:00:00+00:00',
                 rows=[statement('2026-12-01T23:59:59+08:00'), statement('2026-12-02T00:00:00+08:00')])
    archive.archive_reports()
    batch.update(published='2026-12-30', fetched_at='2026-12-30T12:00:00+00:00', rows=[statement()])
    archive.archive_reports()
    new = statement('2026-12-31T00:00:01+08:00')
    batch.update(published='2026-12-31', fetched_at=NOW.isoformat(), rows=[
        new, statement(subject='另一則'), dict(statement(), description='更新說明'),
    ])
    archive.archive_reports()
    items = archive.recent_disclosures('9999')
    assert len(items) == 4
    assert items[0]['announced_at'] == new['announced_at']
    assert items[-1]['announced_at'] == '2026-12-02T00:00:00+08:00'
    assert {r['description'] for r in items[1:3]} == {'更新說明', '原文'}
    assert archive.recent_disclosures('9999', days=1) == items[:1]


def test_failing_feed_isolated_and_failed_insert_rolls_back(reports, monkeypatch):
    batch, revenue = reports
    archive.archive_reports()
    revenue['rows'][0]['revenue'] = 520

    def offline():
        raise DisclosureUnavailable()

    with monkeypatch.context() as m:
        m.setattr(archive, 'listed_disclosures', offline)
        assert archive.archive_reports() == {'revenue': 'saved', 'disclosures': 'failed', 'income': 'unchanged'}
    assert archive.recent_disclosures('9999')[0]['description'] == '原文'
    with closing(sqlite3.connect(archive.ARCHIVE_DIR / 'revenue.sqlite3')) as db:
        db.execute("CREATE TRIGGER fail BEFORE INSERT ON observations BEGIN SELECT RAISE(ABORT, 'test'); END")
    revenue['rows'][0]['revenue'] = 123
    batch['rows'][0]['description'] = '修訂'
    result = archive.archive_reports()
    assert json.loads(json.dumps(result)) == {'revenue': 'failed', 'disclosures': 'saved', 'income': 'unchanged'}
    assert counts('revenue') == (2, 2)
    assert archive.recent_disclosures('9999')[0]['description'] == '修訂'
