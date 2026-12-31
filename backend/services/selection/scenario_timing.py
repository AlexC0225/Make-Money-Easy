"""Taiwan opening to which a confirmed close may apply."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError


TAIPEI = ZoneInfo('Asia/Taipei')
OPEN = time(9)


def next_session(day):
    calendar = TradingCalendarService()
    try:
        for offset in range(1, 371):
            candidate = day + timedelta(days=offset)
            if calendar.is_trading_day(candidate):
                return candidate
    except TradingCalendarServiceError:
        return None
    return None


def entry_window(signal_date, now):
    session = next_session(signal_date)
    if not session:
        return dict(entry_date=None, entry_status='unknown')
    opening = datetime.combine(session, OPEN, TAIPEI)
    return dict(entry_date=session.isoformat(), entry_status='upcoming' if now < opening else 'elapsed')
