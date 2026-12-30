from fastapi.testclient import TestClient
import pytest

from backend.config import get_settings
from backend.db.session import get_engine, get_session_factory
from backend.main import create_app


@pytest.fixture(autouse=True)
def reset_database_caches():
    if get_engine.cache_info().currsize:
        get_engine().dispose()
    get_engine.cache_clear()
    get_session_factory.cache_clear()


def test_shared_deployment_refuses_to_start_with_sqlite(database_url, monkeypatch):
    monkeypatch.setenv('MME_DATABASE_URL', database_url)
    monkeypatch.setenv('MME_SHARED_DEPLOYMENT', 'true')
    monkeypatch.setenv('MME_DEBUG', 'false')
    monkeypatch.setenv('MME_SCHEDULER_ENABLED', 'false')
    monkeypatch.setenv('MME_SESSION_COOKIE_SECURE', 'true')
    monkeypatch.setenv('MME_CORS_ORIGINS', '["https://research.example.com"]')
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match='PostgreSQL'):
            with TestClient(create_app()):
                pass
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize('database_url', ['postgresql'], indirect=True)
@pytest.mark.parametrize('setting,value', [
    ('MME_DEBUG', 'true'), ('MME_SESSION_COOKIE_SECURE', 'false'),
    ('MME_CORS_ORIGINS', '["http://localhost:5173"]'),
])
def test_shared_deployment_rejects_development_transport_settings(database_url, monkeypatch, setting, value):
    monkeypatch.setenv('MME_DATABASE_URL', database_url)
    monkeypatch.setenv('MME_SHARED_DEPLOYMENT', 'true')
    monkeypatch.setenv('MME_DEBUG', 'false')
    monkeypatch.setenv('MME_SCHEDULER_ENABLED', 'false')
    monkeypatch.setenv('MME_SESSION_COOKIE_SECURE', 'true')
    monkeypatch.setenv('MME_CORS_ORIGINS', '["https://research.example.com"]')
    monkeypatch.setenv(setting, value)
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match='HTTPS'):
            with TestClient(create_app()):
                pass
    finally:
        get_settings.cache_clear()
