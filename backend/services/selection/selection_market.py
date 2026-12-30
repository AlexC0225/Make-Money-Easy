"""A shared, read-only panel for the daily shortlist and chronological replay."""
from calendar import monthrange
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import logging
import re
import sqlite3

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models.stock import Stock
from backend.services.market import daily_data_readiness
from backend.services.evidence import listed_disclosures, listed_income, listed_revenue, research_archive
from backend.services.market.daily_panel import MarketUnavailable, bars as _bars, sessions as _sessions
from backend.services.research.research_qualification import TURNOVER_DAYS, is_liquid_day, listed_stock
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.strategies.classic import STRATEGIES


MIN_LOOKBACK = min(s.minimum_required_history for s in STRATEGIES.values())
LOOKBACK = max(s.minimum_required_history for s in STRATEGIES.values())
TAIPEI = listed_disclosures.TAIPEI
logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _Edition:
    published: date
    fetched: datetime
    report: dict

    def decorate(self, row, period=None):
        return dict(row, published=self.published.isoformat(), fetched_at=self.fetched.isoformat(),
                    source=self.report['source'], period=period)


def _archive(feed, source, start, now):
    """Read each distinct payload once, including a correction followed by a reversion."""
    path = research_archive.ARCHIVE_DIR / f'{feed}.sqlite3'
    if not path.is_file():
        return []
    bounds = (start.isoformat(), now.date().isoformat(),
              now.astimezone(timezone.utc).isoformat(timespec='microseconds'))
    where = 'published BETWEEN ? AND ? AND fetched_at <= ?'
    editions = []
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
            db.execute('BEGIN')
            reports = {}
            for digest, content in db.execute(f'''SELECT digest, content FROM reports WHERE digest IN
                    (SELECT digest FROM observations WHERE {where})''', bounds):
                report = json.loads(content)
                if (report['source'] == source and isinstance(report['rows'], list)
                        and all(isinstance(r, dict) and isinstance(r.get('symbol'), str)
                                for r in report['rows'])):
                    reports[digest] = report
            for published, stamp, digest in db.execute(f'''SELECT published, fetched_at, digest
                    FROM observations WHERE {where} ORDER BY published DESC, fetched_at DESC, id DESC''', bounds):
                fetched = datetime.fromisoformat(stamp)
                day = date.fromisoformat(published)
                if (digest in reports and fetched.tzinfo and fetched <= now
                        and day <= fetched.astimezone(TAIPEI).date()):
                    editions.append(_Edition(day, fetched, reports[digest]))
    except (sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        logger.warning('TWSE %s archive unavailable (%s)', feed, type(exc).__name__)
        return []
    return editions


def _visible(editions, day):
    # Upper bound "now" was already applied at read time. In a replay a report
    # first archived after Taipei midnight cannot enter the preceding close.
    seen = set()
    for edition in editions:
        if edition.published not in seen and edition.fetched.astimezone(TAIPEI).date() <= day:
            seen.add(edition.published)
            yield edition


def _previous_month(day):
    return (day.replace(day=1) - timedelta(days=1)).replace(day=1)


def _income_period(report):
    # The original archive retained the validated fiscal identifiers only in
    # listed_income._company's text. Never infer them from the fetch date.
    period = report.get('period')
    if not period:
        match = re.search(r'（([0-9]{4}) 年度，季別 ([1-4])）', str(report['rows'][0].get('text', '')))
        if not match:
            return None
        period = f'{match[1]}-Q{match[2]}'
    if isinstance(period, str) and re.fullmatch(r'[1-9][0-9]{3}-Q[1-4]', period):
        return period
    return None


def _financials(feed, editions, day):
    previous = _previous_month(day)
    oldest = _previous_month(previous) if day.day <= listed_revenue._GRACE_DAY else previous
    months = (previous.strftime('%Y-%m'), oldest.strftime('%Y-%m'))
    selected = None
    latest_period = ''
    for edition in _visible(editions, day):
        rows = edition.report['rows']
        if not rows:
            continue
        if feed == 'revenue':
            period = edition.report.get('period')
            if period not in months or period >= edition.published.strftime('%Y-%m'):
                continue
        else:
            if day - edition.published > timedelta(days=7):
                break
            period = _income_period(edition.report)
            if not period:
                continue
            year, month = int(period[:4]), 3 * int(period[-1])
            end = date(year, month, monthrange(year, month)[1])
            if not day - timedelta(days=185) <= end < edition.published:
                continue
        # A correction of an older period must not supersede the newer period.
        if period > latest_period:
            selected, latest_period = edition, period
    if selected is None:
        return {}
    return {row['symbol']: selected.decorate(row, latest_period) for row in selected.report['rows']}


def _announcements(editions, day):
    start = day - timedelta(days=6)
    events = defaultdict(dict)
    for edition in _visible(editions, day):
        if edition.published < start:
            break
        for row in edition.report['rows']:
            try:
                when = datetime.fromisoformat(row['announced_at'])
            except (TypeError, KeyError, ValueError):
                continue
            if (when.tzinfo and when <= edition.fetched and isinstance(row.get('subject'), str)
                    and start <= when.astimezone(TAIPEI).date() <= edition.published):
                events[row['symbol']].setdefault((when, row['subject']), edition.decorate(row))
    return {code: [items[key] for key in sorted(items, reverse=True)] for code, items in events.items()}


class SelectionMarket:
    def __init__(self, stocks, bars, dates, now):
        self.bars = bars
        self.dates = dates
        self.universe_size = len(stocks)
        self._names = {s.code: (s.name, s.industry) for s in stocks.values()}
        self._days = list(bars)
        self._revenue = _archive('revenue', listed_revenue.SOURCE, _previous_month(dates[0]), now)
        self._income = _archive('income', listed_income.SOURCE, dates[0] - timedelta(days=7), now)
        self._disclosures = _archive('disclosures', listed_disclosures.SOURCE, dates[0] - timedelta(days=6), now)

    def eligible(self, day: date) -> dict:
        end = self._days.index(day) + 1
        if end < MIN_LOOKBACK:
            return {}
        history = [self.bars[d] for d in self._days[max(0, end - LOOKBACK):end]]
        result = {}
        for code, bar in self.bars[day].items():
            if not is_liquid_day(bar):
                continue
            # A gap resets only that symbol. Shorter rules can still run.
            window = []
            for prices in reversed(history):
                if code not in prices:
                    break
                window.append(prices[code])
            if len(window) >= MIN_LOOKBACK and all(is_liquid_day(item) for item in window[:TURNOVER_DAYS]):
                window.reverse()
                name, industry = self._names[code]
                result[code] = dict(name=name, industry=industry, bars=window)
        return result

    def reports(self, day: date) -> dict:
        return dict(revenue=_financials('revenue', self._revenue, day),
                    income=_financials('income', self._income, day),
                    disclosures=_announcements(self._disclosures, day))


def load_market(db: Session, sessions: int = 1) -> SelectionMarket:
    if sessions < 1:
        raise ValueError('至少需要一個交易日。')
    now = daily_data_readiness.market_now().astimezone(TAIPEI)
    stocks = {s.id: s for s in db.scalars(select(Stock).where(
        Stock.is_active.is_(True), Stock.market == 'TSEC').order_by(Stock.code)) if listed_stock(s)}
    if not stocks:
        raise MarketUnavailable('尚無啟用的上市普通股，請先同步股票主檔。')
    try:
        days = _sessions(db, stocks, sessions + LOOKBACK - 1, now)
    except TradingCalendarServiceError as exc:
        raise MarketUnavailable('無法核對證交所交易日，請稍後重試。') from exc
    if not days:
        raise MarketUnavailable('查無已確認的交易日。')
    bars = _bars(db, stocks, days, now)
    if not bars[days[-1]]:
        raise MarketUnavailable(f'尚無截至 {days[-1]} 的已確認收盤資料，請先同步行情。')
    # Keep the latest close available to explain zero eligibility during initial backfill.
    dates = days[MIN_LOOKBACK - 1:][-sessions:] or days[-1:]
    return SelectionMarket(stocks, bars, dates, now)
