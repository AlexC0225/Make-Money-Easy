from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_member
from backend.api.routes.backtests import _backtest_spec
from backend.db.models.user import User
from backend.schemas.strategy import BacktestRunRequest
from backend.services.backtests.backtest_job_service import BacktestJobService, BacktestSubmissionConflict
from backend.services.backtests.backtest_service import BacktestServiceError

router = APIRouter(prefix='/backtest-jobs', tags=['backtests'])


@router.post('', status_code=202)
def submit_backtest_job(payload: BacktestRunRequest, db: Session = Depends(get_db_session),
                        member: User = Depends(require_member),
                        submission_key: str | None = Header(default=None, alias='Idempotency-Key', min_length=8, max_length=128)):
    spec = _backtest_spec(payload, member, db)
    try:
        job = BacktestJobService(db).submit(spec, submission_key, cash_confirmed=payload.expected_cash is not None)
        db.commit()
        return job
    except BacktestSubmissionConflict as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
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


@router.post('/{job_id}/retry', status_code=202)
def retry_backtest_job(job_id: str, db: Session = Depends(get_db_session), member: User = Depends(require_member),
                      submission_key: str | None = Header(default=None, alias='Idempotency-Key', min_length=8, max_length=128)):
    try:
        job = BacktestJobService(db).retry(job_id, member.id, submission_key)
        db.commit()
        return job
    except BacktestSubmissionConflict as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BacktestServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
