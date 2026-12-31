from datetime import date, datetime, timezone

import pytest

from backend.services.market.trading_calendar_service import (
    TradingCalendarService,
    TradingCalendarServiceError,
    TradingCalendarYearUnavailable,
)


def test_confirms_typhoon_closures_only_before_later_reported_session(monkeypatch):
    service = TradingCalendarService()

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {'stat': 'OK', 'date': '20261001', 'data': [
                ['115/10/22', '100'], ['115/10/27', '100'],
            ]}

    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', lambda *a, **k: Response())
    assert service.confirmed_closures([date(2026, 10, 22), date(2026, 10, 23), date(2026, 10, 28)]) == {date(2026, 10, 23)}


def test_complete_prices_across_confirmed_typhoon_closure_are_ready(monkeypatch):
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo
    from backend.services.market.daily_data_readiness import DailyDataReadiness

    now = datetime(2026, 10, 27, 18, tzinfo=ZoneInfo('Asia/Taipei'))
    monkeypatch.setattr(TradingCalendarService, '_get_holiday_dates', lambda self, year: {date(2026, 10, 26)})

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {'stat': 'OK', 'date': '20261001', 'data': [['115/10/22'], ['115/10/27']]}

    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', lambda *a, **k: Response())
    prices = [SimpleNamespace(trade_date=date(2026, 10, day), source_fetched_at=now,
                              open_price=100, high_price=101, low_price=99, close_price=100, volume=100)
              for day in (22, 27)]
    assert DailyDataReadiness().assess(prices, minimum_history=2, now=now).ready


@pytest.mark.parametrize('payload', [
    {'stat': 'OK', 'date': '20260901', 'data': [['115/09/22']]},
    {'stat': 'OK', 'date': '20261001', 'data': [['115/09/22']]},
    {'stat': 'OK', 'date': '20261001', 'data': []},
    {'stat': 'OK', 'date': '20261001', 'data': [[]]},
    {'stat': 'not ready'},
])
def test_unconfirmed_market_reports_cannot_erase_missing_prices(monkeypatch, payload):
    from backend.services.market.trading_calendar_service import TradingCalendarServiceError

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return payload

    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', lambda *a, **k: Response())
    with pytest.raises(TradingCalendarServiceError):
        TradingCalendarService().confirmed_closures([date(2026, 10, 23)])


def test_reported_session_is_still_a_real_missing_price(monkeypatch):
    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {'stat': 'OK', 'date': '20261001', 'data': [['115/10/22'], ['115/10/23'], ['115/10/27']]}

    def get(*args, **kwargs):
        calls.append(kwargs['params'])
        return Response()

    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', get)
    service = TradingCalendarService()
    assert service.confirmed_closures([date(2026, 10, 23)]) == set()
    assert service.confirmed_closures([date(2026, 10, 23)]) == set()
    assert len(calls) == 1


def test_historical_calendar_uses_actual_sessions_when_annual_year_has_rolled_forward(monkeypatch):
    class Response:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self.payload

    def get(url, **kwargs):
        if url == TradingCalendarService.HOLIDAY_API_URL:
            return Response({'stat': 'OK', 'queryYear': 2026, 'data': [['2026-01-01', '休市', 'closed']]})
        return Response({'stat': 'OK', 'date': '20251001', 'data': [['114/10/09'], ['114/10/13']]})

    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', get)
    service = TradingCalendarService()
    assert service.is_trading_day(date(2025, 10, 9))
    assert not service.is_trading_day(date(2025, 10, 10))


@pytest.fixture
def rolled_calendar(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            # Taipei is already Dec 30, even on a UTC Docker host.
            instant = datetime(2026, 12, 29, 17, tzinfo=timezone.utc)
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    report = {'stat': 'OK', 'date': '20261201', 'data': [['115/12/24'], ['115/12/28'], ['115/12/29']]}

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self.payload

    def get(url, **kwargs):
        if url == TradingCalendarService.HOLIDAY_API_URL:
            return Response({'stat': 'OK', 'queryYear': 2027, 'data': [['2027-01-01', '休市', 'closed']]})
        assert url == TradingCalendarService.SESSIONS_API_URL
        assert kwargs['params']['date'] == '20261201'
        return Response(report)

    monkeypatch.setattr('backend.services.market.trading_calendar_service.datetime', Clock)
    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', get)
    return report


def test_current_month_after_rollover_only_resolves_dates_through_last_report(rolled_calendar):
    service = TradingCalendarService()
    assert service.is_trading_day(date(2026, 12, 29))
    assert not service.is_trading_day(date(2026, 12, 25))
    with pytest.raises(TradingCalendarYearUnavailable):
        service.is_trading_day()
    with pytest.raises(TradingCalendarYearUnavailable):
        service.is_trading_day(date(2026, 12, 31))


@pytest.mark.parametrize('bad_row', [[None], ['115/11/30'], ['115/12/31']])
def test_current_month_unusable_or_future_report_cannot_validate_an_unreported_date(rolled_calendar, bad_row):
    rolled_calendar['data'].append(bad_row)
    with pytest.raises(TradingCalendarServiceError):
        TradingCalendarService().is_trading_day(date(2026, 12, 30))


def test_is_trading_day_returns_false_on_weekend():
    service = TradingCalendarService()

    assert service.is_trading_day(date(2026, 3, 28)) is False


def test_is_trading_day_uses_twse_holiday_schedule(monkeypatch):
    service = TradingCalendarService()

    monkeypatch.setattr(
        service,
        "_get_holiday_dates",
        lambda year: {date(2026, 1, 1), date(2026, 2, 16)},
    )

    assert service.is_trading_day(date(2026, 1, 1)) is False
    assert service.is_trading_day(date(2026, 1, 5)) is True


def test_holiday_schedule_uses_roc_year_when_fetching(monkeypatch):
    monkeypatch.setattr(TradingCalendarService, '_holiday_cache', {})
    monkeypatch.setattr(TradingCalendarService, '_fetched_at', {})
    monkeypatch.setattr(TradingCalendarService, '_failures', {})
    service = TradingCalendarService()
    captured_params = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"stat": "ok", "data": [["2025-01-01", "holiday", "closed"]]}

    def fake_get(url, params, timeout):
        captured_params.update(params)
        return FakeResponse()

    monkeypatch.setattr("backend.services.market.trading_calendar_service.requests.get", fake_get)

    assert service.is_trading_day(date(2025, 1, 2)) is True

    assert captured_params["queryYear"] == "114"
    assert captured_params["date"] == "20250101"


def test_year_end_signal_uses_the_requested_calendar_on_both_sides_of_new_year(monkeypatch):
    from backend.services.selection.scenario_timing import next_session

    def get(url, *, params, timeout):
        assert url == TradingCalendarService.HOLIDAY_API_URL
        year = int(params.get('date', '20270101')[:4])

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                return {'stat': 'ok', 'queryYear': year, 'data': [[f'{year}-01-01', '休市', 'closed']]}

        return Response()

    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', get)
    assert next_session(date(2026, 12, 30)) == date(2026, 12, 31)
    assert next_session(date(2026, 12, 31)) == date(2027, 1, 4)


def test_annual_schedule_rejects_mismatched_dates_even_without_year_metadata(monkeypatch):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {'stat': 'ok', 'data': [['2027-01-01', '休市', 'closed']]}

    monkeypatch.setattr('backend.services.market.trading_calendar_service.requests.get', lambda *a, **k: Response())
    with pytest.raises(TradingCalendarYearUnavailable):
        TradingCalendarService()._fetch_holiday_dates(2026)
