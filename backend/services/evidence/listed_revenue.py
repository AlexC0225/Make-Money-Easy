"""TWSE monthly revenue facts. One public market-wide report, no account inputs."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import re
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

import requests

SOURCE = 'https://openapi.twse.com.tw/v1/opendata/t187ap05_L'
_TAIPEI = ZoneInfo('Asia/Taipei')
# The full TWSE file has over 1,000 companies. Reject tiny or partial releases
# instead of letting a handful of early rows displace a broad monthly report.
_MIN_COMPANIES = 900
_GRACE_DAY = 20
_CACHE_SECONDS = 900
_RETRY_SECONDS = 30
_lock = Lock()
_cache = None


class RevenueUnavailable(Exception):
    pass


def _roc_date(value, *, month=False):
    size = 5 if month else 7
    if not isinstance(value, str) or len(value) != size or not value.isascii() or not value.isdigit():
        raise ValueError('Invalid report date')
    return date(int(value[:3]) + 1911, int(value[3:5]), 1 if month else int(value[5:]))


def _amount(value, *, optional=False):
    if optional and value in (None, '', '-', '--'):
        return None
    if not isinstance(value, str) or not re.fullmatch(r'-?[0-9]{1,15}', value):
        raise ValueError('Invalid amount')
    return int(value)


def _growth(current, base):
    return (current - base) / base if base is not None and base > 0 else None


def _company(row):
    symbol, name, industry = row['公司代號'], row['公司名稱'], row['產業別']
    if (not isinstance(symbol, str) or not re.fullmatch(r'[0-9]{4}', symbol)
            or not all(isinstance(v, str) and v.strip() for v in (name, industry))):
        raise ValueError('Invalid company')
    current = _amount(row['營業收入-當月營收'])
    year = _amount(row['營業收入-去年當月營收'], optional=True)
    month = _amount(row['營業收入-上月營收'], optional=True)
    return dict(symbol=symbol, name=name.strip(), industry=industry.strip(), revenue=current,
                prior_year_revenue=year, prior_month_revenue=month,
                yoy=_growth(current, year), mom=_growth(current, month))


def _report(payload, fetched_at):
    if not isinstance(payload, list) or not payload:
        raise ValueError('Missing report')
    today = fetched_at.astimezone(_TAIPEI).date()
    previous = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    oldest = (previous - timedelta(days=1)).replace(day=1) if today.day <= _GRACE_DAY else previous
    batches = defaultdict(list)
    for row in payload:
        if not isinstance(row, dict):
            raise ValueError('Invalid row')
        period = _roc_date(row['資料年月'], month=True)
        published = _roc_date(row['出表日期'])
        if oldest <= period <= previous and period < published.replace(day=1) and published <= today:
            batches[period, published].append(row)

    for period, published in sorted(batches, reverse=True):
        batch = batches[period, published]
        if len(batch) < _MIN_COMPANIES:
            continue
        rows = [_company(row) for row in batch]
        if len({row['symbol'] for row in rows}) != len(rows):
            raise ValueError('Duplicate company')
        return dict(period=period.strftime('%Y-%m'), published=published.isoformat(),
                    fetched_at=fetched_at.isoformat(), source=SOURCE, stale=period < previous, rows=rows)
    raise RevenueUnavailable('證交所近期月營收尚未完整出表，暫不顯示舊資料。')


def _utc_now():
    return datetime.now(timezone.utc)


def listed_revenues() -> dict:
    """Reuse a short-lived snapshot within one Taipei day. Never serve expired data on error."""
    global _cache
    with _lock:
        today = _utc_now().astimezone(_TAIPEI).date()
        if _cache is not None and _cache[0] == today and monotonic() < _cache[1]:
            result = _cache[2]
            if isinstance(result, str):
                raise RevenueUnavailable(result)
        else:
            try:
                response = requests.get(SOURCE, timeout=(3, 6), allow_redirects=False)
                response.raise_for_status()
                result = _report(response.json(), _utc_now())
            except (requests.RequestException, KeyError, ValueError, RevenueUnavailable) as exc:
                reason = str(exc) if isinstance(exc, RevenueUnavailable) else '無法確認證交所月營收資料，請稍後重試。'
                _cache = (today, monotonic() + _RETRY_SECONDS, reason)
                raise RevenueUnavailable(reason) from exc
            _cache = (today, monotonic() + _CACHE_SECONDS, result)
        return {**result, 'rows': [row.copy() for row in result['rows']]}
