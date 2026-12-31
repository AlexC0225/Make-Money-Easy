"""Bounded, restartable TWSE and TPEx maintenance, newest sessions first.

Use a dedicated session. A source request never holds a DB transaction open,
and an individual report and its receipt commit together.
"""

from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from time import monotonic
from typing import NamedTuple
from uuid import uuid4

import twstock
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db.models.market_data import DailyPrice
from backend.db.models.market_report import MarketReportDay, MarketReportMonth, TpexReportDay, TpexReportMonth
from backend.db.models.portfolio import Position
from backend.db.models.stock import Stock
from backend.db.models.watchlist import WatchlistItem
from backend.services.market import daily_data_readiness, market_transfers
from backend.services.market.daily_data_readiness import DailyDataReadiness
from backend.services.market.instrument_currency import is_foreign_etf
from backend.services.operations.sync_progress_service import SyncProgressService, SyncProgressState
from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError
from backend.services.market.twstock_client import TwStockClient, TwStockClientError


def _utc(value: datetime) -> datetime:
    # SQLite returns naive timestamps for the UTC values we store.
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _listing_date(code: str) -> date:
    start = getattr(twstock.codes.get(code), 'start', '')
    try:
        return date.fromisoformat(start.replace('/', '-'))
    except (AttributeError, ValueError):
        # With unknown metadata only the exchange can establish coverage.
        return date.min


class _Target(NamedTuple):
    stock_id: int
    first: date
    until: date = date.max

    def includes(self, day):
        return self.first <= day < self.until


