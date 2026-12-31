"""Read-only regular-session observations for the chart. No order or research inputs."""

from datetime import date, datetime, time
from functools import lru_cache
import re
from threading import Lock
from time import monotonic, time as unix_time
from zoneinfo import ZoneInfo

import requests

from backend.schemas.market import IntradayBar, IntradayRead
from backend.services.market import taiwan_intraday
from backend.services.market.instrument_currency import FOREIGN_ETF_REASON, is_foreign_etf
from backend.services.market.us_daily import NY, normalize_symbol
from backend.services.market.us_sessions import session_close, supports_year

_TAIPEI = ZoneInfo('Asia/Taipei')
_CACHE_SECONDS = 50
_STALE_SECONDS = 600
_blocked_until = 0.0
_lock = Lock()


class ChartUnavailable(Exception):
    pass


class SymbolNotFound(ChartUnavailable):
    pass


def normalize_code(market: str, symbol: str) -> str:
    if market == 'US':
        return normalize_symbol(symbol)
    code = symbol.strip().upper()
    if not re.fullmatch(r'[0-9]{4,6}[A-Z]?', code):
        raise ValueError('請輸入台股代碼，例如 2330 或 0050。')
    if is_foreign_etf(code):
        raise ValueError(FOREIGN_ETF_REASON)
    return code


def _provider_symbols(market, symbol, venue):
    if market == 'US':
        return (symbol,)
    venue = (venue or '').strip().upper()
    if venue in ('TSEC', 'TWSE', '上市'):
        return (symbol + '.TW',)
    if venue in ('OTC', 'TPEX', '上櫃'):
        return (symbol + '.TWO',)
    return (symbol + '.TW', symbol + '.TWO')


def _session(day: date, zone: ZoneInfo, meta: dict):
    # Yahoo's currentTradingPeriod may already refer to the next trading day.
    # Resolve the calendar and UTC offset for the observations themselves.
    if day.weekday() >= 5:
        return None
    if zone == NY:
        opening = datetime.combine(day, time(9, 30), zone)
        closing = session_close(day) if supports_year(day.year) else datetime.combine(day, time(16), zone)
        if closing is None:
            return None
    else:
        opening = datetime.combine(day, time(9), zone)
        closing = datetime.combine(day, time(13, 30), zone)
    start, end = int(opening.timestamp()), int(closing.timestamp())
    regular = (meta.get('currentTradingPeriod') or {}).get('regular') or {}
    close = regular.get('end')
    if regular.get('start') == start and type(close) is int and start < close < end:
        end = close
    return start, end


def _price(value):
    return type(value) in (int, float) and 0 < value <= 1e9


def _parse(result, market, symbol, provider_symbol, fetched_at):
    meta = result['meta']
    zone, currency = (NY, 'USD') if market == 'US' else (_TAIPEI, 'TWD')
    if (meta['symbol'] != provider_symbol or meta['exchangeTimezoneName'] != zone.key
            or meta['currency'] != currency or meta['dataGranularity'] != '1m'
            or meta['instrumentType'] not in ('EQUITY', 'ETF')):
        raise ChartUnavailable
    stamps = result['timestamp']
    quote, = result['indicators']['quote']
    if not isinstance(stamps, list) or not 0 < len(stamps) <= 1500:
        raise ChartUnavailable
    fields = [quote[name] for name in ('open', 'high', 'low', 'close')]
    volumes = quote.get('volume')
    fields.append(volumes if volumes is not None else [None] * len(stamps))
    if any(not isinstance(column, list) or len(column) != len(stamps) for column in fields):
        raise ChartUnavailable

    sessions = {}
    minutes = {}
    for stamp, opening, high, low, close, volume in zip(stamps, *fields):
        if type(stamp) is not int or not 0 < stamp <= fetched_at:
            continue
        if (not all(_price(v) for v in (opening, high, low, close))
                or not low <= min(opening, close) <= max(opening, close) <= high):
            continue
        day = datetime.fromtimestamp(stamp, zone).date()
        if day not in sessions:
            sessions[day] = _session(day, zone, meta)
        bounds = sessions[day]
        if not bounds or not bounds[0] <= stamp <= bounds[1]:
            continue
        if type(volume) is not int or not 0 <= volume <= 10**15:
            volume = None
        # A final quote may have seconds or be stamped exactly at the close.
        # Keep the latest actual observation per minute, without filling gaps.
        minute = stamp // 60
        if minute not in minutes or stamp >= minutes[minute].time:
            minutes[minute] = IntradayBar(time=stamp, open=opening, high=high, low=low,
                                          close=close, volume=volume)
    if not minutes:
        raise ChartUnavailable
    latest = minutes[max(minutes)].time
    day = datetime.fromtimestamp(latest, zone).date()
    start, end = sessions[day]
    bars = [bar for _, bar in sorted(minutes.items()) if start <= bar.time <= end]
    previous = meta.get('chartPreviousClose', meta.get('previousClose'))
    return IntradayRead(market=market, symbol=symbol, provider_symbol=provider_symbol,
                        currency=currency, timezone=zone.key, session_date=day,
                        session_start=start, session_end=end, as_of=latest, fetched_at=fetched_at,
                        previous_close=previous if _price(previous) else None, bars=bars)


