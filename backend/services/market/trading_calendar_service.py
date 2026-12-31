from datetime import date, datetime, timedelta
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

import requests

_TAIPEI = ZoneInfo('Asia/Taipei')


class TradingCalendarServiceError(Exception):
    pass


class TradingCalendarYearUnavailable(TradingCalendarServiceError):
    pass


def required_sessions(start, through, warmup, calendar, stored):
    # Walk backwards over exchange sessions, including the first requested day as one observation.
    cursor = through
    sessions = []
    remaining = warmup
    while True:
        block = []
        while cursor >= start or remaining > 0:
            if calendar.is_trading_day(cursor):
                block.append(cursor)
                if cursor < start:
                    remaining -= 1
            cursor -= timedelta(days=1)
        missing = [day for day in block if day not in stored]
        closed = calendar.confirmed_closures(missing) if missing else set()
        sessions.extend(day for day in block if day not in closed)
        remaining = sum(day < start for day in closed)
        if not remaining:
            return sorted(sessions)


class TradingCalendarService:
    HOLIDAY_API_URL = "https://www.twse.com.tw/holidaySchedule/holidaySchedule"
    SESSIONS_API_URL = "https://www.twse.com.tw/exchangeReport/FMTQIK"
    REQUEST_TIMEOUT_SECONDS = 5
    FAILURE_RETRY_SECONDS = 30
    _holiday_cache: dict[int, set[date]] = {}
    _fetched_at: dict[int, float] = {}
    _failures: dict[int, tuple[float, str, type[TradingCalendarServiceError]]] = {}
    _fetch_lock = Lock()
    _session_cache: dict[tuple[int, int], tuple[float, set[date]]] = {}
    _session_failures: dict[tuple[int, int], tuple[float, str]] = {}

    def confirmed_closures(self, candidates: list[date]) -> set[date]:
        """Resolve schedule gaps against market-wide actual sessions, never an individual stock.

        Only dates before a later reported session can be confirmed closed. An absent
        latest session may still be delayed and must remain a missing-data condition.
        """
        closed: set[date] = set()
        for year, month in sorted({(day.year, day.month) for day in candidates}):
            sessions = self._get_reported_sessions(year, month)
            last_reported = max(sessions)
            closed.update(day for day in candidates if (day.year, day.month) == (year, month)
                          and day < last_reported and day not in sessions)
        return closed

    def _get_reported_sessions(self, year: int, month: int) -> set[date]:
        key = (year, month)
        with self._fetch_lock:
            cached = self._session_cache.get(key)
            if cached is not None and monotonic() - cached[0] < 3600:
                return cached[1]
            failure = self._session_failures.get(key)
            if failure is not None and monotonic() - failure[0] < self.FAILURE_RETRY_SECONDS:
                raise TradingCalendarServiceError(failure[1])
            try:
                response = requests.get(self.SESSIONS_API_URL,
                    params={'response': 'json', 'date': f'{year}{month:02d}01'},
                    timeout=self.REQUEST_TIMEOUT_SECONDS)
                response.raise_for_status()
                payload = response.json()
                if (not isinstance(payload, dict) or str(payload.get('stat', '')).lower() != 'ok'
                        or payload.get('date') != f'{year}{month:02d}01'
                        or not isinstance(payload.get('data'), list) or not payload['data']):
                    raise ValueError('Invalid market sessions response.')
                sessions = set()
                for row in payload['data']:
                    if not isinstance(row, list) or not row or not isinstance(row[0], str):
                        raise ValueError('Invalid market session row.')
                    roc_year, row_month, row_day = map(int, row[0].split('/'))
                    day = date(roc_year + 1911, row_month, row_day)
                    if (day.year, day.month) != key or day.weekday() >= 5:
                        raise ValueError('Unexpected market session date.')
                    sessions.add(day)
            except (requests.RequestException, ValueError, TypeError, IndexError, KeyError) as exc:
                message = f'Unable to confirm TWSE market sessions for {year}-{month:02d}.'
                self._session_failures[key] = (monotonic(), message)
                raise TradingCalendarServiceError(message) from exc
            self._session_cache[key] = (monotonic(), sessions)
            self._session_failures.pop(key, None)
            return sessions

    def is_trading_day(self, target_date: date | None = None) -> bool:
        candidate = target_date or datetime.now(_TAIPEI).date()
        if candidate.weekday() >= 5:
            return False
        try:
            return candidate not in self._get_holiday_dates(candidate.year)
        except TradingCalendarYearUnavailable:
            # The annual endpoint can roll forward before the current year ends.
            # FMTQIK is retrospective. A missing row at the end of the current
            # month may still be pending, even if the rest of the report is valid.
            today = datetime.now(_TAIPEI).date()
            if candidate > today:
                raise
            sessions = self._get_reported_sessions(candidate.year, candidate.month)
            if candidate >= today.replace(day=1) and not candidate <= max(sessions) <= today:
                raise
            return candidate in sessions

    def _get_holiday_dates(self, year: int) -> set[date]:
        # Serialize refreshes so concurrent requests share both success and failure.
        with self._fetch_lock:
            cached = self._holiday_cache.get(year)
            if cached is not None and monotonic() - self._fetched_at.get(year, 0) < 3600:
                return cached
            failure = self._failures.get(year)
            if failure is not None and monotonic() - failure[0] < self.FAILURE_RETRY_SECONDS:
                raise failure[2](failure[1])
            try:
                holidays = self._fetch_holiday_dates(year)
            except TradingCalendarServiceError as exc:
                self._failures[year] = (monotonic(), str(exc), type(exc))
                raise
            self._holiday_cache[year] = holidays
            self._fetched_at[year] = monotonic()
            self._failures.pop(year, None)
            return holidays

    def _fetch_holiday_dates(self, year: int) -> set[date]:
        roc_year = year - 1911
        try:
            response = requests.get(
                self.HOLIDAY_API_URL,
                # Near year-end queryYear alone can default to next year's schedule.
                params={"response": "json", "queryYear": str(roc_year), "date": f"{year}0101"},
                timeout=self.REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise TradingCalendarServiceError(f"Unable to fetch TWSE holiday schedule for {year}.") from exc

        if not isinstance(payload, dict) or str(payload.get('stat', '')).lower() != 'ok' or not payload.get('data'):
            raise TradingCalendarServiceError(f'Invalid TWSE holiday schedule for {year}.')
        if payload.get('queryYear', year) != year:
            raise TradingCalendarYearUnavailable(f'TWSE returned a different calendar year for {year}.')
        rows = payload['data']
        holidays: set[date] = set()
        for row in rows:
            if not isinstance(row, list) or len(row) < 3 or not all(isinstance(item, str) for item in row[:3]):
                raise TradingCalendarServiceError('Malformed TWSE calendar row.')
            try:
                target_date = date.fromisoformat(row[0])
            except ValueError as exc:
                raise TradingCalendarServiceError('Invalid TWSE calendar date.') from exc
            if target_date.year != year:
                raise TradingCalendarYearUnavailable(f'TWSE returned a date outside {year}.')
            # The source contains both closure days and opening/last-session markers.
            if any(marker in row[1] for marker in ('開始交易', '最後交易')):
                continue
            holidays.add(target_date)

        return holidays
