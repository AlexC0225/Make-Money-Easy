"""Published NYSE cash-equity holidays and early closes. See docs/guides/us-research.md."""
from datetime import date, datetime, time, timedelta

from backend.services.market.us_daily import NY


# NYSE lists no New Year's observation for the Saturday in 2028.
# 2025-01-09 was a special closing for the national day of mourning.
_CLOSED = {
    2024: {101, 115, 219, 329, 527, 619, 704, 902, 1128, 1225},
    2025: {101, 109, 120, 217, 418, 526, 619, 704, 901, 1127, 1225},
    2026: {101, 119, 216, 403, 525, 619, 703, 907, 1126, 1225},
    2027: {101, 118, 215, 326, 531, 618, 705, 906, 1125, 1224},
    2028: {117, 221, 414, 529, 619, 704, 904, 1123, 1225},
    2029: {101, 115, 219, 330, 528, 619, 704, 903, 1122, 1225},
}
_EARLY = {
    2024: {703, 1129, 1224},
    2025: {703, 1128, 1224},
    2026: {1127, 1224},
    2027: {1126},
    2028: {703, 1124},
    2029: {703, 1123, 1224},
}


def supports_year(year: int) -> bool:
    return year in _CLOSED


def session_close(day: date) -> datetime | None:
    month_day = day.month * 100 + day.day
    if day.year not in _CLOSED or day.weekday() >= 5 or month_day in _CLOSED[day.year]:
        return None
    hour = 13 if month_day in _EARLY[day.year] else 16
    return datetime.combine(day, time(hour), NY)


def expected_close(now: datetime) -> date | None:
    """Allow thirty minutes for the regular close, including on half-days."""
    day = now.astimezone(NY).date()
    while day.year in _CLOSED:
        close = session_close(day)
        if close and close + timedelta(minutes=30) <= now:
            return day
        day -= timedelta(days=1)
    return None


def sessions_through(day: date, count: int) -> list[date]:
    days = []
    while day.year in _CLOSED and len(days) < count:
        if session_close(day):
            days.append(day)
        day -= timedelta(days=1)
    return days[::-1]
