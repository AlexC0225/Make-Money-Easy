"""Local, versioned copies of the validated market-wide TWSE reports."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import logging
import sqlite3

from backend.core.paths import DATA_DIR
from backend.services.evidence.listed_disclosures import SOURCE as DISCLOSURES_SOURCE, TAIPEI, listed_disclosures
from backend.services.evidence.listed_revenue import listed_revenues
from backend.services.evidence.listed_income import listed_income


ARCHIVE_DIR = DATA_DIR / 'research_archive'
logger = logging.getLogger(__name__)


def _now():
    return datetime.now(timezone.utc)


def _json(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _store(feed: str, report: dict) -> str:
    # Fetch time and the age of a cached month are observations, not content.
    # Separate them so that a correction followed by a reversion keeps both
    # transitions without duplicating the original report.
    stamp = datetime.fromisoformat(report['fetched_at']).astimezone(timezone.utc)
    fetched_at = stamp.isoformat(timespec='microseconds')
    published = report['published']
    body = {'source': report['source'], 'rows': sorted(report['rows'], key=_json)}
    if feed == 'revenue':
        body['period'] = report['period']
    content = _json(body)
    digest = sha256(content.encode()).hexdigest()
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(ARCHIVE_DIR / f'{feed}.sqlite3')) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS reports (digest TEXT PRIMARY KEY, content TEXT NOT NULL)')
        db.execute('''CREATE TABLE IF NOT EXISTS observations (
            id INTEGER PRIMARY KEY, published TEXT NOT NULL, fetched_at TEXT NOT NULL,
            digest TEXT NOT NULL REFERENCES reports(digest))''')
        db.execute('CREATE INDEX IF NOT EXISTS by_day ON observations(published, fetched_at)')
        last = db.execute('''SELECT digest FROM observations WHERE published = ?
            ORDER BY fetched_at DESC, id DESC LIMIT 1''', (published,)).fetchone()
        if last == (digest,):
            return 'unchanged'
        db.execute('INSERT OR IGNORE INTO reports VALUES (?, ?)', (digest, content))
        db.execute('INSERT INTO observations (published, fetched_at, digest) VALUES (?, ?, ?)',
                   (published, fetched_at, digest))
    return 'saved'


def archive_reports() -> dict[str, str]:
    """A failure on one feed leaves the other feeds and all prior versions intact."""
    status = {}
    for feed, fetch in (('revenue', listed_revenues), ('disclosures', listed_disclosures),
                        ('income', listed_income)):
        try:
            status[feed] = _store(feed, fetch())
        except Exception as exc:
            logger.warning('TWSE archive failed for %s (%s)', feed, type(exc).__name__)
            status[feed] = 'failed'
    return status


def recent_disclosures(symbol: str | None, days: int = 30, *, now: datetime | None = None) -> list[dict]:
    """Read one latest edition per day. A null symbol requests the whole market in one query."""
    path = ARCHIVE_DIR / 'disclosures.sqlite3'
    if days < 1 or not path.is_file():
        return []
    now = (now or _now()).astimezone(timezone.utc)
    today = now.astimezone(TAIPEI).date()
    start = today - timedelta(days=days - 1)
    query = '''
        WITH editions AS (
            SELECT published, fetched_at, digest, ROW_NUMBER() OVER (
                PARTITION BY published ORDER BY fetched_at DESC, id DESC
            ) AS edition
            FROM observations WHERE published BETWEEN ? AND ? AND fetched_at <= ?
        )
        SELECT published, fetched_at, content FROM editions JOIN reports USING (digest)
        WHERE edition = 1 ORDER BY published DESC
    '''
    rows = {}
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
            params = (start.isoformat(), today.isoformat(), now.isoformat(timespec='microseconds'))
            for published, fetched_at, content in db.execute(query, params):
                report = json.loads(content)
                if report['source'] != DISCLOSURES_SOURCE:
                    continue
                for row in report['rows']:
                    if symbol is not None and row['symbol'] != symbol:
                        continue
                    announced = datetime.fromisoformat(row['announced_at'])
                    if announced > now or announced.astimezone(TAIPEI).date() < start:
                        continue
                    key = (row['symbol'], row['announced_at'], row['subject'])
                    rows.setdefault(key, dict(row, published=published, source=DISCLOSURES_SOURCE,
                                              fetched_at=datetime.fromisoformat(fetched_at).isoformat()))
    except (sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        logger.warning('TWSE archive unavailable (%s)', type(exc).__name__)
        return []
    return sorted(rows.values(), key=lambda item: item['announced_at'], reverse=True)
