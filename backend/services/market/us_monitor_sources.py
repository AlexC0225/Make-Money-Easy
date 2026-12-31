"""Bounded, unauthenticated Yahoo Finance reads used only by the US monitor job."""
from datetime import date, datetime, timedelta
from math import isfinite
import re
from time import monotonic
from urllib.parse import urlsplit

import requests

from backend.services.market.us_daily import FIELDS, NY, _bar, normalize_symbol
from backend.services.market.us_sessions import session_close, sessions_through


_BASE = 'https://query1.finance.yahoo.com'
MOVERS_SOURCE = 'https://finance.yahoo.com/markets/stocks/gainers/'
ACTIVE_SOURCE = 'https://finance.yahoo.com/markets/stocks/most-active/'
_BAD_DATA = (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, OSError)
_blocked_until = 0.0


def fetch(path, params):
    """Do not send credentials, cookies, arbitrary URLs or portfolio metadata."""
    global _blocked_until
    if monotonic() < _blocked_until:
        raise ValueError('來源暫停連線。')
    with requests.Session() as session:
        session.trust_env = False
        response = session.get(_BASE + path, params=params, timeout=(3, 6), allow_redirects=False,
                               headers={'User-Agent': 'Mozilla/5.0 (compatible; MME/1.0)'})
        if response.status_code in (403, 429):
            _blocked_until = monotonic() + 900
        if response.status_code != 200:
            raise ValueError('來源暫時無法使用。')
        return response.json()


def _stamp(value):
    if type(value) is not int:
        raise ValueError
    return datetime.fromtimestamp(value, NY)


def _positive(amount):
    return type(amount) in (float, int) and isfinite(amount) and amount > 0


def _ranking(key, now, expected):
    payload = fetch('/v1/finance/screener/predefined/saved', {'scrIds': key, 'count': 20})
    result, = payload['finance']['result']
    if payload['finance']['error'] or result['canonicalName'] != key.upper():
        raise ValueError
    ranked = {}
    confirmed = 0
    for quote in result['quotes']:
        try:
            when = _stamp(quote['regularMarketTime'])
            if not (quote['market'] == 'us_market' and quote['currency'] == 'USD'
                    and quote['exchangeTimezoneName'] == NY.key and quote['quoteType'] in ('EQUITY', 'ETF')
                    and when.date() == expected and session_close(expected) <= when <= now):
                continue
            code = normalize_symbol(quote['symbol'])
            change = quote['regularMarketChangePercent']
            volume = quote['regularMarketVolume']
            if not _positive(volume) or type(change) not in (int, float) or not isfinite(change):
                continue
            confirmed += 1
            if change <= 0:
                continue
            average = quote.get('averageDailyVolume3Month')
            ratio = volume / average if _positive(average) else 0
            ranked[code] = (ratio, change)
        except _BAD_DATA:
            continue
    if not confirmed:
        raise ValueError
    return ranked


def movers(now, expected):
    # The list only narrows the expensive per-symbol reads. The caller must
    # still recompute breakout and volume evidence from each ticker's own bars.
    ranks = {}
    failed = []
    for key, label in [('day_gainers', '漲幅'), ('most_actives', '成交活躍')]:
        try:
            ranks.update(_ranking(key, now, expected))
        except _BAD_DATA:
            failed.append(label)
    if len(failed) == 2:
        raise ValueError
    symbols = sorted(ranks, key=lambda s: (-ranks[s][0], -ranks[s][1], s))[:10]
    return symbols, ('未核對美股' + '、'.join(failed) + '榜。' if failed else None)


def history_url(symbol):
    return f'https://finance.yahoo.com/quote/{symbol}/history/'


def _actions(chart, symbol, now, expected):
    results = []
    for category in ('dividends', 'splits'):
        for entry in chart.get('events', {}).get(category, {}).values():
            day = _stamp(entry['date']).date()
            if not now.date() - timedelta(days=6) <= day <= expected:
                continue
            if category == 'dividends':
                if not _positive(entry['amount']) or entry.get('currency', 'USD') != 'USD':
                    raise ValueError
                kind = 'dividend'
                text = f"{symbol} 除息，每股 {entry['amount']:g} USD。"
            else:
                if not _positive(entry['numerator']) or not _positive(entry['denominator']):
                    raise ValueError
                kind = 'split'
                text = f"{symbol} 拆併股，原 {entry['denominator']:g} 股換 {entry['numerator']:g} 股。"
            results.append(dict(kind=kind, published=day.isoformat(), text=text, source=history_url(symbol)))
    return results


