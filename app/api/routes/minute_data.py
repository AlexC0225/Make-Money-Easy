from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, require_admin
from app.schemas.minute_data import MinutePreflightRequest
from app.services.minute_preflight_service import MinutePreflightService, minute_capabilities

router = APIRouter(prefix='/minute-data', tags=['minute-data'])


@router.get('/capabilities')
def get_minute_capabilities():
    return minute_capabilities()


@router.post('/preflights', status_code=201, dependencies=[Depends(require_admin)])
def run_minute_preflight(payload: MinutePreflightRequest, db: Session = Depends(get_db_session)):
    report = MinutePreflightService(db).run(payload)
    db.commit()
    return report


@router.get('/preflights')
def list_minute_preflights(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db_session)):
    return MinutePreflightService(db).list(limit)


@router.get('/preflights/{report_id}')
def get_minute_preflight(report_id: str, db: Session = Depends(get_db_session)):
    report = MinutePreflightService(db).get(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail='找不到分鐘資料預檢報告。')
    return report
