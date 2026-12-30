"""Public US research for one requested ticker. No account or position data."""
from datetime import date, datetime
import os
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

import httpx

from backend.services.evidence import sec_evidence as sec

_NY = ZoneInfo('America/New_York')
_BASE = 'https://query1.finance.yahoo.com'
_QUARTER = {
    'quarterlyOperatingRevenue': '營業收入',
    'quarterlyGrossProfit': '毛利',
    'quarterlyOperatingIncome': '營業利益',
    'quarterlyNetIncome': '淨利',
}
_lock = Lock()
_cache = {}
_blocked_until = 0.0
_BAD_DATA = (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, OSError)


def _get(path, params):
    global _blocked_until
    if monotonic() < _blocked_until:
        return None
    try:
        response = httpx.get(_BASE + path, params=params, timeout=5, trust_env=False,
                             follow_redirects=False, headers={'User-Agent': 'Mozilla/5.0 (compatible; MME/1.0)'})
        if response.status_code in (403, 429):
            _blocked_until = monotonic() + 600
        if response.status_code == 200:
            return response.json()
    except (httpx.HTTPError, ValueError):
        pass
    return None


def _financials(symbol, now):
    # Provider dates identify quarters, not filing dates. Do not combine different
    # periods, currencies or segments, or fall back to an earlier quarter for one field.
    end = int(now.timestamp())
    data = _get(f'/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}',
                dict(symbol=symbol, type=','.join(_QUARTER), period1=end - 730 * 86400, period2=end))
    if not data or data['timeseries']['error']:
        return None
    periods = {}
    for series in data['timeseries']['result']:
        meta = series['meta']
        field, = meta['type']
        if meta['symbol'] != [symbol] or field not in _QUARTER:
            return None
        for row in series.get(field, []):
            if not row or row['periodType'] != '3M':
                continue
            day = date.fromisoformat(row['asOfDate'])
            if day > now.date():
                continue
            values = periods.setdefault(day, {})
            raw = row.get('reportedValue', {}).get('raw')
            if (row['currencyCode'] != 'USD' or type(raw) not in (int, float)
                    or not -1e16 < raw < 1e16 or int(raw) != raw):
                continue
            if field in values and values[field] != raw:
                return None
            values[field] = int(raw)
    if not periods:
        return None
    day = max(periods)
    latest = periods[day]
    revenue = 'quarterlyOperatingRevenue'
    if revenue not in latest or (now.date() - day).days > 365:
        return None
    text = f'{symbol} 單季營業收入 {latest[revenue]:,} USD。'
    for field, label in _QUARTER.items():
        if field != revenue and field in latest:
            text += f'同期{label} {latest[field]:,} USD。'
    prior = [v[revenue] for d, v in periods.items() if d.year == day.year - 1 and d.month == day.month
             and revenue in v]
    if len(prior) == 1:
        text += f'去年同期營業收入 {prior[0]:,} USD。'
    text += f'Yahoo Finance 財季標示日為 {day}。'
    return dict(kind='quarterly', published=day.isoformat(), text=text,
                source=f'https://finance.yahoo.com/quote/{symbol}/financials/')


def _trading_day(timestamp):
    if type(timestamp) is not int:
        raise ValueError
    return datetime.fromtimestamp(timestamp, _NY).date()


def _dividend(chart, day):
    # Dividend events are optional. An incomplete event must not invalidate
    # the close or cause us to label a previous payout as the most recent.
    dividends = {}
    try:
        for event in chart.get('events', {}).get('dividends', {}).values():
            ex_date = _trading_day(event['date'])
            if ex_date > day or (day - ex_date).days > 366:
                continue
            amount = event['amount']
            if (type(amount) not in (float, int) or not 0 < amount <= 1e6
                    or event.get('currency', 'USD') != 'USD'):
                return ''
            dividends.setdefault(ex_date, set()).add(amount)
    except _BAD_DATA:
        return ''
    if not dividends:
        return ''
    latest = max(dividends)
    if len(dividends[latest]) != 1:
        return ''
    amount, = dividends[latest]
    return f'最近一次可核對的除息日為 {latest}，每股配息 {amount} USD。'


def _market(symbol, chart, today, etf):
    timestamps = chart['timestamp']
    prices = chart['indicators']['quote'][0]['close']
    # A live daily candle may be partial. Keep only completed US days.
    days = [_trading_day(ts) for ts in timestamps]
    if len(days) != len(prices) or days != sorted(set(days)):
        return None
    complete = [(day, price) for day, price in zip(days, prices)
                if day < today and day.weekday() < 5 and price is not None]
    if not complete:
        return None
    day, price = complete[-1]
    if type(price) not in (float, int) or not 1e-8 <= price <= 1e9 or (today - day).days > 10:
        return None
    display = f'{price:,.2f}' if price >= 1 else f'{price:.8f}'.rstrip('0')
    text = f'{symbol} 收盤 {display} USD。{_dividend(chart, day)}Yahoo Finance 美東 {day} 日線。'
    return dict(kind='etf' if etf else 'market', published=day.isoformat(), text=text,
                source=f'https://finance.yahoo.com/quote/{symbol}/history/')


def _yahoo(symbol, now):
    payload = _get(f'/v8/finance/chart/{symbol}', dict(interval='1d', range='1y', events='div,splits'))
    chart = None
    etf = False
    if payload and not payload['chart']['error'] and payload['chart']['result']:
        chart, = payload['chart']['result']
        meta = chart['meta']
        if (meta['symbol'] != symbol or meta['currency'] != 'USD' or meta['exchangeTimezoneName'] != _NY.key
                or meta['instrumentType'] not in ('EQUITY', 'ETF')):
            return None
        etf = meta['instrumentType'] == 'ETF'
    if not etf:
        try:
            report = _financials(symbol, now)
            if report:
                return report
        except _BAD_DATA:
            pass
    if chart:
        return _market(symbol, chart, now.date(), etf)
    return None


def _public_report(symbol):
    # Bounded process-local cache. Sharing across accounts requires only a ticker.
    with _lock:
        now = datetime.now(_NY)
        entry = _cache.get(symbol)
        if entry and entry[0] > monotonic() and entry[1] == now.date():
            return entry[2].copy()
        try:
            doc = _yahoo(symbol, now)
        except _BAD_DATA:
            return None
        if doc:
            if len(_cache) >= 128:
                _cache.pop(next(iter(_cache)))
            _cache[symbol] = (monotonic() + 900, now.date(), doc.copy())
        return doc


def us_documents(symbol, issues):
    try:
        ticker = sec.us_ticker(symbol)
    except ValueError:
        issues.append('請確認美股代碼。')
        return []
    if os.getenv('MME_SEC_USER_AGENT', '').strip():
        try:
            docs = sec.sec_evidence(ticker)
            if docs:
                return docs
        except sec.SECUnavailable:
            pass
    doc = _public_report(ticker)
    if not doc:
        issues.append('請稍後重新讀取，或確認股票代碼。')
        return []
    if doc['kind'] == 'etf':
        issues.append('ETF 顯示行情與可核對的配息紀錄。')
    elif doc['kind'] == 'market':
        issues.append('未取得可核對的美元季度財務，僅列出行情資料。')
    elif (datetime.now(_NY).date() - date.fromisoformat(doc['published'])).days > 135:
        issues.append('這份財務資料距今已超過 135 天，可能尚未反映最新一季。')
    return [doc]
