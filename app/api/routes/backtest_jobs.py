from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, require_member
from app.api.routes.backtests import _backtest_spec
from app.db.models.user import User
from app.schemas.strategy import BacktestRunRequest
from app.services.backtest_job_service import BacktestJobService
from app.services.backtest_service import BacktestServiceError

router = APIRouter(prefix='/backtest-jobs', tags=['backtests'])


@router.post('', status_code=202)
def submit_backtest_job(payload: BacktestRunRequest, db: Session = Depends(get_db_session),
                        member: User = Depends(require_member)):
    spec = _backtest_spec(payload, member)
    try:
        job = BacktestJobService(db).submit(spec)
        db.commit()
        return job
    except BacktestServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get('')
def list_backtest_jobs(limit: int = Query(default=20, ge=1, le=100), before_id: str | None = None, db: Session = Depends(get_db_session),
                       member: User = Depends(require_member)):
    try:
        return BacktestJobService(db).list(member.id, limit, before_id)
    except BacktestServiceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get('/{job_id}')
def get_backtest_job(job_id: str, db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    try:
        return BacktestJobService(db).get(job_id, member.id)
    except BacktestServiceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
