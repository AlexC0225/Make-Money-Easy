from collections.abc import Iterator
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from backend.config import get_settings
from backend.db.session import get_engine, get_session_factory
from backend.main import create_app


@pytest.fixture(autouse=True)
def authenticated_workspace_by_default(monkeypatch):
    """Existing contracts exercise password sessions, independent of developer settings."""
    monkeypatch.setenv('MME_LOCAL_PERSONAL_MODE', 'false')
    monkeypatch.delenv('MME_LOCAL_PROXY_KEY_FILE', raising=False)


@pytest.fixture(autouse=True)
def isolated_personal_assets(monkeypatch, tmp_path):
    monkeypatch.setattr('backend.services.portfolio.personal_assets.SNAPSHOT_PATH', tmp_path / 'private' / 'portfolio.json')


@pytest.fixture(autouse=True)
def external_trading_calendar(monkeypatch):
    """Deterministic external HTTP calendar; production parser and rules still run.

    Synthetic market histories use weekdays plus an explicit January 1 closure.
    Tests for other holidays or outages replace this HTTP boundary themselves.
    """
    import requests
    from backend.services.market.trading_calendar_service import TradingCalendarService

    original_get = requests.get

    class CalendarResponse:
        def __init__(self, year):
            self.year = year

        def raise_for_status(self):
            pass

        def json(self):
            return {'stat': 'ok', 'queryYear': self.year,
                    'data': [[f'{self.year}-01-01', '休市', '合成測試日曆']]}

    def get(url, *args, **kwargs):
        if url == TradingCalendarService.HOLIDAY_API_URL:
            return CalendarResponse(int(kwargs['params']['queryYear']) + 1911)
        if url == TradingCalendarService.SESSIONS_API_URL:
            from calendar import monthrange
            from datetime import date
            value = kwargs['params']['date']
            year, month = int(value[:4]), int(value[4:6])

            class SessionsResponse:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {'stat': 'OK', 'date': value, 'data': [
                        [f'{year - 1911}/{month:02d}/{day:02d}']
                        for day in range(1, monthrange(year, month)[1] + 1)
                        if date(year, month, day).weekday() < 5]}

            return SessionsResponse()
        return original_get(url, *args, **kwargs)

    monkeypatch.setattr(requests, 'get', get)
    for name in ('_holiday_cache', '_fetched_at', '_failures', '_session_cache', '_session_failures'):
        monkeypatch.setattr(TradingCalendarService, name, {})


@pytest.fixture
def database_url(tmp_path, request):
    if getattr(request, 'param', 'sqlite') == 'sqlite':
        yield f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
        return
    base_url = os.environ.get('MME_TEST_POSTGRES_URL')
    if not base_url:
        pytest.skip('Set MME_TEST_POSTGRES_URL to run PostgreSQL contracts in isolated schemas.')
    schema = f'mme_test_{uuid4().hex}'
    admin = create_engine(base_url)
    with admin.begin() as db:
        db.execute(text(f'CREATE SCHEMA {schema}'))
    try:
        yield make_url(base_url).update_query_dict({'options': f'-csearch_path={schema}'}).render_as_string(hide_password=False)
    finally:
        get_engine().dispose()
        with admin.begin() as db:
            db.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        admin.dispose()


@pytest.fixture
def raw_client(database_url, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("MME_DATABASE_URL", database_url)
    monkeypatch.setenv("MME_SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("MME_BACKTEST_WORKER_ENABLED", "false")
    monkeypatch.setenv("MME_SESSION_COOKIE_SECURE", "false")

    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()

    app = create_app()
    with TestClient(app, headers={'X-MME-Request': '1'}) as test_client:
        yield test_client


@pytest.fixture
def client(raw_client):
    """A real operator-created workspace and a real API login; no auth overrides."""
    from backend.schemas.user import UserCreate
    from backend.services.accounts.user_service import UserService
    from tests.auth_helpers import TEST_PASSWORD

    with get_session_factory()() as db:
        UserService(db).create_user(UserCreate(username='researcher', email='researcher@example.com'), TEST_PASSWORD)
        db.commit()
    response = raw_client.post('/api/v1/users/login', json={'login': 'researcher', 'password': TEST_PASSWORD})
    assert response.status_code == 200
    return raw_client
