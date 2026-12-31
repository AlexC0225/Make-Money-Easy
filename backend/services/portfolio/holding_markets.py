"""Batch reads of price and public event evidence, shared across the two accounts."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from math import isfinite

from sqlalchemy import select
import twstock

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.services.backtests.backtest_preflight import complete_prices
from backend.services.market import daily_panel, us_monitor
from backend.services.market.daily_data_readiness import confirmed_daily_source
from backend.services.market.instrument_currency import is_foreign_etf
from backend.services.market.market_events import market_events
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.market.us_daily import NY
from backend.services.research.research_qualification import listed_stock


@dataclass
class Evidence:
    source: str
    instrument_type: str | None = None
    expected: str | None = None
    bars: list = field(default_factory=list)
    previous: list = field(default_factory=list)
    issue: str | None = None
    event_scope: str = ''
    event_issue: str | None = None
    event_as_of: str | None = None
    events: list = field(default_factory=list)


def _usable(bar):
    return (bar is not None and complete_prices(bar) and bar.volume is not None
            and isfinite(bar.volume) and bar.volume > 0
            and getattr(bar, 'trading_status', None) in (None, 'tradable'))


def _suffix(bars):
    """Do not bridge a missing, invalid or suspended trading session."""
    result = []
    for bar in reversed(bars):
        if not _usable(bar):
            break
        result.append(bar)
    return result[::-1]


def load_tw_prices(db, stocks, evidence, now, lookback, *, local_only=False):
    if not stocks:
        return
    try:
        days = daily_panel.sessions(db, list(stocks), lookback, now, local_only=local_only)
    except daily_panel.MarketUnavailable:
        return
    except TradingCalendarServiceError:
        # Older calendars may be unavailable. Still check the shorter support window if possible.
        if lookback > 21:
            return load_tw_prices(db, stocks, evidence, now, 21, local_only=local_only)
        for stock in stocks.values():
            evidence[stock.code].issue = '台股交易日曆未確認。'
        return
    if not days:
        return
    observed = defaultdict(dict)
    for bar in db.scalars(select(DailyPrice).where(
            DailyPrice.stock_id.in_(stocks), DailyPrice.trade_date.in_(days))):
        if confirmed_daily_source(bar, now):
            observed[bar.stock_id][bar.trade_date] = bar
    for stock in stocks.values():
        row = evidence[stock.code]
        row.expected = days[-1].isoformat()
        series = [observed[stock.id].get(day) for day in days]
        row.bars = _suffix(series)
        if row.bars:
            row.issue = None
        else:
            row.issue = f'{row.expected} 缺少可確認且有成交的台股日線。'
            while series and not _usable(series[-1]):
                series.pop()
            row.previous = _suffix(series)


def _tw_events(codes, evidence, now):
    if not codes:
        return
    # One public, market-wide report. No holding codes or account data leave this process.
    try:
        report = market_events()
    except (OSError, ValueError):
        report = None
    for code in codes:
        row = evidence[code]
        row.event_scope = '近 7 天已收錄的上市公司重大訊息，可能遺漏公告。'
        if report and report.published:
            row.event_as_of = report.published.isoformat()
        if not report or not report.live_available or report.published != now.date():
            row.event_issue = '證交所重大訊息未取得今日資料，只列已收錄公告。'
        elif not getattr(report, 'archive_available', True):
            row.event_issue = '近期公告存檔不足，只列證交所最新一批。'
    if not report:
        return
    for event in report.rows:
        if event.symbol in codes:
            evidence[event.symbol].events.append(dict(
                text=event.subject, source=event.source, published=event.announced_at.date().isoformat(),
                key=event.announced_at.isoformat(), kind='重大訊息'))


def taiwan_evidence(db, symbols, now, lookback):
    if not symbols:
        return {}
    rows = {code: Evidence('本機台股日線', issue='無可確認的近期台股日線。') for code in symbols}
    stocks = {s.code: s for s in db.scalars(select(Stock).where(Stock.code.in_(symbols)))}
    active, listed = {}, set()
    for code, row in rows.items():
        stock = stocks.get(code)
        if is_foreign_etf(code):
            row.issue = '外幣計價 ETF 無法依台幣部位核對。'
        elif stock and stock.is_active:
            active[stock.id] = stock
        category = getattr(twstock.codes.get(code), 'type', None)
        if stock and listed_stock(stock):
            row.instrument_type = 'EQUITY'
            listed.add(code)
        elif 'ETF' in (category or '') or is_foreign_etf(code):
            row.instrument_type = 'ETF'
            row.event_issue = '上市公司重大訊息未涵蓋台股 ETF 基金公告。'
        else:
            if category == '股票':
                row.instrument_type = 'EQUITY'
            row.event_issue = '此標的不在已確認的上市公司重大訊息範圍。'
        row.event_scope = row.event_issue or ''
    load_tw_prices(db, active, rows, now, lookback)
    _tw_events(listed, rows, now)
    return rows


def us_evidence(symbols, now):
    if not symbols:
        return {}
    try:
        report = us_monitor.read_us_monitor(sorted(symbols), now=now)
    except (OSError, ValueError):
        report = {}
    expected = report.get('expected_date')
    today = now.astimezone(NY).date()
    rows = {}
    for code in symbols:
        data = report.get('stocks', {}).get(code) or {}
        row = rows[code] = Evidence(data.get('source') or '本機美股日線', expected=expected)
        row.instrument_type = data.get('kind')
        bars = _suffix(data.get('bars') or [])
        if (not data.get('issue') and bars and expected == data.get('as_of')
                and bars[-1].trade_date.isoformat() == expected and bars[-1].trade_date <= today):
            row.bars = bars
        else:
            row.issue = data.get('issue') or '美股最近一次收盤資料未確認。'
            previous = _suffix(data.get('last_bars') or [])
            if previous and previous[-1].trade_date <= today:
                row.previous = previous
        row.event_scope = data.get('event_scope') or '美股事件來源待核對。'
        if row.instrument_type == 'ETF':
            row.event_scope += '不含基金成分股個別公告。'
        row.event_issue = data.get('event_issue')
        row.event_as_of = data.get('event_as_of') or data.get('fetched_at')
        if not data.get('event_scope'):
            row.event_issue = row.event_issue or row.event_scope
        for event in data.get('events', []):
            day = date.fromisoformat(event['published'])
            if 0 <= (today - day).days < 7:
                row.events.append(dict(event, key=event['published']))
    return rows
