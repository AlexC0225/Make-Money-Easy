"""Public, replaceable daily results shared by the API and scheduler."""
from contextlib import closing
import json
import sqlite3

from backend.services.evidence import research_archive

VERSION = 'tw-listed-classic-v1'


def _connect():
    folder = research_archive.ARCHIVE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / 'selection.sqlite3', timeout=10)
    db.execute("""CREATE TABLE IF NOT EXISTS daily_results (
        version TEXT NOT NULL, kind TEXT NOT NULL, as_of TEXT NOT NULL,
        started_at TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(version, kind, as_of))""")
    return db


def save(batch, validation=None):
    # Same transaction, with a timestamp guard against an older refresh finishing last.
    records = [('batch', batch)]
    if validation is not None:
        records.append(('validation', validation))
    with closing(_connect()) as db, db:
        db.executemany("""
            INSERT INTO daily_results VALUES(?,?,?,?,?)
            ON CONFLICT(version,kind,as_of) DO UPDATE SET
                started_at=excluded.started_at, body=excluded.body
            WHERE excluded.started_at >= daily_results.started_at
        """, [(VERSION, kind, item['as_of'], item['started_at'],
               json.dumps(item, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
              for kind, item in records])


def latest():
    path = research_archive.ARCHIVE_DIR / 'selection.sqlite3'
    if not path.exists():
        return None, None
    with closing(_connect()) as db:
        db.execute('BEGIN')
        def read(kind):
            row = db.execute("""SELECT body FROM daily_results WHERE version=? AND kind=?
                                ORDER BY as_of DESC LIMIT 1""", (VERSION, kind)).fetchone()
            return json.loads(row[0]) if row else None
        return read('batch'), read('validation')
