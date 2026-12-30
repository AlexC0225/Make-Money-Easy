from datetime import date
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, get_twstock_client, require_admin, require_member, owned_user_id
from backend.schemas.job import (
    AutomationRunResponse,
    HistoryRangeSyncRequest,
    HistoryRangeSyncResponse,
    HistorySyncRequest,
    HistorySyncResponse,
    StockUniverseSyncResponse,
    SyncProgressResponse,
    SyncTargetPreviewResponse,
)
from backend.jobs.run_automation import run_daily_workspace_automation_job
from backend.services.operations.sync_progress_service import SyncProgressService, SyncProgressConflict
from backend.services.trading.automation_job_service import AutomationJobService
from backend.services.market.market_data_service import MarketDataService, MarketDataServiceError
from backend.services.market.twstock_client import TwStockClient, TwStockClientError

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _raise_database_http_exception(exc: SQLAlchemyError) -> None:
    message = str(exc).lower()
    if "database is locked" in message:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is busy. Please retry the sync in a few seconds.",
        ) from exc
    raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


def _serialize_default_pool_items(selection) -> list[dict[str, str | None]]:
    return [
        {
            "code": item.code,
            "name": item.name,
            "industry": item.industry,
        }
        for item in selection.default_pool_items
    ]


def _serialize_tradable_pool_items(selection) -> list[dict[str, str | None]]:
    return [
        {
            "code": item.code,
            "name": item.name,
            "industry": item.industry,
        }
        for item in selection.tradable_pool_items
    ]


@router.post("/run/automation", response_model=AutomationRunResponse)
def run_workspace_automation(member=Depends(require_member)) -> AutomationRunResponse:
    result = run_daily_workspace_automation_job(user_id=member.id, executor_role='api')
    return AutomationRunResponse(**result)


@router.get('/automation', response_model=list[AutomationRunResponse])
def list_automation_jobs(user_id: int | None = Query(default=None, ge=1),
                         limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0),
                         member=Depends(require_member), db: Session = Depends(get_db_session)):
    return AutomationJobService(db).list(owned_user_id(member, user_id), limit, offset)


@router.get('/automation/{run_id}', response_model=AutomationRunResponse)
def get_automation_job(run_id: str, member=Depends(require_member), db: Session = Depends(get_db_session)):
    result = AutomationJobService(db).get(run_id, member.id)
    if result is None:
        raise HTTPException(status_code=404, detail='Automation job not found.')
    return result


@router.post("/sync/stocks", response_model=StockUniverseSyncResponse, dependencies=[Depends(require_admin)])
def sync_stock_universe(
    run_id: str | None = Query(default=None, min_length=1, max_length=128),
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
) -> StockUniverseSyncResponse:
    service = MarketDataService(db, client)
    try:
        synced_count = service.sync_stock_universe(progress_run_id=run_id)
    except SyncProgressConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        _raise_database_http_exception(exc)
    except Exception as exc:
        db.rollback()
        raise
    return StockUniverseSyncResponse(run_id=service.progress_run_id, synced_count=synced_count)


