"""Observe support on confirmed Taiwan daily bars without sending holding codes upstream."""
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.services.market import daily_data_readiness
from backend.services.backtests.backtest_preflight import complete_prices
from backend.services.market.daily_data_readiness import DailyDataReadiness, confirmed_daily_source
from backend.services.market.trading_calendar_service import TradingCalendarServiceError

LOOKBACK = 20


def _unknown(name, explanation):
    return dict(name=name, level='unknown', status='資料待確認', explanation=explanation,
                as_of=None, close=None, support=None, prices=[])


def _observe(name, bars, now, cutoff):
    if not bars:
        return _unknown(name, '本機缺少近期日線，請先補齊行情。')
    window = bars[-(LOOKBACK + 1):]
    readiness = DailyDataReadiness()
    check = readiness.assess(window, minimum_history=LOOKBACK + 1, requested_end=cutoff, now=now)
    if not check.ready:
        if check.status == 'calendar_unavailable':
            return _unknown(name, '交易日曆尚未確認，暫不判斷支撐。')
        if check.status == 'stale':
            return _unknown(name, f'缺少 {check.expected_data_date} 日線，請先更新行情。')
        if check.status == 'insufficient_history':
            return _unknown(name, f'需最新收盤及之前 {LOOKBACK} 個交易日的完整日線。')
        return _unknown(name, check.reason)

    try:
        for bar in window:
            if not readiness.calendar.is_trading_day(bar.trade_date) or not confirmed_daily_source(bar, now):
                return _unknown(name, f'{bar.trade_date} 日線尚未確認。')
            if not complete_prices(bar) or not bar.volume or bar.trading_status not in (None, 'tradable'):
                return _unknown(name, f'{bar.trade_date} 價量異常或暫停交易，無法判斷支撐。')
    except TradingCalendarServiceError:
        return _unknown(name, '交易日曆尚未確認，暫不判斷支撐。')

    latest = window[-1]
    support = min(bar.low_price for bar in window[:-1])
    below = latest.close_price < support
    return dict(name=name, level='warning' if below else 'normal',
                status='收盤跌破支撐' if below else '未跌破支撐',
                as_of=latest.trade_date.isoformat(), close=latest.close_price, support=support,
                explanation=f'收盤價 {latest.close_price:g} {"低於" if below else "未低於"}前 {LOOKBACK} 個交易日最低價 {support:g}。',
                prices=[bar.close_price for bar in window])


def holding_technicals(db, codes: list[str]) -> dict[str, dict]:
    """Read the latest eligible close and preceding lows for all requested symbols in one query."""
    if not codes:
        return {}
    now = daily_data_readiness.market_now()
    cutoff = now.date() - timedelta(days=now.time() < DailyDataReadiness.SOURCE_EXPECTED_TIME)
    names = dict.fromkeys(codes)
    histories = defaultdict(list)
    rows = db.execute(
        select(Stock.code, Stock.name, DailyPrice)
        .outerjoin(DailyPrice, (DailyPrice.stock_id == Stock.id) &
                   DailyPrice.trade_date.between(cutoff - timedelta(days=65), cutoff))
        .where(Stock.code.in_(codes))
        .order_by(Stock.code, DailyPrice.trade_date)
    )
    for code, name, bar in rows:
        names[code] = name
        if bar is not None:
            histories[code].append(bar)
    return {code: _observe(name or code, histories[code], now, cutoff) for code, name in names.items()}
