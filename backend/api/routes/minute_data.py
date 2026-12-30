from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_admin
from backend.schemas.minute_data import MinutePreflightRequest, MinuteSyncRequest
from backend.services.intraday.minute_history_service import MinuteHistoryService, MinuteRetentionUnavailable
from backend.services.intraday.minute_preflight_service import MinutePreflightService, minute_capabilities

router = APIRouter(prefix='/minute-data', tags=['minute-data'])


@router.get('/capabilities')
def get_minute_capabilities():
    return minute_capabilities()


@router.post('/preflights', status_code=201, dependencies=[Depends(require_admin)])
def run_minute_preflight(payload: MinutePreflightRequest, db: Session = Depends(get_db_session)):
    report = MinutePreflightService(db).run(payload)
    db.commit()
    return report


@router.post('/syncs', status_code=201, dependencies=[Depends(require_admin)])
def sync_minute_history(payload: MinuteSyncRequest, db: Session = Depends(get_db_session)):
    try:
        return MinuteHistoryService(db).sync(payload.preflight_id)
    except MinuteRetentionUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get('/syncs')
def list_minute_syncs(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db_session)):
    return MinuteHistoryService(db).list(limit)


@router.post('/syncs/{sync_id}/retry', status_code=201, dependencies=[Depends(require_admin)])
def retry_minute_sync(sync_id: str, db: Session = Depends(get_db_session)):
    try:
        return MinuteHistoryService(db).retry(sync_id)
    except MinuteRetentionUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get('/syncs/{sync_id}')
def get_minute_sync(sync_id: str, db: Session = Depends(get_db_session)):
    report = MinuteHistoryService(db).get(sync_id)
    if report is None:
        raise HTTPException(status_code=404, detail='找不到分鐘資料同步任務。')
    return report


@router.get('/snapshots/{snapshot_id}')
def get_minute_snapshot(snapshot_id: str, db: Session = Depends(get_db_session)):
    snapshot = MinuteHistoryService(db).snapshot(snapshot_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail='找不到分鐘資料快照。')
    return snapshot


@router.get('/preflights')
def list_minute_preflights(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db_session)):
    return MinutePreflightService(db).list(limit)


@router.get('/preflights/{report_id}')
def get_minute_preflight(report_id: str, db: Session = Depends(get_db_session)):
    report = MinutePreflightService(db).get(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail='找不到分鐘資料預檢報告。')
    return report