@router.get("/sync/targets", response_model=SyncTargetPreviewResponse)
def get_sync_targets(
    user_id: int | None = Query(default=None, ge=1),
    strategy_name: str | None = None,
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> SyncTargetPreviewResponse:
    service = MarketDataService(db, client)
    try:
        selection = service.resolve_sync_targets(codes=None, user_id=owned_user_id(member, user_id), strategy_name=strategy_name)
    except MarketDataServiceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return SyncTargetPreviewResponse(
        selection_mode=selection.selection_mode,
        holding_codes=selection.holding_codes,
        entry_candidate_codes=selection.entry_candidate_codes,
        codes=selection.codes,
        watchlist_codes=selection.watchlist_codes,
        default_pool_codes=selection.default_pool_codes,
        default_pool_industries=selection.default_pool_industries,
        default_pool_items=_serialize_default_pool_items(selection),
        tradable_pool_codes=selection.tradable_pool_codes,
        tradable_pool_items=_serialize_tradable_pool_items(selection),
    )


@router.post("/sync/history", response_model=HistorySyncResponse, dependencies=[Depends(require_admin)])
def sync_history_batch(
    payload: HistorySyncRequest,
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> HistorySyncResponse:
    service = MarketDataService(db, client)
    try:
        selection, synced_codes, synced_rows, skipped_codes, failed_codes = service.sync_history_batch(
            codes=payload.codes,
            year=payload.year,
            month=payload.month,
            user_id=owned_user_id(member, payload.user_id),
            progress_run_id=payload.run_id,
        )
    except SyncProgressConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (TwStockClientError, MarketDataServiceError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        _raise_database_http_exception(exc)

    return HistorySyncResponse(
        run_id=service.progress_run_id,
        readiness=service.history_readiness,
        retry_codes=[code for code, state in service.history_readiness.items() if state.retryable],
        selection_mode=selection.selection_mode,
        holding_codes=selection.holding_codes,
        entry_candidate_codes=selection.entry_candidate_codes,
        codes=selection.codes,
        watchlist_codes=selection.watchlist_codes,
        default_pool_codes=selection.default_pool_codes,
        default_pool_industries=selection.default_pool_industries,
        default_pool_items=_serialize_default_pool_items(selection),
        tradable_pool_codes=selection.tradable_pool_codes,
        tradable_pool_items=_serialize_tradable_pool_items(selection),
        year=payload.year,
        month=payload.month,
        synced_codes=synced_codes,
        synced_rows=synced_rows,
        skipped_codes=skipped_codes,
        failed_codes=failed_codes,
    )


@router.post("/sync/history-range", response_model=HistoryRangeSyncResponse, dependencies=[Depends(require_admin)])
def sync_history_range_batch(
    payload: HistoryRangeSyncRequest,
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> HistoryRangeSyncResponse:
    service = MarketDataService(db, client)
    try:
        start_date = date.fromisoformat(payload.start_date)
        end_date = date.fromisoformat(payload.end_date)
        selection, synced_codes, synced_rows, skipped_codes, failed_codes = service.sync_history_range_batch(
            codes=payload.codes,
            start_date=start_date,
            end_date=end_date,
            user_id=owned_user_id(member, payload.user_id),
            progress_run_id=payload.run_id,
        )
    except SyncProgressConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (TwStockClientError, ValueError, MarketDataServiceError) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        _raise_database_http_exception(exc)

    return HistoryRangeSyncResponse(
        run_id=service.progress_run_id,
        readiness=service.history_readiness,
        retry_codes=[code for code, state in service.history_readiness.items() if state.retryable],
        selection_mode=selection.selection_mode,
        holding_codes=selection.holding_codes,
        entry_candidate_codes=selection.entry_candidate_codes,
        codes=selection.codes,
        watchlist_codes=selection.watchlist_codes,
        default_pool_codes=selection.default_pool_codes,
        default_pool_industries=selection.default_pool_industries,
        default_pool_items=_serialize_default_pool_items(selection),
        tradable_pool_codes=selection.tradable_pool_codes,
        tradable_pool_items=_serialize_tradable_pool_items(selection),
        start_date=payload.start_date,
        end_date=payload.end_date,
        synced_codes=synced_codes,
        synced_rows=synced_rows,
        skipped_codes=skipped_codes,
        failed_codes=failed_codes,
    )


@router.get('/sync/progress', response_model=list[SyncProgressResponse], dependencies=[Depends(require_admin)])
def list_sync_progress(limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0)):
    return [asdict(state) for state in SyncProgressService().list_runs(limit, offset)]


@router.get("/sync/progress/{run_id}", response_model=SyncProgressResponse, dependencies=[Depends(require_admin)])
def get_sync_progress(run_id: str) -> SyncProgressResponse:
    state = SyncProgressService().get_run(run_id)
    if state is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sync progress not found.")
    return SyncProgressResponse(
        run_id=state.run_id,
        job_name=state.job_name,
        status=state.status,
        total_codes=state.total_codes,
        completed_codes=state.completed_codes,
        synced_codes=state.synced_codes,
        synced_rows=state.synced_rows,
        skipped_codes=state.skipped_codes,
        failed_codes=state.failed_codes,
        pending_codes=state.pending_codes,
        results=state.results,
        current_code=state.current_code,
        started_at=state.started_at,
        finished_at=state.finished_at,
        error_message=state.error_message,
    )
