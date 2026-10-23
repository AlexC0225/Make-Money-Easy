from datetime import date, datetime
from threading import Lock
from time import monotonic

import requests


class TradingCalendarServiceError(Exception):
    pass


class TradingCalendarService:
    HOLIDAY_API_URL = "https://www.twse.com.tw/holidaySchedule/holidaySchedule"
    REQUEST_TIMEOUT_SECONDS = 5
    FAILURE_RETRY_SECONDS = 30
    _holiday_cache: dict[int, set[date]] = {}
    _fetched_at: dict[int, float] = {}
    _failures: dict[int, tuple[float, str]] = {}
    _fetch_lock = Lock()

    def is_trading_day(self, target_date: date | None = None) -> bool:
        candidate = target_date or datetime.now().date()
        if candidate.weekday() >= 5:
            return False
        return candidate not in self._get_holiday_dates(candidate.year)

    def _get_holiday_dates(self, year: int) -> set[date]:
        # Serialize refreshes so concurrent requests share both success and failure.
        with self._fetch_lock:
            cached = self._holiday_cache.get(year)
            if cached is not None and monotonic() - self._fetched_at.get(year, 0) < 3600:
                return cached
            failure = self._failures.get(year)
            if failure is not None and monotonic() - failure[0] < self.FAILURE_RETRY_SECONDS:
                raise TradingCalendarServiceError(failure[1])
            try:
                holidays = self._fetch_holiday_dates(year)
            except TradingCalendarServiceError as exc:
                self._failures[year] = (monotonic(), str(exc))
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
                params={"response": "json", "queryYear": str(roc_year)},
                timeout=self.REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise TradingCalendarServiceError(f"Unable to fetch TWSE holiday schedule for {year}.") from exc

        if not isinstance(payload, dict) or str(payload.get('stat', '')).lower() != 'ok' or not payload.get('data'):
            raise TradingCalendarServiceError(f'Invalid TWSE holiday schedule for {year}.')
        if payload.get('queryYear', year) != year:
            raise TradingCalendarServiceError(f'TWSE returned a different calendar year for {year}.')
        rows = payload['data']
        holidays: set[date] = set()
        for row in rows:
            if not isinstance(row, list) or len(row) < 3 or not all(isinstance(item, str) for item in row[:3]):
                raise TradingCalendarServiceError('Malformed TWSE calendar row.')
            try:
                target_date = date.fromisoformat(row[0])
            except ValueError as exc:
                raise TradingCalendarServiceError('Invalid TWSE calendar date.') from exc
            # The source contains both closure days and opening/last-session markers.
            if any(marker in row[1] for marker in ('開始交易', '最後交易')):
                continue
            holidays.add(target_date)

        return holidays
