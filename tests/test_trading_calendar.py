from datetime import date

from app.services.trading_calendar_service import TradingCalendarService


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

    monkeypatch.setattr("app.services.trading_calendar_service.requests.get", fake_get)

    assert service.is_trading_day(date(2025, 1, 2)) is True

    assert captured_params["queryYear"] == "114"
