"""Append-only research observations, shared by the local scheduler and read-only desk."""
from contextlib import closing
import json
import sqlite3

from backend.services.evidence import research_archive


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _path():
    return research_archive.ARCHIVE_DIR / 'forward.sqlite3'


def _connect():
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS universe(
            day TEXT, code TEXT, name TEXT, market TEXT, first_seen TEXT,
            first_bar_at TEXT, bar TEXT, PRIMARY KEY(day, code));
        CREATE TABLE IF NOT EXISTS signals(
            day TEXT, code TEXT, version TEXT, first_seen TEXT, through TEXT,
            status TEXT, evidence TEXT, result TEXT, PRIMARY KEY(day, code));
        CREATE INDEX IF NOT EXISTS by_stock ON signals(code, day);
        CREATE TABLE IF NOT EXISTS latest(
            id INTEGER PRIMARY KEY, checked_at TEXT, as_of TEXT, issue TEXT);
    """)
    return db


def active(version):
    with closing(_connect()) as db:
        return [json.loads(evidence) for evidence, in db.execute(
            """SELECT evidence FROM signals WHERE version=? AND status IN ('pending', 'open', 'exit_pending')""",
            (version,))]


def save(stamp, issue, *, day=None, universe=(), signals=()):
    """A retry can supply a delayed close. It cannot overwrite a recorded price or drop a stock."""
    with closing(_connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.executemany("""
            INSERT INTO universe VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(day, code) DO UPDATE SET first_bar_at=excluded.first_bar_at, bar=excluded.bar
            WHERE universe.bar IS NULL AND excluded.bar IS NOT NULL
        """, [(day, stock.code, stock.name, stock.market, stamp, stamp if bar else None,
               _json(bar) if bar else None) for stock, bar in universe])
        for evidence, result in signals:
            db.execute("""
                INSERT INTO signals VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(day, code) DO UPDATE SET through=excluded.through, status=excluded.status,
                    evidence=excluded.evidence, result=excluded.result
                WHERE signals.version=excluded.version AND signals.first_seen=excluded.first_seen
                    AND signals.through < excluded.through AND signals.status IN ('pending','open','exit_pending')
            """, (result['signal_date'], result['code'], result['version'], result['first_seen'],
                  evidence['history'][-1][0], result['status'], _json(evidence), _json(result)))
        db.execute("""
            INSERT INTO latest VALUES(1,?,?,?)
            ON CONFLICT(id) DO UPDATE SET checked_at=excluded.checked_at,
                as_of=coalesce(excluded.as_of, latest.as_of), issue=excluded.issue
            WHERE latest.checked_at <= excluded.checked_at
        """, (stamp, day, issue))


def _performance(db, where, params, version):
    """Average independent net position returns, never compound concurrent observations."""
    count, win_rate, mean, worst = db.execute(f"""
        WITH eligible AS (
            SELECT json_extract(result, '$.return_rate') AS rate
            FROM signals {where}
            AND version=? AND status='closed'
            AND json_extract(result, '$.unchecked_days')=0
            AND json_extract(result, '$.volume_conflicts')=0
            AND coalesce(json_array_length(result, '$.exit_misses'), 0)=0
        )
        SELECT count(*), avg(rate > 0), avg(rate), min(rate)
        FROM eligible WHERE typeof(rate) IN ('integer','real')
    """, (*params, version)).fetchone()
    return dict(closed_count=count, win_rate=win_rate, mean_return=mean, worst_return=worst)


def report(code, limit, offset, search, version):
    performance = dict(closed_count=0, win_rate=None, mean_return=None, worst_return=None)
    empty = dict(as_of=None, total=0, rows=[], counts={}, issue=None, performance=performance)
    if not _path().is_file():
        return empty
    where, params = 'WHERE 1', []
    if code:
        where += ' AND code=?'
        params.append(code)
    if search and search.strip():
        where += " AND (instr(lower(code), ?) OR instr(lower(json_extract(result, '$.name')), ?))"
        params.extend([search.strip().lower()] * 2)
    try:
        with closing(sqlite3.connect(_path().resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            db.execute('BEGIN')
            as_of, issue = db.execute('SELECT as_of, issue FROM latest WHERE id=1').fetchone() or (None, None)
            counts = dict(db.execute(f'SELECT status, count(*) FROM signals {where} GROUP BY status', params))
            rows = [json.loads(data) for data, in db.execute(
                f'SELECT result FROM signals {where} ORDER BY day DESC, first_seen DESC, code LIMIT ? OFFSET ?',
                (*params, max(1, min(500, limit)), max(0, offset)))]
            return dict(as_of=as_of, issue=issue, total=sum(counts.values()), counts=counts, rows=rows,
                        performance=_performance(db, where, params, version))
    except (ValueError, OSError, sqlite3.Error):
        return dict(empty, issue='無法讀取本機向前追蹤紀錄。')
