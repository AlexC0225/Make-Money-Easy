"""TWSE listed-company income statements for general industries, fetched market-wide."""
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import re
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

import requests


SOURCE = 'https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci'
_TAIPEI = ZoneInfo('Asia/Taipei')
_MIN_COMPANIES = 900
_lock = Lock()
_cache = None


class IncomeUnavailable(Exception):
    pass


def _now():
    return datetime.now(timezone.utc)


def _amount(value):
    if isinstance(value, str) and re.fullmatch(r'-?[0-9]{1,16}(?:\.[0-9]{1,4})?', value):
        return Decimal(value)
    return None


def _company(item, year, quarter):
    symbol, name = item['公司代號'], item['公司名稱']
    if (not re.fullmatch(r'[0-9]{4}', symbol) or not isinstance(name, str)
            or not name.isprintable() or not 0 < len(name.strip()) <= 120):
        raise ValueError
    revenue = _amount(item['營業收入'])
    if revenue is None or revenue <= 0:
        return None
    gross = _amount(item.get('營業毛利（毛損）'))
    operating = _amount(item.get('營業利益（損失）'))
    parts = []
    for numerator, label in [(gross, '毛利率'), (operating, '營益率')]:
        if numerator is not None:
            rate = (numerator * 100 / revenue).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            parts.append(f'{label} {rate}%')
    if not parts:
        return None
    text = (f'{name.strip()} 上市一般業綜合損益表（{year} 年度，季別 {quarter}）。'
            f'此報表比率為{"、".join(parts)}，不能據此判斷單季改善。')
    return dict(symbol=symbol, name=name.strip(), text=text, revenue=item['營業收入'],
                gross_profit=item['營業毛利（毛損）'] if gross is not None else None,
                operating_income=item['營業利益（損失）'] if operating is not None else None)


def _report(items, fetched):
    if not isinstance(items, list) or not _MIN_COMPANIES <= len(items) <= 5000:
        raise ValueError
    # Never merge partial publications or different fiscal periods.
    batches = {(item['出表日期'], item['年度'], item['季別']) for item in items}
    if len(batches) != 1 or len({item['公司代號'] for item in items}) != len(items):
        raise ValueError
    stamp, roc, quarter = batches.pop()
    if not (re.fullmatch(r'[0-9]{7}', stamp) and re.fullmatch(r'[0-9]{3}', roc)
            and re.fullmatch('[1-4]', quarter)):
        raise ValueError
    published = date(1911 + int(stamp[:3]), int(stamp[3:5]), int(stamp[5:]))
    year, month = 1911 + int(roc), 3 * int(quarter)
    end = date(year, month, monthrange(year, month)[1])
    today = fetched.astimezone(_TAIPEI).date()
    # The extract date can advance every day without changing the underlying report.
    if not (today - timedelta(days=7) <= published <= today
            and today - timedelta(days=185) <= end < published):
        raise ValueError
    rows = [row for item in items if (row := _company(item, year, quarter)) is not None]
    if not rows:
        raise ValueError
    return dict(published=published.isoformat(), source=SOURCE, fetched_at=fetched.isoformat(),
                period=f'{year}-Q{quarter}', rows=rows)


def listed_income() -> dict:
    """Return only the verifiable ratios, keeping the report's fiscal identifiers."""
    global _cache
    with _lock:
        today = _now().astimezone(_TAIPEI).date()
        if _cache is not None and _cache[0] == today and monotonic() < _cache[1]:
            report = _cache[2]
        else:
            try:
                response = requests.get(SOURCE, timeout=(3, 8), allow_redirects=False)
                if response.status_code != 200:
                    raise ValueError
                report = _report(response.json(), _now())
            except (requests.RequestException, ValueError, KeyError, TypeError):
                report = None
            _cache = (today, monotonic() + (900 if report else 30), report)
        if report is None:
            raise IncomeUnavailable('無法核對近期上市一般業綜合損益表。')
        return {**report, 'rows': [row.copy() for row in report['rows']]}
