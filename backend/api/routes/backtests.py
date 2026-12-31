from datetime import date
from time import sleep
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend.api.deps import (
    get_db_session, get_twstock_client, owned_user_id, require_local_personal, require_member, simulation_cash,
)
from backend.services.market import daily_data_readiness
from backend.services.research.validation_reference import build_references
from backend.services.research.research_history import HistoryRequest, prepare_history
from backend.services.research.strategy_service import StrategyServiceError
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.db.models.user import User
from backend.schemas.strategy import BacktestResultRead, BacktestRunRequest
from backend.services.backtests.backtest_service import BacktestService, BacktestServiceError, BacktestReplayUnavailable, BacktestSpec
from backend.services.backtests.backtest_comparison_service import BacktestComparisonService

router = APIRouter(prefix="/backtests", tags=["backtests"])
LOCK_RETRY_ATTEMPTS = 3
LOCK_RETRY_DELAY_SECONDS = 1.0


def _normalize_codes(raw_value: str) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for item in raw_value.replace("\n", ",").split(","):
        code = item.strip().upper()
        if not code or code in seen:
            continue
        seen.add(code)
        normalized.append(code)
    return normalized


def _backtest_spec(payload: BacktestRunRequest, member: User, db: Session) -> BacktestSpec:
    owner_id = owned_user_id(member, payload.user_id)
    amount, source = simulation_cash(db, payload.cash_scope, payload.initial_cash, expected_cash=payload.expected_cash)
    return BacktestSpec(
        source_candidate_batch_id=payload.source_candidate_batch_id,
        portfolio_mode=payload.portfolio_mode,
        user_id=owner_id,
        codes=_normalize_codes(payload.code),
        strategy_name=payload.strategy_name,
        start_date=payload.start_date,
        end_date=payload.end_date,
        initial_cash=amount,
        cash_source=source,
        position_sizing_mode=payload.position_sizing_mode,
        lot_size=payload.lot_size,
        cash_allocation_pct=payload.cash_allocation_pct,
        max_open_positions=payload.max_open_positions,
    )


@router.post("/run", response_model=BacktestResultRead, status_code=status.HTTP_201_CREATED)
def run_backtest(
    payload: BacktestRunRequest,
    db: Session = Depends(get_db_session),
    member: User = Depends(require_member),
) -> BacktestResultRead:
    service = BacktestService(db)
    spec = _backtest_spec(payload, member, db)

    for attempt in range(LOCK_RETRY_ATTEMPTS):
        try:
            result = service.run_backtest(spec)
            db.commit()
            return result
        except OperationalError as exc:
            db.rollback()
            if "database is locked" not in str(exc).lower():
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
            if attempt == LOCK_RETRY_ATTEMPTS - 1:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Database is busy. Please retry the backtest in a few seconds.",
                ) from exc
            sleep(LOCK_RETRY_DELAY_SECONDS * (attempt + 1))
        except BacktestServiceError as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Database is busy. Please retry the backtest in a few seconds.",
    )


@router.get('/compare')
def compare_backtests(result_ids: list[int] = Query(min_length=2, max_length=4),
                      db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    if any(result_id <= 0 for result_id in result_ids) or len(set(result_ids)) != len(result_ids):
        raise HTTPException(status_code=422, detail='請選擇 2 至 4 筆不同的有效回測。')
    try:
        return BacktestComparisonService(db).compare(result_ids, member.id)
    except BacktestServiceError as exc:
        raise HTTPException(status_code=404, detail='找不到可存取的回測，無法比較。') from exc


@router.get("/{result_id}", response_model=BacktestResultRead)
def get_backtest_result(
    result_id: int,
    db: Session = Depends(get_db_session),
    member: User = Depends(require_member),
) -> BacktestResultRead:
    service = BacktestService(db)
    try:
        return service.get_backtest_result(result_id, owner_id=member.id)
    except BacktestServiceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get('/{result_id}/reference')
def backtest_reference(result_id: int, symbol: Literal['0050', 'TAIEX'], db: Session = Depends(get_db_session),
                       member: User = Depends(require_local_personal)):
    """Compare on the original valuation dates without changing the archived buy-and-hold result."""
    run = get_backtest_result(result_id, db, member).result
    if run.get('timeline_version') != 2 or not run.get('initial_cash'):
        raise HTTPException(409, '這份回測未保留完整的逐日估值，無法加入市場比較。')
    dates = [date.fromisoformat(p['date']) for p in run['equity_curve'] if p['phase'] == 'close']
    return build_references(db, dates, run['initial_cash'], daily_data_readiness.market_now(), symbol=symbol)[symbol]


@router.post('/preflight')
def preflight_backtest(payload: BacktestRunRequest, db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    spec = _backtest_spec(payload, member, db)
    try:
        return BacktestService(db).preflight(spec)
    except BacktestServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post('/prepare-history')
def prepare_backtest_history(payload: HistoryRequest, db: Session = Depends(get_db_session),
                             client=Depends(get_twstock_client)):
    try:
        return prepare_history(db, client, payload)
    except TradingCalendarServiceError as exc:
        raise HTTPException(status_code=503, detail='無法確認交易日曆，請稍後重試。') from exc
    except (StrategyServiceError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get('/{result_id}/snapshot')
def get_backtest_snapshot(result_id: int, db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    try:
        return BacktestService(db).get_experiment_snapshot(result_id, owner_id=member.id)
    except BacktestServiceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post('/{result_id}/rerun', response_model=BacktestResultRead, status_code=201)
def rerun_backtest(result_id: int, db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    try:
        result = BacktestService(db).rerun_backtest(result_id, owner_id=member.id)
        db.commit()
        return result
    except BacktestReplayUnavailable as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BacktestServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("", response_model=list[BacktestResultRead])
def list_backtest_results(
    limit: int = Query(default=20, ge=1, le=100),
    before_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db_session),
    member: User = Depends(require_member),
) -> list[BacktestResultRead]:
    return BacktestService(db).list_backtest_results(owner_id=member.id, limit=limit, before_id=before_id)
