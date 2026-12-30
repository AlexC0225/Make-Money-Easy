"""Read a bounded, compact daily panel once. Streaks are strictly backward looking."""
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite

from sqlalchemy import select

from backend.db.models.market_data import DailyPrice
from backend.services.market import daily_data_readiness
from backend.services.market.daily_data_readiness import DailyDataReadiness, confirmed_daily_source
from backend.services.research.research_history import required_sessions
from backend.services.research.research_qualification import is_liquid_day
from backend.services.market.trading_calendar_service import TradingCalendarService
from backend.services.research.validation_universe import ValidationError


@dataclass(slots=True)
class ValidationBar:
    trade_date: date
    open_price: float | None
    high_price: float | None
    low_price: float | None
    close_price: float | None
    volume: int | None
    turnover: float | None
    trading_status: str | None
    valid_days: int = 0
    liquid_days: int = 0

    def complete(self):
        return (all(value is not None and isfinite(value) and value > 0
                    for value in (self.open_price, self.high_price, self.low_price, self.close_price))
                and self.low_price <= min(self.open_price, self.close_price)
                and self.high_price >= max(self.open_price, self.close_price)
                and self.volume is not None and self.volume >= 0)


def read_market(db, stocks, plan, minimum):
    now = daily_data_readiness.market_now()
    cutoff = min(plan.end_date, now.date() - timedelta(days=now.time() < DailyDataReadiness.SOURCE_EXPECTED_TIME))
    calendar = TradingCalendarService()
    through = DailyDataReadiness().expected_date(now, cutoff)
    if plan.start_date > through:
        raise ValidationError('目前尚無已完成的要求交易日。')
    by_id = {s.id: code for code, s in stocks.items()}
    observed = set(db.scalars(select(DailyPrice.trade_date).distinct().where(
        DailyPrice.stock_id.in_(by_id), DailyPrice.trade_date <= through)))
    if not observed:
        raise ValidationError(f'找不到可用行情。每檔至少需要 {minimum} 筆含訊號日的日線，請等候歷史補齊。')
    dates = required_sessions(plan.start_date, through, minimum - 1, calendar, observed)
    inside = [d for d in dates if plan.start_date <= d < plan.split_date]
    outside = [d for d in dates if d >= plan.split_date]
    if min(len(inside), len(outside)) < 2:
        raise ValidationError('樣本內與樣本外各需要至少兩個已完成的交易日，請調整期間或分界日。')
    ordinals = {day: index for index, day in enumerate(dates)}
    prices = {code: [] for code in stocks}
    query = select(
        DailyPrice.stock_id, DailyPrice.trade_date, DailyPrice.open_price, DailyPrice.high_price,
        DailyPrice.low_price, DailyPrice.close_price, DailyPrice.volume, DailyPrice.turnover,
        DailyPrice.trading_status, DailyPrice.source_fetched_at,
    ).where(DailyPrice.stock_id.in_(by_id), DailyPrice.trade_date.between(dates[0], through)).order_by(
        DailyPrice.stock_id, DailyPrice.trade_date).execution_options(yield_per=5000)
    for row in db.execute(query):
        day = row.trade_date
        if day not in ordinals or not confirmed_daily_source(row, now):
            continue
        prices[by_id[row.stock_id]].append(ValidationBar(*row[1:-1]))
    for bars in prices.values():
        previous = None
        for bar in bars:
            consecutive = previous and ordinals[bar.trade_date] == ordinals[previous.trade_date] + 1
            if bar.complete():
                bar.valid_days = 1 + (previous.valid_days if consecutive else 0)
                if is_liquid_day(bar):
                    bar.liquid_days = 1 + (previous.liquid_days if consecutive else 0)
            previous = bar

    return prices, [inside, outside], now