def _fetch(market, symbol, provider_symbol):
    global _blocked_until
    with _lock:
        if monotonic() < _blocked_until:
            raise ChartUnavailable
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(
                'https://query1.finance.yahoo.com/v8/finance/chart/' + provider_symbol,
                params={'interval': '1m', 'range': '1d', 'includePrePost': 'false'},
                headers={'User-Agent': 'Mozilla/5.0 (compatible; MME/1.0)'},
                timeout=(3, 6), allow_redirects=False)
        if response.status_code in (403, 429):
            with _lock:
                _blocked_until = monotonic() + 120
        if response.status_code not in (200, 404):
            raise ChartUnavailable
        chart = response.json()['chart']
        if (chart.get('error') or {}).get('code') == 'Not Found':
            raise SymbolNotFound
        if chart.get('error') or response.status_code != 200:
            raise ChartUnavailable
        result, = chart['result']
        return _parse(result, market, symbol, provider_symbol, int(unix_time()))
    except (requests.RequestException, OSError, LookupError, ValueError, TypeError, AttributeError, OverflowError) as exc:
        raise ChartUnavailable from exc


def _latest(market, symbol, provider_symbol):
    now = int(unix_time())
    local = None
    if market == 'TW' and taiwan_intraday.market_window(now):
        result = taiwan_intraday.read(provider_symbol, now)
        if result is not None:
            try:
                local = _parse(result, market, symbol, provider_symbol, int(unix_time()))
            except ChartUnavailable:
                pass
            else:
                local.source = 'Yahoo 股市'
                if local.fetched_at - local.as_of < 180:
                    return local
    # Compare complete series; never splice volumes or partial candles across feeds.
    try:
        standard = _fetch(market, symbol, provider_symbol)
    except ChartUnavailable:
        if local is None:
            raise
        return local
    return local if local and local.as_of >= standard.as_of else standard


class _Snapshot:
    def __init__(self):
        self.lock = Lock()
        self.refresh_at = 0.0
        self.stale_until = 0.0
        self.chart: IntradayRead | None = None
        self.failure = None

    def refresh(self, market, symbol, candidates):
        for provider_symbol in candidates:
            try:
                incoming = _latest(market, symbol, provider_symbol)
            except SymbolNotFound:
                self.failure = SymbolNotFound
                continue
            except ChartUnavailable:
                self.failure = ChartUnavailable
                break
            if (self.chart and self.chart.as_of > incoming.as_of
                    and monotonic() < self.stale_until):
                # A temporary fallback to a delayed feed must not rewind a chart.
                self.failure = ChartUnavailable
                break
            self.chart = incoming
            self.failure = None
            self.stale_until = monotonic() + _STALE_SECONDS
            break
        self.refresh_at = monotonic() + _CACHE_SECONDS


@lru_cache(maxsize=128)
def _snapshot(candidates):
    return _Snapshot()


def read_chart(market: str, symbol: str, venue: str | None) -> IntradayRead:
    candidates = _provider_symbols(market, symbol, venue)
    with _lock:
        entry = _snapshot(candidates)
    # Coalesce refreshes even when several members open the same chart.
    with entry.lock:
        if monotonic() >= entry.refresh_at:
            entry.refresh(market, symbol, candidates)
        if entry.failure:
            if entry.chart is None or monotonic() >= entry.stale_until or entry.failure is SymbolNotFound:
                raise entry.failure
            return entry.chart.model_copy(update={
                'warning': f'{entry.chart.source} 未取得更新行情，顯示上次取得的分時快取，請留意資料時間。'})
        return entry.chart
