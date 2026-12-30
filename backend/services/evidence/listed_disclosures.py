"""Public TWSE daily material announcements for all listed companies."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import re
from threading import Lock
from zoneinfo import ZoneInfo

import requests

SOURCE = 'https://openapi.twse.com.tw/v1/opendata/t187ap04_L'
TAIPEI = ZoneInfo('Asia/Taipei')
MAX_AGE = timedelta(days=7)
CACHE_AGE = timedelta(minutes=5)
_lock = Lock()
_cache = None


class DisclosureUnavailable(Exception):
    pass


def _now():
    return datetime.now(timezone.utc)


def _digits(value, pattern):
    if not isinstance(value, (str, int)) or not re.fullmatch(pattern, str(value).strip()):
        raise ValueError
    return str(value).strip()


def _roc(value):
    digits = _digits(value, r'[0-9]{7}')
    return date(1911 + int(digits[:3]), int(digits[3:5]), int(digits[5:]))


def _text(value, limit):
    if not isinstance(value, str):
        raise ValueError
    text = value.strip().replace('\r\n', '\n')
    if not text or len(text) > limit or '\0' in text or '\ufffd' in text:
        raise ValueError
    return text


def _parse(payload, now):
    if not isinstance(payload, list) or not 1 <= len(payload) <= 5000:
        raise ValueError
    local = now.astimezone(TAIPEI)
    rows = []
    published = None
    for item in payload:
        if not isinstance(item, dict):
            raise ValueError
        # The source currently includes a trailing space in the subject key.
        fields = {key.strip(): value for key, value in item.items() if isinstance(key, str)}
        if len(fields) != len(item):
            raise ValueError
        day = _roc(fields['出表日期'])
        if published is not None and day != published:
            raise ValueError
        published = day
        # Use the announcement date, not the date of the underlying event.
        announced = _roc(fields['發言日期'])
        clock = _digits(fields['發言時間'], r'[0-9]{1,6}').zfill(6)
        stamp = datetime(announced.year, announced.month, announced.day,
                         int(clock[:2]), int(clock[2:4]), int(clock[4:]), tzinfo=TAIPEI)
        if not local.date() - MAX_AGE <= announced <= day <= local.date() or stamp > local:
            raise ValueError
        rows.append(dict(symbol=_digits(fields['公司代號'], r'[0-9]{4}'), name=_text(fields['公司名稱'], 120),
                         subject=_text(fields['主旨'], 2000), announced_at=stamp.isoformat(),
                         description=_text(fields['說明'], 100_000)))
    rows.sort(key=lambda row: row['announced_at'], reverse=True)
    return dict(published=published.isoformat(), fetched_at=now.isoformat(), source=SOURCE, rows=rows)


def listed_disclosures() -> dict:
    """Fetch one public report without sending any symbol, account or portfolio data."""
    global _cache
    with _lock:
        if _cache is not None:
            now = _now()
            fetched = datetime.fromisoformat(_cache['fetched_at'])
            if (timedelta() <= now - fetched < CACHE_AGE and
                    now.astimezone(TAIPEI).date() == fetched.astimezone(TAIPEI).date()):
                return deepcopy(_cache)
        try:
            response = requests.get(SOURCE, timeout=(3, 8), allow_redirects=False)
            if response.status_code != 200:
                raise DisclosureUnavailable('證交所重大訊息暫時無法取得。')
            _cache = _parse(response.json(), _now())
        except (requests.RequestException, ValueError, TypeError, KeyError, OverflowError) as exc:
            raise DisclosureUnavailable('無法確認證交所重大訊息的內容或日期。') from exc
        return deepcopy(_cache)
