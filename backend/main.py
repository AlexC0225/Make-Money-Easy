from contextlib import asynccontextmanager, nullcontext
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.engine import make_url

from backend.api.local_access import initialize_local_proxy
from backend.api.router import api_router
from backend.config import get_settings
from backend.db.session import create_db_and_tables, get_session_factory
from backend.jobs.scheduler import build_scheduler
from backend.jobs.backtests import running_worker
from backend.services.operations.sync_progress_service import SyncProgressService
from backend.services.trading.automation_job_service import recover_automation_interrupted
from backend.services.intraday.minute_history_service import recover_minute_syncs
from backend.services.accounts.user_service import UserService


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.shared_deployment and make_url(settings.database_url).get_backend_name() != 'postgresql':
        raise RuntimeError('Shared deployment requires PostgreSQL; use SQLite only for local development.')
    if settings.shared_deployment:
        origins = [urlsplit(origin) for origin in settings.cors_origins]
        if (settings.debug or not settings.session_cookie_secure or not origins
                or any(origin.scheme != 'https' or not origin.hostname or '*' in origin.netloc
                       or origin.username or origin.password or origin.path or origin.query or origin.fragment
                       for origin in origins)):
            raise RuntimeError('Shared deployment requires HTTPS origins, secure cookies and debug=false.')
    create_db_and_tables()
    if settings.personal_access_enabled:
        initialize_local_proxy(app, settings.local_proxy_key_file)
        with get_session_factory()() as db:
            UserService(db).initialize_local_workspace()
            db.commit()
    SyncProgressService('api').recover_interrupted()
    recover_automation_interrupted('api')
    recover_minute_syncs()
    scheduler = None
    if settings.scheduler_enabled:
        SyncProgressService('scheduler').recover_interrupted()
        recover_automation_interrupted('scheduler')
        scheduler = build_scheduler()
        scheduler.start()

    try:
        with running_worker() if settings.backtest_worker_enabled else nullcontext():
            yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        debug=settings.debug,
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware('http')
    async def prevent_private_response_caching(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(settings.api_v1_prefix + '/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get("/health", tags=["system"])
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "app": settings.app_name, "env": settings.env}

    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
