"""Immutable, deduplicated inputs for the personal breakout research view.

Only the exchange calendar and observed bars are saved, never account amounts.
The caller can replay a correction against the same rules and starting capital.
"""
from contextlib import closing
from datetime import date
from hashlib import sha256
import json
import sqlite3
import zlib

from backend.services.portfolio import personal_assets
from backend.services.research.validation_market import ValidationBar


def _path():
    return personal_assets.SNAPSHOT_PATH.parent / 'breakout-inputs.sqlite3'


def _json(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()


def _payload(stock, dates, bars, warnings, reference):
    return dict(code=stock.code, market=stock.market, name=stock.name, warnings=warnings,
                dates=[day.isoformat() for day in dates], reference=reference,
                bars=[[b.open_price, b.high_price, b.low_price, b.close_price, b.volume, b.turnover,
                       b.trading_status] if b else None for b in bars])


def _store(code, years, stamp, version, through, raw):
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute('''CREATE TABLE IF NOT EXISTS tapes (
            code TEXT NOT NULL, years INTEGER NOT NULL, version TEXT NOT NULL, captured TEXT NOT NULL,
            through TEXT NOT NULL, payload BLOB NOT NULL, UNIQUE (code, years, version))''')
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT OR IGNORE INTO tapes VALUES (?,?,?,?,?,?)',
                   (code, years, version, stamp, through, zlib.compress(raw)))
        row = db.execute('''SELECT version, through FROM tapes WHERE code=? AND years=? AND version!=?
                            ORDER BY rowid DESC LIMIT 1''', (code, years, version)).fetchone()
        return dict(data_version=row[0], as_of=row[1]) if row else None


def archive(stock, years, dates, bars, warnings, now, reference):
    raw = _json(_payload(stock, dates, bars, warnings, reference))
    version = sha256(raw).hexdigest()
    try:
        prior = _store(stock.code, years, now.isoformat(), version, dates[-1].isoformat(), raw)
    except (OSError, sqlite3.Error):
        prior = None
        warnings.append('無法保存本次行情，仍可查看本次結果。')
    return dict(code=stock.code, market=stock.market, name=stock.name, warnings=warnings, prior=prior,
                as_of=dates[-1].isoformat(), data_version=version, dates=dates, bars=bars, reference=reference)


def read(code, years, version):
    try:
        with closing(sqlite3.connect(_path().resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            row = db.execute('SELECT payload FROM tapes WHERE code=? AND years=? AND version=?',
                             (code, years, version)).fetchone()
        if not row:
            return None
        raw = zlib.decompress(row[0])
        if sha256(raw).hexdigest() != version:
            return None
        data = json.loads(raw)
        dates = [date.fromisoformat(d) for d in data['dates']]
        bars = [ValidationBar(day, *b) if b else None for day, b in zip(dates, data['bars'], strict=True)]
        return dict(data, prior=None, as_of=dates[-1].isoformat(), data_version=version, dates=dates, bars=bars)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, zlib.error):
        return None