def parse_chart(payload, symbol: str, now: datetime, expected: date):
    result, = payload['chart']['result']
    meta = result['meta']
    when = _stamp(meta['regularMarketTime'])
    if (payload['chart']['error'] or meta['symbol'] != symbol or meta['currency'] != 'USD'
            or meta['exchangeTimezoneName'] != NY.key or meta['instrumentType'] not in ('EQUITY', 'ETF')
            or not session_close(expected) <= when <= now):
        raise ValueError
    timestamps = result['timestamp']
    quotes, = result['indicators']['quote']
    if not 0 < len(timestamps) <= 1500 or any(len(quotes[k]) != len(timestamps) for k in FIELDS):
        raise ValueError
    days = [_stamp(t).date() for t in timestamps]
    if days != sorted(set(days)) or days[-1] > now.date():
        raise ValueError
    indices = {day: i for i, day in enumerate(days)}
    bars = []
    close_source = 'Yahoo Finance 日線 close'
    # A live partial candle must never enter the window. Stop at the first
    # missing or invalid session instead of moving older prices forward.
    for day in reversed(sessions_through(expected, 260)):
        index = indices.get(day)
        if index is None:
            break
        try:
            values = [quotes[k][index] for k in FIELDS]
            # The history close can remain null for hours after the bell.
            # Accept only the provider's regular-session close for the
            # very same session and volume, never a live or prior price.
            if day == expected and values[3] is None:
                close = session_close(day)
                if (not close <= when <= close + timedelta(minutes=5)
                        or _stamp(meta['currentTradingPeriod']['regular']['end']) != close
                        or meta['regularMarketVolume'] != values[4]):
                    break
                values[3] = meta['regularMarketPrice']
                close_source = 'Yahoo Finance 正常盤收盤 regularMarketPrice'
            if any(type(v) not in (float, int) for v in values):
                break
            _bar(day, values)
        except _BAD_DATA:
            break
        bars.append([day.isoformat(), *values])
    if not bars:
        raise ValueError
    try:
        actions = _actions(result, symbol, now, expected)
        action_issue = None
    except _BAD_DATA:
        actions, action_issue = [], '配息或拆併股資料未能核對。'
    name = meta.get('shortName') or meta.get('longName')
    return dict(name=name[:100] if isinstance(name, str) else symbol, kind=meta['instrumentType'],
                as_of=expected.isoformat(), bars=bars[::-1], close_source=close_source,
                actions=actions, action_issue=action_issue)


def chart(symbol, now, expected):
    payload = fetch('/v8/finance/chart/' + normalize_symbol(symbol),
                    {'range': '2y', 'interval': '1d', 'events': 'div,splits'})
    return parse_chart(payload, symbol, now, expected)


def story_url(value):
    url = urlsplit(value)
    return (url.scheme == 'https' and url.netloc == 'finance.yahoo.com'
            and url.path.startswith(('/news/', '/markets/', '/personal-finance/', '/technology/', '/video/')))


def _mentions(title, symbol, name):
    if len(symbol) > 1 and re.search(r'\b' + re.escape(symbol) + r'\b', title):
        return True
    company = re.sub(r'[, ]+(Inc|Corp|Corporation|Ltd|plc|Company)\.?$', '', name or '', flags=re.I)
    return len(company) >= 4 and re.search(r'\b' + re.escape(company) + r'\b', title, flags=re.I)


def news(symbol, now, *, name=None):
    rows = fetch('/v1/finance/search', {'q': normalize_symbol(symbol), 'quotesCount': 0, 'newsCount': 8})['news']
    if not isinstance(rows, list) or (rows and not any(
            isinstance(item, dict) and type(item.get('providerPublishTime')) is int
            and isinstance(item.get('type'), str) and isinstance(item.get('title'), str)
            and isinstance(item.get('link'), str) for item in rows)):
        raise ValueError
    results = []
    for item in rows:
        try:
            published = _stamp(item['providerPublishTime'])
            if published > now or (now.date() - published.date()).days > 6 or item['type'] != 'STORY':
                continue
            related = item['relatedTickers']
            title = ' '.join(item['title'].split())
            # Stories tagged with a whole index or sector need a direct
            # company or ticker mention. Never infer news from a search match.
            if (not isinstance(related, list) or symbol not in related or not title
                    or (len(related) > 1 and not _mentions(title, symbol, name))
                    or not story_url(item['link'])):
                continue
            link = item['link'].split('?', 1)[0].split('#', 1)[0]
            results.append(dict(kind='news', published=published.date().isoformat(),
                                text=f"{item['publisher'][:64]} · {title[:220]}", source=link))
        except _BAD_DATA:
            continue
    return results
