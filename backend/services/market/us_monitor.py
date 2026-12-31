"""New York close monitor. Only the scheduler may update this private file.

Readers never call a provider. A failed check leaves the last confirmed bars
available for prior risks, separately from bars usable for new signals.
"""
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
from time import monotonic

from backend.core.storage import write_private_json
from backend.services.market import daily_data_readiness, us_monitor_sources as source
from backend.services.market.us_daily import NY, _bar, normalize_symbol
from backend.services.market.us_sessions import expected_close, sessions_through
from backend.services.portfolio import personal_assets


_RETRY = timedelta(minutes=15)
_HEADLINES = timedelta(hours=4)
_EVENT_SCOPE = 'Yahoo Finance 近 7 個紐約日的除息、拆併股及標註代碼的新聞標題，未涵蓋所有公告。'
_CALENDAR = '紐約交易日曆尚未核對，無法判定最近收盤。'
_BAD_DATA = (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, OverflowError)


def _path():
    return personal_assets.SNAPSHOT_PATH.with_name('us-monitor.json')


def _symbols(values):
    codes = {}
    if isinstance(values, str):
        values = (values,)
    for value in values:
        if isinstance(value, str):
            try:
                codes[value] = normalize_symbol(value)
            except ValueError:
                continue
    return codes


def _timestamp(raw, now):
    try:
        at = datetime.fromisoformat(raw)
        if at.tzinfo and at <= now:
            return at
    except _BAD_DATA:
        pass
    return None


def _recent(raw, now, ttl):
    at = _timestamp(raw, now)
    return bool(at and now - at < ttl)


def _load(now):
    try:
        data = json.loads(_path().read_text(encoding='utf-8'))
        if (data['version'] == 1 and _timestamp(data['checked_at'], now)
                and isinstance(data['stocks'], dict) and isinstance(data['movers'], list)):
            return data
    except _BAD_DATA:
        pass
    return {'version': 1, 'stocks': {}, 'movers': []}


def _events(symbol, now, items):
    result = {}
    for event in items:
        try:
            day = date.fromisoformat(event['published'])
            if not 0 <= (now.date() - day).days < 7 or not isinstance(event['text'], str):
                continue
            kind, link = event['kind'], event['source']
            if (kind in ('split', 'dividend') and link == source.history_url(symbol)
                    or kind == 'news' and source.story_url(link)):
                key = (day, kind, link)
                result[key] = dict(kind=kind, published=day.isoformat(), source=link, text=event['text'])
        except _BAD_DATA:
            continue
    return [result[k] for k in sorted(result, reverse=True)[:64]]


def _cached_bars(row, now):
    try:
        day = date.fromisoformat(row['as_of'])
        fetched = _timestamp(row['fetched_at'], now)
        values = row['bars']
        if (not fetched or expected_close(fetched) != day or not 0 < len(values) <= 260
                or row['kind'] not in ('EQUITY', 'ETF') or not isinstance(row['name'], str)):
            return []
        days = sessions_through(day, len(values))
        if [bar[0] for bar in values] == [d.isoformat() for d in days]:
            return [_bar(d, bar[1:]) for d, bar in zip(days, values)]
    except _BAD_DATA:
        pass
    return []


def _stock(symbol, row, now, expected):
    if not isinstance(row, dict):
        row = {}
    previous = _cached_bars(row, now)
    current = previous if previous and previous[-1].trade_date == expected else []
    issue = None
    if not current:
        issue = _CALENDAR if not expected else f'{expected} 的美股收盤日線尚未核對。'
    events = row.get('events')
    issues = []
    if not current or row.get('action_issue'):
        issues.append('配息或拆併股資料尚未核對。')
    if (row.get('news_issue') or not isinstance(events, list)
            or not _recent(row.get('event_as_of'), now, _HEADLINES + _RETRY)):
        issues.append('近期新聞尚未核對。')
    return dict(
        symbol=symbol, name=row['name'] if previous else symbol, kind=row['kind'] if previous else None,
        source=source.history_url(symbol), close_source=row.get('close_source') if previous else None,
        as_of=row['as_of'] if previous else None,
        fetched_at=row['fetched_at'] if previous else None, bars=current, last_bars=previous, issue=issue,
        history_issue=(f'僅有 {len(current)} 筆連續日線，歷史較短或中間有缺漏。'
                       if current and len(current) < 260 else None),
        event_scope=_EVENT_SCOPE, event_issue=''.join(issues) or None,
        event_as_of=row.get('event_as_of') if _timestamp(row.get('event_as_of'), now) else None,
        events=_events(symbol, now, events if isinstance(events, list) else []),
    )


def _ranking(cache, now, expected):
    at = _timestamp(cache.get('movers_at'), now)
    if expected and at and expected_close(at) == expected:
        return list(dict.fromkeys(_symbols(cache['movers']).values())), cache.get('movers_issue')
    return [], _CALENDAR if not expected else '美股異動榜未核對，無法從榜單發現新標的。'