class ListedHistoryService:
    MAX_MONTH_SCANS = 6
    MAX_SECONDS = 105

    def __init__(self, session: Session, twstock_client: TwStockClient, *, executor_role='scheduler', market='TSEC'):
        self.market = market
        self.job_name, self.day_model, self.month_model = {
            'TSEC': ('sync-listed-history', MarketReportDay, MarketReportMonth),
            'OTC': ('sync-otc-history', TpexReportDay, TpexReportMonth),
        }[market]
        self.db = session
        self.client = twstock_client
        self.progress = SyncProgressService(executor_role)
        self.insert = sqlite_insert if session.get_bind().dialect.name == 'sqlite' else pg_insert
        self.other_codes: list[str] = []
        self.listed: dict[str, _Target] = {}

    def _load_targets(self):
        # Bootstrap without waiting for the 06:00 task. Do not reactivate disabled
        # securities. The regular metadata sync remains responsible for updates.
        universe = {item['code']: item for item in self.client.list_stock_universe()}
        transfers = {}
        if any(item['market'] == 'OTC' for item in universe.values()):
            transfers = market_transfers.listing_dates(self.client, daily_data_readiness.market_now())
        known = set(self.db.scalars(select(Stock.code)))
        missing = [item for code, item in universe.items() if code not in known]
        if missing:
            self.db.execute(self.insert(Stock).on_conflict_do_nothing(index_elements=['code']), missing)
        watched = set(self.db.scalars(select(WatchlistItem.stock_id)))
        watched.update(self.db.scalars(select(Position.stock_id).where(Position.quantity > 0)))
        self.listed.clear()
        self.other_codes.clear()
        for stock in self.db.scalars(select(Stock).order_by(Stock.code)):
            if not stock.is_active or is_foreign_etf(stock.code):
                continue
            # Daily data serves charts and individual research too. Entry
            # qualification remains separate and limited to listed stocks.
            venue = universe.get(stock.code, {}).get('market')
            if stock.market in ('TSEC', 'OTC') and stock.market == venue:
                first = _listing_date(stock.code)
                transfer = transfers.get((stock.code, stock.name)) if venue == 'OTC' else None
                if transfer and transfer > first:
                    self.listed[stock.code] = (_Target(stock.id, transfer) if self.market == 'TSEC'
                                               else _Target(stock.id, first, transfer))
                elif stock.market == self.market:
                    self.listed[stock.code] = _Target(stock.id, first)
            elif self.market == 'TSEC' and stock.id in watched:
                # Unclassified watchlist instruments still use monthly history.
                self.other_codes.append(stock.code)
        self.db.commit()

    def _sessions(self, month, receipt, now):
        """Use actual exchange sessions, never project weekdays into missing data."""
        if receipt.fetched_at:
            fetched = _utc(receipt.fetched_at).astimezone(now.tzinfo)
            if (fetched.date().replace(day=1) > month or now - fetched < timedelta(hours=1)):
                return [date.fromisoformat(value) for value in receipt.sessions]
        self.db.commit()
        self.client._acquire_twse_slot()
        try:
            sessions = sorted(TradingCalendarService()._get_reported_sessions(month.year, month.month))
        except TradingCalendarServiceError:
            receipt.retry_after = _utc(now + timedelta(minutes=15))
            self.db.add(receipt)
            self.db.commit()
            raise
        receipt.sessions = [day.isoformat() for day in sessions if day <= now.date()]
        receipt.fetched_at = _utc(now)
        receipt.retry_after = None
        receipt.checked_at = None
        self.db.add(receipt)
        self.db.commit()
        return sessions

    def _needed_days(self, days, now):
        if not days:
            return []
        earliest = {day: datetime.combine(day, DailyDataReadiness.SOURCE_EXPECTED_TIME, now.tzinfo)
                    for day in days}
        covered = {day: set() for day in days}
        rows = self.db.execute(select(
            DailyPrice.trade_date, DailyPrice.stock_id, DailyPrice.source_fetched_at,
        ).where(
            DailyPrice.trade_date.in_(days), DailyPrice.stock_id.in_([v.stock_id for v in self.listed.values()]),
            DailyPrice.open_price > 0, DailyPrice.low_price > 0,
            DailyPrice.high_price >= DailyPrice.open_price, DailyPrice.high_price >= DailyPrice.close_price,
            DailyPrice.low_price <= DailyPrice.open_price, DailyPrice.low_price <= DailyPrice.close_price,
            DailyPrice.volume >= 0, DailyPrice.turnover >= 0, DailyPrice.source_fetched_at.is_not(None),
        ))
        for day, stock_id, fetched in rows:
            confirmed_at = _utc(fetched)
            if confirmed_at <= now and (confirmed_at >= earliest[day] or now < earliest[day]):
                covered[day].add(stock_id)
        receipts = {r.trade_date: r for r in self.db.scalars(
            select(self.day_model).where(self.day_model.trade_date.in_(days)))}
        needed = []
        for day in sorted(days, reverse=True):
            receipt = receipts.get(day)
            unavailable = set()
            if receipt and receipt.retry_after and _utc(receipt.retry_after) > now:
                if receipt.failures:
                    continue
                unavailable = set(receipt.unavailable_codes)
            elif receipt and not receipt.failures and receipt.retry_after is None:
                unavailable = set(receipt.unavailable_codes)
            gaps = {code for code, target in self.listed.items()
                    if target.includes(day) and target.stock_id not in covered[day] and code not in unavailable}
            if gaps:
                needed.append((day, gaps))
            elif receipt and receipt.retry_after and _utc(receipt.retry_after) <= now:
                # Another importer already closed this gap. Retire the retry or
                # the month would remain at the front of every bounded sweep.
                receipt.retry_after = None
                receipt.failures = 0
                receipt.unavailable_codes = []
        return needed

    def _plan(self, start, end, limit, now, background):
        months = [date(year, month, 1) for year, month in self.client._iter_months(start, end)]
        receipts = {item.month: item for item in self.db.scalars(
            select(self.month_model).where(self.month_model.month.between(months[0], months[-1])))}
        retries = {day.replace(day=1) for day in self.db.scalars(
            select(self.day_model.trade_date).where(
                self.day_model.trade_date.between(start, end), self.day_model.retry_after <= _utc(now)))}
        # Only skip a recently scanned complete month in the periodic sweep.
        # Adding a security, a holding or an earlier listing date invalidates the skip.
        scope = sha256(repr(self.listed).encode()).hexdigest()
        planned = []
        scans = 0
        for month in reversed(months):
            receipt = receipts.get(month) or self.month_model(month=month)
            last = month.replace(day=monthrange(month.year, month.month)[1])
            complete_month = start <= month and last < end
            if (background and complete_month and month not in retries
                    and receipt.checked_scope == scope and receipt.checked_at
                    and now - _utc(receipt.checked_at) < timedelta(hours=12)):
                continue
            if receipt.retry_after and _utc(receipt.retry_after) > now:
                continue
            scans += 1
            try:
                sessions = self._sessions(month, receipt, now)
            except TradingCalendarServiceError as exc:
                planned.append((month, set(), str(exc)))
                break
            days = [day for day in sessions if start <= day <= end]
            needed = self._needed_days(days, now)
            planned.extend((day, gaps, None) for day, gaps in needed)
            if background and complete_month and not needed:
                receipt.checked_at = _utc(now)
                receipt.checked_scope = scope
            self.db.commit()
            if len(planned) >= limit or (background and scans >= self.MAX_MONTH_SCANS):
                break
        return planned[:limit]

    def _upsert_prices(self, prices, fetched):
        # Preserve known trading_status. A missing OHLC must not erase or
        # re-confirm an older price, and a delayed fetch must not win a race.
        complete, partial = [], []
        for code, price in prices.items():
            values = price.model_dump(exclude={'trading_status'})
            valid = all(value is not None for value in values.values())
            values.update(stock_id=self.listed[code].stock_id, source_fetched_at=_utc(fetched))
            (complete if valid else partial).append(values)
        key = ['stock_id', 'trade_date']
        statement = self.insert(DailyPrice.__table__)
        if complete:
            columns = ['open_price', 'high_price', 'low_price', 'close_price', 'volume',
                       'turnover', 'transaction_count', 'source_fetched_at']
            self.db.execute(statement.on_conflict_do_update(
                index_elements=key, set_={name: statement.excluded[name] for name in columns},
                where=or_(DailyPrice.source_fetched_at.is_(None),
                          DailyPrice.source_fetched_at <= statement.excluded.source_fetched_at,
                          DailyPrice.source_fetched_at > _utc(daily_data_readiness.market_now())),
            ), complete)
        if partial:
            self.db.execute(statement.on_conflict_do_nothing(index_elements=key), partial)
        return {item['stock_id'] for item in complete}

    def _ingest(self, day, gaps):
        expected = {code for code, target in self.listed.items() if target.includes(day)}
        self.db.commit()
        # Timestamp the request conservatively if it straddles the 18:00 cutoff.
        fetched = daily_data_readiness.market_now()
        fetch = self.client.get_otc_market_report if self.market == 'OTC' else self.client.get_listed_market_report
        prices = fetch(day, expected)
        # Do not invalidate every stock's retained analysis when repairing one symbol.
        complete = self._upsert_prices({code: price for code, price in prices.items() if code in gaps}, fetched)
        previous = self.db.get(self.day_model, day)
        unresolved = set(previous.unavailable_codes) - gaps if previous else set()
        missing = sorted(unresolved | {code for code in gaps if self.listed[code].stock_id not in complete})
        preliminary = fetched < datetime.combine(day, DailyDataReadiness.SOURCE_EXPECTED_TIME, fetched.tzinfo)
        # Absent securities and exchange '--' values are evidence of a gap, not
        # reasons to request the same report at every sweep.
        retry = None
        if missing and (fetched.date() - day).days <= 7:
            retry = fetched + timedelta(days=1)
        if preliminary:
            retry = datetime.combine(day, DailyDataReadiness.SOURCE_EXPECTED_TIME, fetched.tzinfo)
        self.db.merge(self.day_model(trade_date=day, fetched_at=_utc(fetched), failures=0,
                                     unavailable_codes=missing, retry_after=_utc(retry) if retry else None))
        self.db.commit()
        reason = None
        if preliminary:
            reason = '收盤資料為初步值，交易日 18:00 後會重新確認。'
        elif missing:
            reason = f'報表內有 {len(missing)} 檔缺價或未列出，保留缺口。' + '、'.join(missing[:10])
        return len(complete), reason

    def _record_failure(self, day):
        self.db.rollback()
        receipt = self.db.get(self.day_model, day) or self.day_model(trade_date=day)
        receipt.failures = (receipt.failures or 0) + 1
        delay = timedelta(minutes=min(360, 15 * 2 ** min(5, receipt.failures - 1)))
        now = daily_data_readiness.market_now()
        confirmation = datetime.combine(day, DailyDataReadiness.SOURCE_EXPECTED_TIME, now.tzinfo)
        retry = min(now + delay, confirmation) if now < confirmation else now + delay
        receipt.retry_after = _utc(retry)
        self.db.add(receipt)
        self.db.commit()

    def _run(self, plan, *, record_empty=False) -> SyncProgressState | None:
        if not plan and not record_empty:
            return None
        run_id = str(uuid4())
        self.progress.start_run(run_id, self.job_name, len(plan))
        if not plan:
            return self.progress.skip_run(run_id, '本輪沒有需抓取的收盤報表，行情已確認或仍在等待來源重試。')
        started = monotonic()
        try:
            for day, gaps, calendar_error in plan:
                if calendar_error:
                    self.progress.mark_code_failure(run_id, day.strftime('%Y-%m'), calendar_error)
                    continue
                key = day.isoformat()
                self.progress.set_current_code(run_id, key)
                try:
                    count, pending = self._ingest(day, gaps)
                except (TwStockClientError, ValueError) as exc:
                    self._record_failure(day)
                    self.progress.mark_code_failure(run_id, key, str(exc))
                    if isinstance(exc, TwStockClientError):
                        break  # Do not hammer a failing endpoint.
                else:
                    self.progress.mark_code_success(run_id, key, count, pending)
                if monotonic() - started >= self.MAX_SECONDS:
                    break
            if monotonic() - started >= self.MAX_SECONDS:
                # The time budget bounds one batch, other days remain eligible
                # for the next sweep. Keep failed requests visible as failures.
                state = self.progress.get_run(run_id)
                if not state.failed_codes:
                    self.progress.set_total(run_id, state.completed_codes)
            return self.progress.complete_run(run_id)
        except Exception as exc:
            self.db.rollback()
            self.progress.fail_run(run_id, str(exc))
            raise

    def sync_batch(self, start_date: date, end_date: date, *, limit: int | None = None,
                   background=False) -> SyncProgressState | None:
        """Check actual sessions in range. The returned job covers just this batch."""
        now = daily_data_readiness.market_now()
        latest = now.date() if now.time() >= DailyDataReadiness.SOURCE_EXPECTED_TIME else now.date() - timedelta(days=1)
        end_date = min(end_date, latest)
        if start_date > end_date:
            return None
        self._load_targets()
        if not self.listed:
            return None
        limit = get_settings().listed_history_batch_days if limit is None else limit
        if not 1 <= limit <= 60:
            raise ValueError('每次補資料的交易日數須在 1 至 60 之間。')
        plan = self._plan(start_date, end_date, limit, now, background)
        self.db.commit()
        return self._run(plan)

    def sync_close(self, day: date) -> SyncProgressState | None:
        """Called by the close job after checking the expected session."""
        self._load_targets()
        if not self.listed and self.market == 'OTC':
            return None
        pending = self._needed_days([day], daily_data_readiness.market_now())
        self.db.commit()
        return self._run([(day, gaps, None) for day, gaps in pending], record_empty=True)
