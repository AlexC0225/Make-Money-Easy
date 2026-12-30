from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo

from backend.schemas.stock import DailyDataReadinessRead
from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError


def market_now() -> datetime:
    return datetime.now(ZoneInfo('Asia/Taipei'))


def source_time(value: datetime | None, now: datetime) -> datetime | None:
    if value is None:
        return None
    return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).astimezone(now.tzinfo)


def confirmed_daily_source(bar, now: datetime) -> bool:
    fetched = source_time(bar.source_fetched_at, now)
    cutoff = datetime.combine(bar.trade_date, DailyDataReadiness.SOURCE_EXPECTED_TIME, now.tzinfo)
    return fetched is not None and cutoff <= fetched <= now


class DailyDataReadiness:
    CLOSE_TIME = time(13, 30)
    SOURCE_EXPECTED_TIME = time(18)

    def __init__(self):
        self.calendar = TradingCalendarService()

    def expected_date(self, now: datetime, requested_end: date | None = None) -> date:
        candidate = now.date()
        if now.time() < self.CLOSE_TIME:
            candidate -= timedelta(days=1)
        if requested_end is not None:
            candidate = min(candidate, requested_end)
        for _ in range(370):
            if self.calendar.is_trading_day(candidate):
                return candidate
            candidate -= timedelta(days=1)
        raise TradingCalendarServiceError('No trading session found in calendar.')

    def assess(self, prices: list, *, minimum_history: int = 1, requested_end: date | None = None,
               start_date: date | None = None, for_execution: bool = False,
               now: datetime | None = None) -> DailyDataReadinessRead:
        now = now or market_now()
        latest = max((bar.trade_date for bar in prices if bar.trade_date <= now.date()), default=None)
        common = dict(checked_at=now, latest_data_date=latest)
        try:
            expected = self.expected_date(now, requested_end)
            common['expected_data_date'] = expected
            eligible = [bar for bar in prices if bar.trade_date <= expected]
            latest = max((bar.trade_date for bar in eligible), default=None)
            common['latest_data_date'] = latest
            latest_bar = max(eligible, key=lambda bar: bar.trade_date, default=None)
            fetched_at = source_time(latest_bar.source_fetched_at, now) if latest_bar else None
            common['source_fetched_at'] = fetched_at
            if latest is None or latest < expected:
                waiting = expected == now.date() and now.time() < self.SOURCE_EXPECTED_TIME
                return DailyDataReadinessRead(**common, status='pending' if waiting else 'stale' if latest else 'missing',
                    reason='當日收盤資料尚未到齊，可重試同步。' if waiting else '行情未涵蓋預期資料日，請重新同步。')
            confirmation_after = datetime.combine(expected, self.SOURCE_EXPECTED_TIME, now.tzinfo)
            if fetched_at is None or fetched_at < confirmation_after or now < confirmation_after:
                return DailyDataReadinessRead(**common, status='pending',
                    reason='收盤資料尚未經交易日 18:00 後的來源抓取確認，請稍後重新同步。')
            relevant = eligible[-minimum_history:] if start_date is None else [bar for bar in eligible if bar.trade_date >= start_date]
            if len(relevant) < minimum_history:
                return DailyDataReadinessRead(**common, status='insufficient_history', reason=f'策略需要至少 {minimum_history} 筆完整歷史行情。')
            first = start_date or relevant[0].trade_date
            available = {bar.trade_date for bar in relevant}
            missing = []
            cursor = first
            while cursor <= expected:
                if self.calendar.is_trading_day(cursor) and cursor not in available:
                    missing.append(cursor)
                cursor += timedelta(days=1)
            if missing:
                confirmed_closed = self.calendar.confirmed_closures(missing)
                missing = [day for day in missing if day not in confirmed_closed]
            if missing:
                return DailyDataReadinessRead(**common, status='incomplete', missing_dates=missing, reason='歷史行情缺少交易日，請補齊後再分析。')
            for bar in relevant:
                confirmed_at = source_time(bar.source_fetched_at, now)
                if confirmed_at is None or confirmed_at < datetime.combine(bar.trade_date, self.SOURCE_EXPECTED_TIME, now.tzinfo):
                    return DailyDataReadinessRead(**common, status='pending', reason=f'{bar.trade_date} 尚未經來源確認，請重新同步所需歷史區間。')
                values = [bar.open_price, bar.high_price, bar.low_price, bar.close_price]
                if any(value is None or not isfinite(value) or value <= 0 for value in values) or bar.volume is None or bar.volume < 0:
                    return DailyDataReadinessRead(**common, status='incomplete', reason=f'{bar.trade_date} 的日線價量欄位不完整。')
            if for_execution and (latest_bar.volume == 0 or latest_bar.trading_status not in {None, 'tradable'}):
                return DailyDataReadinessRead(**common, status='not_tradable', retryable=False,
                    reason='最新日線為零量或不可交易狀態，暫停可執行建議。')
            return DailyDataReadinessRead(**common, status='ready', ready=True, retryable=False, reason='資料已涵蓋預期交易日及所需歷史區間。')
        except TradingCalendarServiceError:
            return DailyDataReadinessRead(**common, status='calendar_unavailable', reason='無法確認交易日曆，暫停可執行建議並允許重試。')
