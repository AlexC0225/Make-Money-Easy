"""Trading sessions and confirmed daily bars shared by coverage and stock selection."""
from calendar import monthrange
from datetime import date, timedelta
from math import isfinite

from sqlalchemy import select

from backend.db.models.market_data import DailyPrice
from backend.db.models.market_report import MarketReportDay, MarketReportMonth
from backend.services.market.daily_data_readiness import DailyDataReadiness, confirmed_daily_source, source_time
from backend.services.market.trading_calendar_service import TradingCalendarService
from backend.services.research.research_qualification import bar_issue
from backend.services.research.validation_market import ValidationBar


class MarketUnavailable(Exception):
    pass


def _reported_days(db, start, cutoff, now):
    # A successful close import can precede the next refresh of the month file.
    rows = db.execute(select(MarketReportDay.trade_date, MarketReportDay.fetched_at.label('source_fetched_at'))
                      .where(MarketReportDay.trade_date.between(start, cutoff)))
    return {row.trade_date for row in rows if confirmed_daily_source(row, now)}


def sessions(db, ids, count, now, *, local_only=False):
    cutoff = now.date() - timedelta(days=now.time() < DailyDataReadiness.SOURCE_EXPECTED_TIME)
    start = cutoff - timedelta(days=3 * count)
    observed = set(db.scalars(select(DailyPrice.trade_date).distinct().where(
        DailyPrice.stock_id.in_(ids), DailyPrice.trade_date.between(start, cutoff))))
    if not observed:
        raise MarketUnavailable('尚無近期上市股票日線，請先同步收盤資料。')

    # FMTQIK receipts cover a past month only when fetched after month-end.
    # A partial month says nothing about closures beyond its last reported day.
    receipts = {}
    for receipt in db.scalars(select(MarketReportMonth).where(
            MarketReportMonth.month.between(start.replace(day=1), cutoff))):
        fetched = source_time(receipt.fetched_at, now)
        month = receipt.month
        if not fetched or fetched > now or not receipt.sessions:
            continue
        try:
            days = {date.fromisoformat(value) for value in receipt.sessions}
        except (ValueError, TypeError):
            continue
        if any(d.replace(day=1) != month or d.weekday() >= 5 or d > fetched.date() for d in days):
            continue
        last = month.replace(day=monthrange(month.year, month.month)[1])
        receipts[month] = (last if fetched.date() > last else max(days), days)

    calendar = TradingCalendarService()
    reported = None
    cursor = cutoff
    earliest = min(observed)
    dates = []
    while len(dates) < count and cursor >= earliest:
        missing = []
        while len(dates) < count and cursor >= earliest:
            day = cursor
            cursor -= timedelta(days=1)
            if day.weekday() >= 5:
                continue
            receipt = receipts.get(day.replace(day=1))
            if receipt and day <= receipt[0]:
                if day in receipt[1]:
                    dates.append(day)
                continue
            if local_only:
                # Without a local closure receipt, leave missing weekdays as gaps.
                # Never request a holiday calendar during a watchlist read.
                dates.append(day)
                continue
            if reported is None:
                reported = _reported_days(db, earliest, cutoff, now)
            if day in reported:
                dates.append(day)
            elif calendar.is_trading_day(day):
                dates.append(day)
                if day not in observed:
                    missing.append(day)
        if missing:
            closed = calendar.confirmed_closures(missing)
            dates = [day for day in dates if day not in closed]
    return dates[::-1]


def bars(db, stocks, dates, now, *, rejections=None, price_only=False):
    result = {day: {} for day in dates}
    query = select(
        DailyPrice.stock_id, DailyPrice.trade_date, DailyPrice.open_price, DailyPrice.high_price,
        DailyPrice.low_price, DailyPrice.close_price, DailyPrice.volume, DailyPrice.turnover,
        DailyPrice.trading_status, DailyPrice.source_fetched_at,
    ).where(DailyPrice.stock_id.in_(stocks), DailyPrice.trade_date.in_(dates)).execution_options(yield_per=5000)
    # A TWSE report normally has one source timestamp for all stocks. Keep
    # exceptions independent even if a stock was re-imported separately.
    confirmed = {}
    for row in db.connection().execute(query):
        stock_id, day, opening, high, low, close, volume, turnover, status, fetched = row
        key = day, fetched
        if key not in confirmed:
            confirmed[key] = confirmed_daily_source(row, now)
        code = stocks[stock_id].code
        if price_only and confirmed[key]:
            # The replay checks the open separately. An unusable close can invalidate
            # this evening's signal but cannot retrospectively cancel an opening fill.
            if status in (None, 'tradable') and volume and volume > 0 and isfinite(volume):
                values = (v if v is not None and isfinite(v) else None
                          for v in (opening, high, low, close, volume, turnover))
                result[day][code] = ValidationBar(day, *values, status)
            continue
        bar = ValidationBar(day, opening, high, low, close, volume, turnover, status)
        reason = bar_issue(bar) if confirmed[key] else '缺少有效的收盤後來源確認'
        if not reason:
            result[day][code] = bar
            continue
        if rejections is not None:
            rejections[day, code] = reason
    return result
