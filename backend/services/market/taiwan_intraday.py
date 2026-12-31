"""Read the public one-day chart on a Taiwanese Yahoo quote page.

Only decode the JSON chart for the requested listing. Never evaluate page scripts,
use cookies from a browser, or persist a page or a quote.
"""
import json
import re
from datetime import datetime
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

import requests

_ZONE = ZoneInfo('Asia/Taipei')
_STORE = re.compile(r'"MarketChartStore"\s*:\s*(?=\{)')
_MAX_BYTES = 1_500_000
_lock = Lock()
_retry_at = 0.0


def market_window(now: int) -> bool:
    local = datetime.fromtimestamp(now, _ZONE)
    # Let the regular close propagate before returning to the lighter chart API.
    return local.weekday() < 5 and 540 <= local.hour * 60 + local.minute < 835


def decode(page: str, ticker: str, now: int) -> dict:
    marker = _STORE.search(page)
    if not marker:
        raise ValueError('chart missing')
    store, _ = json.JSONDecoder().raw_decode(page, marker.end())
    chart = store['libra'][ticker]
    meta = chart['meta']
    expected = 'TWO' if ticker.endswith('.TWO') else 'TAI'
    if (meta['symbol'] != ticker or meta['exchange'] != expected or meta['range'] != '1d'
            or meta['quoteType'] not in ('EQUITY', 'ETF') or meta['dataGranularity'] != '1m'
            or meta['currency'] != 'TWD' or meta['exchangeTimezoneName'] != _ZONE.key):
        raise ValueError('unexpected instrument')

    opening = int(datetime.fromtimestamp(now, _ZONE).replace(hour=9, minute=0, second=0, microsecond=0).timestamp())
    regular = meta['currentTradingPeriod']['regular']
    stamps = chart['timestamp']
    quote, = chart['indicators']['quote']
    # This feed uses minute END labels, with an empty 09:00 placeholder. The
    # current interval may already be present before its end. Check the convention
    # before converting to the start labels used by the other MME charts.
    if (regular['start'] != opening or regular['end'] != opening + 270 * 60
            or not isinstance(stamps, list) or not 2 <= len(stamps) <= 271 or stamps[0] != opening
            or any(type(t) is not int or t % 60 or t > regular['end'] for t in stamps)
            or any(a >= b for a, b in zip(stamps, stamps[1:]))):
        raise ValueError('unexpected time axis')
    fields = {}
    for key in ('open', 'high', 'low', 'close', 'volume'):
        values = quote[key]
        if not isinstance(values, list) or len(values) != len(stamps) or values[0] is not None:
            raise ValueError('unexpected interval format')
        fields[key] = values[1:]

    # Chart volume is in lots, while the page's independent total is in shares.
    # They update separately. If the unit cannot be verified, omit volume.
    lots = fields['volume']
    if any(v is not None and (type(v) is not int or not 0 <= v <= 10**12) for v in lots):
        raise ValueError('invalid volume')
    session_shares = str(chart.get('quote', {}).get('volume', ''))
    total = int(session_shares) if session_shares.isdecimal() else 0
    shares = sum(v for v in lots if v) * 1000
    units_match = 0 < total * 0.5 <= shares <= total * 2
    fields['volume'] = [v * 1000 if v is not None and units_match else None for v in lots]
    return {
        'meta': {**meta, 'instrumentType': meta['quoteType']},
        'timestamp': [t - 60 for t in stamps[1:]],
        'indicators': {'quote': [fields]},
    }


def read(ticker: str, now: int) -> dict | None:
    global _retry_at
    with _lock:
        if monotonic() < _retry_at:
            return None
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.get('https://tw.stock.yahoo.com/quote/' + ticker,
                             headers={'User-Agent': 'Mozilla/5.0 (compatible; MME/1.0)'},
                             timeout=(2, 4), allow_redirects=False, stream=True) as response:
                if response.status_code in (403, 429):
                    with _lock:
                        _retry_at = monotonic() + 120
                if response.status_code != 200:
                    return None
                page = bytearray()
                for block in response.iter_content(65536):
                    if len(page) + len(block) > _MAX_BYTES:
                        return None
                    page.extend(block)
        return decode(page.decode('utf-8'), ticker, now)
    except (requests.RequestException, OSError, LookupError, ValueError, TypeError, AttributeError,
            OverflowError, RecursionError):
        return None