def read_us_monitor(symbols: Iterable[str] | None = None, *, now: datetime | None = None,
                    movers_only: bool = False) -> dict:
    """Read named symbols, all active local codes, or the public movers only."""
    now = (now or daily_data_readiness.market_now()).astimezone(NY)
    expected = expected_close(now)
    cache = _load(now)
    movers, issue = _ranking(cache, now, expected)
    if movers_only:
        symbols = movers
    codes = _symbols(cache['stocks'] if symbols is None else symbols)
    rows = {code: _stock(code, cache['stocks'].get(code), now, expected)
            for code in dict.fromkeys(codes.values())}
    stamps = [cache.get('movers_at')]
    stamps.extend(row[key] for row in rows.values() for key in ('fetched_at', 'event_as_of'))
    latest = max((at for raw in stamps if (at := _timestamp(raw, now))), default=None)
    return dict(expected_date=expected.isoformat() if expected else None,
                fetched_at=latest.isoformat() if latest else None, checked_at=cache.get('checked_at'),
                movers=movers, movers_issue=issue,
                movers_source=source.MOVERS_SOURCE, movers_sources=[source.MOVERS_SOURCE, source.ACTIVE_SOURCE],
                movers_at=cache.get('movers_at'), stocks={key: rows[code] for key, code in codes.items()})


def _update_ranking(cache, now, expected):
    movers, issue = _ranking(cache, now, expected)
    if issue and not _recent(cache.get('movers_attempt'), now, _RETRY):
        cache['movers_attempt'] = now.isoformat()
        try:
            movers, issue = source.movers(now, expected)
            cache.update(movers=movers, movers_issue=issue, movers_at=now.isoformat())
        except _BAD_DATA:
            pass
    return movers, issue


def _update_stock(symbol, previous, now, expected):
    row = dict(previous) if isinstance(previous, dict) else {}
    prior = _stock(symbol, row, now, expected)
    events = prior['events']
    if ((not prior['bars'] or row.get('action_issue'))
            and not _recent(row.get('price_attempt'), now, _RETRY)):
        row['price_attempt'] = now.isoformat()
        try:
            chart = source.chart(symbol, now, expected)
            events.extend(chart.pop('actions'))
            row.update(chart, fetched_at=now.isoformat())
        except _BAD_DATA:
            pass  # The retained date makes the failed price check explicit on read.
    if ((row.get('news_issue') or not _recent(row.get('event_as_of'), now, _HEADLINES))
            and not _recent(row.get('news_attempt'), now, _RETRY)):
        row['news_attempt'] = now.isoformat()
        try:
            events.extend(source.news(symbol, now, name=row.get('name')))
            row.update(event_as_of=now.isoformat(), news_issue=False)
        except _BAD_DATA:
            row['news_issue'] = True
    row['events'] = _events(symbol, now, events)
    return row


def refresh_us_monitor(symbols: Iterable[str], *, now: datetime | None = None) -> dict:
    """Scheduled refresh. Return counts suitable for logs, never account data."""
    now = (now or daily_data_readiness.market_now()).astimezone(NY)
    expected = expected_close(now)
    codes = dict.fromkeys(_symbols(symbols).values())
    if not expected:
        return dict(requested=len(codes), ready=0, events=0, movers=0, expected_date=None, issue=_CALENDAR)
    cache = _load(now)
    deadline = monotonic() + 60
    movers, issue = _update_ranking(cache, now, expected)
    codes.update(dict.fromkeys(movers))

    def update(symbol):
        old = cache['stocks'].get(symbol)
        if monotonic() >= deadline:
            return old if isinstance(old, dict) else {}
        return _update_stock(symbol, old, now, expected)

    def last_attempt(symbol):
        row = cache['stocks'].get(symbol)
        if not isinstance(row, dict):
            return 0
        attempts = (_timestamp(row.get(key), now) for key in ('price_attempt', 'news_attempt'))
        return max((at.timestamp() for at in attempts if at), default=0)

    # During a prolonged outage do not let the first few timeouts consume
    # the entire budget every cycle and starve the tail of the watchlist.
    ordered = sorted(codes, key=last_attempt)
    with ThreadPoolExecutor(max_workers=3) as pool:
        stocks = dict(zip(ordered, pool.map(update, ordered)))
    cache.update(checked_at=now.isoformat(), stocks=stocks)
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_private_json(path, cache)
    checked = [_stock(code, row, now, expected) for code, row in stocks.items()]
    ready = sum(not row['issue'] for row in checked)
    events = sum(len(row['events']) for row in checked)
    if not issue and any(row['issue'] or row['event_issue'] for row in checked):
        issue = '部分美股行情或事件尚未核對。'
    return dict(requested=len(codes), ready=ready, events=events, movers=len(movers),
                expected_date=expected.isoformat(), issue=issue)
