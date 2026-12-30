"""Comparable end-of-day observations for the active listed universe."""
from collections import defaultdict
from datetime import timedelta
from math import isfinite
from statistics import median

from sqlalchemy import func, select

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.services.market import daily_data_readiness
from backend.services.market.daily_data_readiness import DailyDataReadiness, confirmed_daily_source
from backend.services.research.research_qualification import listed_stock
from backend.services.market.trading_calendar_service import TradingCalendarService


def market_breadth(db):
    stocks = {s.id: s for s in db.scalars(select(Stock).where(Stock.is_active.is_(True))) if listed_stock(s)}
    now = daily_data_readiness.market_now()
    cutoff = now.date() - timedelta(days=now.time() < DailyDataReadiness.SOURCE_EXPECTED_TIME)
    expected = DailyDataReadiness().expected_date(now, cutoff)
    latest = db.scalar(select(func.max(DailyPrice.trade_date)).where(
        DailyPrice.stock_id.in_(stocks), DailyPrice.trade_date <= expected))
    result = dict(total=len(stocks), compared=0, expected=expected, as_of=None, previous=None,
                  up=0, flat=0, down=0, ma20_count=0, above_ma20=0, industries=[], turnover=None)
    if latest is None:
        return result
    calendar = TradingCalendarService()
    rows = db.execute(select(DailyPrice.stock_id, DailyPrice.trade_date, DailyPrice.close_price, DailyPrice.volume,
                             DailyPrice.turnover, DailyPrice.trading_status, DailyPrice.source_fetched_at)
                      .where(DailyPrice.stock_id.in_(stocks),
                             DailyPrice.trade_date.between(latest - timedelta(days=65), latest)))
    by_date = defaultdict(dict)
    for row in rows:
        if (not confirmed_daily_source(row, now)
                or not row.close_price or row.close_price <= 0 or not isfinite(row.close_price)
                or not row.volume or row.volume <= 0 or row.trading_status not in (None, 'tradable')):
            continue
        by_date[row.trade_date][row.stock_id] = row
    as_of = next((d for d in sorted(by_date, reverse=True) if calendar.is_trading_day(d)), None)
    if as_of is None:
        return result
    dates = [as_of - timedelta(days=n) for n in range(61) if calendar.is_trading_day(as_of - timedelta(days=n))]
    absent = [day for day in dates[:21] if day not in by_date and day >= min(by_date)]
    if absent:
        closed = calendar.confirmed_closures(absent)
        dates = [day for day in dates if day not in closed]
    previous = dates[1]
    result.update(as_of=as_of, previous=previous)
    groups = defaultdict(list)
    for stock_id, row in by_date[as_of].items():
        prior = by_date[previous].get(stock_id)
        if not prior:
            continue
        change = row.close_price / prior.close_price - 1
        result['up' if change > 0 else 'down' if change < 0 else 'flat'] += 1
        result['compared'] += 1
        if len(dates) >= 20 and all(stock_id in by_date[d] for d in dates[:20]):
            result['ma20_count'] += 1
            ma20 = sum(by_date[d][stock_id].close_price for d in dates[:20]) / 20
            result['above_ma20'] += int(row.close_price > ma20)
        stock = stocks[stock_id]
        turnover = row.turnover if row.turnover is not None and isfinite(row.turnover) and row.turnover >= 0 else None
        groups[(stock.industry or '').strip() or '未分類'].append((change, turnover))
    for industry, items in groups.items():
        values = [value for _, value in items if value is not None]
        result['industries'].append(dict(industry=industry, count=len(items),
            median_return=round(median(change for change, _ in items), 6),
            up=sum(change > 0 for change, _ in items),
            turnover=sum(values) if len(values) == len(items) else None))
    result['industries'].sort(key=lambda item: (-item['median_return'], item['industry']))
    if groups and all(group['turnover'] is not None for group in result['industries']):
        result['turnover'] = sum(group['turnover'] for group in result['industries'])
    return result
