"""Dated TPEx to TWSE transfers for daily price collection, independent of screening."""
from datetime import date, datetime, timedelta
from logging import getLogger
from threading import Lock

import requests


_URL = 'https://www.twse.com.tw/rwd/zh/company/applylisting'
_lock = Lock()
_cache: tuple[datetime, dict[tuple[str, str], date]] | None = None


def _parse(payload):
    if not isinstance(payload, dict) or payload.get('stat') != 'ok':
        raise ValueError
    rows, fields = payload.get('data'), payload.get('fields')
    if (not isinstance(rows, list) or not rows or len(rows) != payload.get('total')
            or not isinstance(fields, list) or len(set(fields)) != len(fields)):
        raise ValueError
    positions = [fields.index(field) for field in ('公司代號', '公司簡稱', '備註', '股票上市買賣日期')]
    result = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != len(fields):
            raise ValueError
        code, name, note, first = (str(row[i]).strip() for i in positions)
        if note != '櫃轉市' or not first:
            continue
        year, month, day = map(int, first.split('/'))
        result[code, name] = date(year + 1911 if year < 1911 else year, month, day)
    return result


def listing_dates(client, now: datetime):
    """Refresh once per local day. A registry outage must not halt either exchange."""
    global _cache
    with _lock:
        if _cache and now < _cache[0]:
            return _cache[1]
        client._acquire_twse_slot()
        try:
            response = requests.get(_URL, params={'response': 'json'}, timeout=(5, 10))
            response.raise_for_status()
            dates = _parse(response.json())
            expires = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        except (requests.RequestException, ValueError, TypeError, OverflowError):
            getLogger(__name__).warning('證交所櫃轉市名單暫不可用，保留既有市場資料。')
            dates = _cache[1] if _cache else {}
            expires = now + timedelta(minutes=15)
        _cache = expires, dates
        return dates
