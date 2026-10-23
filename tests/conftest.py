from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db.session import get_engine, get_session_factory
from app.main import create_app


@pytest.fixture
def raw_client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("MME_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("MME_SCHEDULER_ENABLED", "false")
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
    from app.schemas.user import UserCreate
    from app.services.user_service import UserService
    from tests.auth_helpers import TEST_PASSWORD

    with get_session_factory()() as db:
        UserService(db).create_user(UserCreate(username='researcher', email='researcher@example.com'), TEST_PASSWORD)
        db.commit()
    response = raw_client.post('/api/v1/users/login', json={'login': 'researcher', 'password': TEST_PASSWORD})
    assert response.status_code == 200
    return raw_client
