"""Read-only, short-horizon screen. No per-symbol network calls on page loads."""
from collections import defaultdict
from datetime import datetime, timedelta
from math import isfinite
import re

from sqlalchemy import select
import twstock

from backend.db.models.stock import Stock
from backend.db.models.watchlist import ResearchExclusion, WatchlistItem
from backend.services.evidence import listed_disclosures, listed_revenue
from backend.services.market import daily_data_readiness, daily_panel, us_monitor
from backend.services.market.instrument_currency import is_foreign_etf
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.market.us_daily import NY
from backend.services.portfolio.research_scope import positions, us_watch
from backend.services.selection import selection_market as archive
from backend.services.selection.opportunity_signals import LOOKBACK, TPEX, TWSE, fingerprint, prioritize, research_candidate
from backend.services.selection.scenario_timing import entry_window


_MAJOR = re.compile(r'取得訂單|簽訂.*合約|重大契約|得標|營收|自結損益|合併案|併購|收購|重大投資|重大訊息說明記者會')
_COMPANY = re.compile(r'\b(earnings|revenue|merger|acquisition|guidance|contract|buyback|recall)\b', re.I)


def _revenue_changes(editions, today):
    current = archive._financials('revenue', editions, today)
    # Use the first day of an uninterrupted series of identical observations.
    # A new fetch of an unchanged monthly file is not a new catalyst.
    changed = {code: row['published'] for code, row in current.items()}
    stable = set(current)
    for edition in archive._visible(editions, today):
        if not stable or edition.report.get('period') != next(iter(current.values()))['period']:
            continue
        same = set()
        for item in edition.report['rows']:
            code = item['symbol']
            if code in stable and all(current[code].get(k) == item.get(k) for k in ('revenue', 'yoy', 'mom')):
                changed[code] = edition.published.isoformat()
                same.add(code)
        stable = same
    for code, row in current.items():
        if all(isinstance(row.get(k), (int, float)) and isfinite(row[k]) and row[k] > 0
               for k in ('yoy', 'mom')):
            yield code, dict(kind='營收雙增', day=changed[code], source=row['source'], fetched_at=row.get('fetched_at'),
                             text=f"{row['period']} 營收年增 {row['yoy']:.1%}、月增 {row['mom']:.1%}。")


def _events(now):
    today = now.date()
    revenue = archive._archive('revenue', listed_revenue.SOURCE, today - timedelta(days=42), now)
    disclosures = archive._archive('disclosures', listed_disclosures.SOURCE, today - timedelta(days=6), now)
    rows = defaultdict(list)
    for code, event in _revenue_changes(revenue, today):
        rows[code].append(event)
    for code, reports in archive._announcements(disclosures, today).items():
        for item in reports:
            if _MAJOR.search(item['subject']):
                day = datetime.fromisoformat(item['announced_at']).astimezone(archive.TAIPEI).date()
                rows[code].append(dict(kind='重大訊息', day=day.isoformat(), text=item['subject'][:300],
                                       source=item['source'], announced_at=item['announced_at'],
                                       fetched_at=item.get('fetched_at')))
    return rows, dict(revenue=revenue[0].published.isoformat() if revenue else None,
                      disclosures=disclosures[0].published.isoformat() if disclosures else None)


def taiwan_stocks(db):
    query = select(Stock).where(Stock.is_active.is_(True), Stock.market.in_(['TSEC', 'OTC']))
    return {s.id: s for s in db.scalars(query) if not is_foreign_etf(s.code)
              and getattr(twstock.codes.get(s.code), 'type', None) in ('股票', 'ETF')}


def _taiwan(db, now):
    issue = None
    stocks = taiwan_stocks(db)
    try:
        days = daily_panel.sessions(db, stocks, LOOKBACK + 2, now)
    except (daily_panel.MarketUnavailable, TradingCalendarServiceError):
        days = []
    panel = daily_panel.bars(db, stocks, days, now) if days else {}
    if not days or not panel[days[-1]]:
        issue = '無法核對台股最近收盤，僅檢查已收錄的事件。'
    elif len(days) <= LOOKBACK:
        issue = '台股連續日線不足 21 日。'
    events, releases = _events(now)
    opening = None
    count = 0
    rows = []
    for stock in stocks.values():
        code = stock.code
        bars = [panel[d].get(code) for d in days]
        valid = len(bars) > LOOKBACK and all(bars[-(LOOKBACK + 1):])
        count += valid
        row = research_candidate(code, stock.name, stock.market, bars,
                                 events.get(code, []) if stock.market == 'TSEC' else [],
                                 TWSE if stock.market == 'TSEC' else TPEX, now.date(), prices_ok=valid)
        if row:
            if row['scenario']:
                if opening is None:
                    opening = entry_window(days[-1], now)
                row['scenario'].update(opening)
                if opening['entry_status'] == 'elapsed':
                    row['next_check'] = '原訂開盤已過，查看後續追蹤或等待新訊號'
                elif opening['entry_status'] == 'unknown':
                    row['next_check'] = '等待確認下次開盤日期'
                row['revision'] = fingerprint([row['revision'], opening])
            rows.append(row)
    return rows, dict(total=len(stocks), checked=count, expected=days[-1].isoformat() if days else None,
                      as_of=next((day.isoformat() for day in reversed(days) if panel[day]), None),
                      issue=issue, **releases)


def _us(watched, now):
    try:
        cache = us_monitor.read_us_monitor(now=now)
    except (ValueError, OSError):
        cache = dict(movers_issue='未能讀取美股資料，無法評估異動。')
    symbols = watched | set(cache.get('movers', []))
    today = now.astimezone(NY).date()
    rows = []
    count = missing_events = 0
    for code in sorted(symbols):
        details = cache.get('stocks', {}).get(code)
        if not details:
            missing_events += 1
            continue
        missing_events += bool(details['event_issue'])
        series = details['bars']
        valid = bool(not details['issue'] and len(series) > LOOKBACK and
                     series[-1].trade_date.isoformat() == cache.get('expected_date'))
        count += valid
        events = [dict(kind='公司新聞待核對', day=e['published'], text=e['text'], source=e['source'])
                  for e in details['events'] if e['kind'] == 'news' and _COMPANY.search(e['text'])]
        row = research_candidate(code, details['name'], 'US', series, events, details['source'], today,
                                 prices_ok=valid)
        if row:
            rows.append(row)
    return rows, dict(total=len(symbols), checked=count, expected=cache.get('expected_date'),
                      as_of=cache.get('expected_date') if count else None, issue=cache.get('movers_issue'),
                      sources=cache.get('movers_sources', []), movers=len(cache.get('movers', [])),
                      event_gaps=missing_events, fetched_at=cache.get('fetched_at'))


def build_opportunities(db, user_id, owner, now=None):
    now = now or daily_data_readiness.market_now()
    tw_rows, tw = _taiwan(db, now)
    watched = us_watch(db, user_id)
    us_rows, us = _us(watched, now)
    watched.update(db.scalars(select(Stock.code).join(WatchlistItem).where(WatchlistItem.user_id == user_id)))
    held = positions(owner)
    excluded = set(db.scalars(select(Stock.code).join(ResearchExclusion)
                              .where(ResearchExclusion.user_id == user_id)))
    rows = [r for r in tw_rows + us_rows if not held or (r['currency'], r['code']) not in held]
    return dict(owner=owner, tw=tw, us=us, holdings_known=held is not None, **prioritize(rows, excluded, watched))
