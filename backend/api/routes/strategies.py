from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, get_twstock_client, require_member, owned_user_id
from backend.schemas.strategy import (
    AutomationConfigRead,
    AutomationConfigUpdateRequest,
    StrategyDefinitionRead,
    StrategyRunRequest,
    StrategySignalRead,
)
from backend.services.trading.automation_service import AutomationService, AutomationServiceError, AutomationConfigConflict, AutomationConfigValidationError
from backend.services.research.strategy_service import StrategyService, StrategyServiceError
from backend.services.market.twstock_client import TwStockClient
from backend.schemas.candidate import CandidateBatchRequest
from backend.services.research.candidate_research_service import CandidateResearchService
from backend.services.research.candidate_market import SLICED, invalid_archives, stream_snapshot
from backend.services.research.candidate_backtest_source import CandidateBacktestSource, CandidateBacktestSourceError
from backend.core.research_context import research_capabilities

router = APIRouter(prefix="/strategies", tags=["strategies"])


@router.get('/research-capabilities', dependencies=[Depends(require_member)])
def get_research_capabilities():
    return research_capabilities()


@router.post('/candidate-batches', status_code=201, dependencies=[Depends(require_member)])
def create_candidate_batch(payload: CandidateBatchRequest, db: Session = Depends(get_db_session)):
    try:
        result = CandidateResearchService(db).generate(payload.strategy_name, payload.codes, payload.analysis_context)
        db.commit()
        return result
    except StrategyServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get('/candidate-batches', dependencies=[Depends(require_member)])
def list_candidate_batches(strategy_name: str | None = None,
                           analysis_context: Literal['after_close', 'intraday'] = 'after_close',
                           limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0),
                           db: Session = Depends(get_db_session)):
    return CandidateResearchService(db).list(strategy_name, analysis_context, limit, offset)


@router.get('/candidate-batches/{batch_id}', dependencies=[Depends(require_member)])
def get_candidate_batch(batch_id: str, industry: str | None = None, db: Session = Depends(get_db_session)):
    result = CandidateResearchService(db).get(batch_id, industry=industry)
    if result is None:
        raise HTTPException(status_code=404, detail='找不到此候選批次。')
    return result


@router.get('/candidate-batches/{batch_id}/snapshot', dependencies=[Depends(require_member)])
def get_candidate_snapshot(batch_id: str, db: Session = Depends(get_db_session)):
    result = CandidateResearchService(db).get(batch_id, snapshot=True)
    if result is None:
        raise HTTPException(status_code=404, detail='找不到此候選批次。')
    if result.get('price_storage') == SLICED:
        if invalid_archives(db, result, result['market']):
            raise HTTPException(status_code=409, detail='原候選行情分段缺少或內容不一致。')
        return StreamingResponse(stream_snapshot(db, result), media_type='application/json')
    return result


@router.get('/candidate-batches/{batch_id}/backtest-context', dependencies=[Depends(require_member)])
def get_candidate_backtest_context(batch_id: str, code: str = Query(min_length=1), db: Session = Depends(get_db_session)):
    try:
        return CandidateBacktestSource(db).describe(batch_id, code)
    except CandidateBacktestSourceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/catalog", response_model=list[StrategyDefinitionRead])
def list_strategy_catalog(
    db: Session = Depends(get_db_session),
) -> list[StrategyDefinitionRead]:
    return StrategyService(db).list_strategy_definitions()


@router.post("/run", response_model=StrategySignalRead)
def run_strategy(
    payload: StrategyRunRequest,
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> StrategySignalRead:
    service = StrategyService(db)
    user_id = owned_user_id(member, payload.user_id)
    try:
        result = service.run_strategy(
            code=payload.code.strip(),
            strategy_name=payload.strategy_name,
            user_id=user_id if payload.scope == 'personal' else None,
            execute_trade=payload.execute_trade,
            position_sizing_mode=payload.position_sizing_mode,
            buy_quantity=payload.buy_quantity,
            cash_allocation_pct=payload.cash_allocation_pct,
            twstock_client=client,
        )
        db.commit()
        return result
    except StrategyServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/automation/{user_id}", response_model=AutomationConfigRead)
def get_automation_config(
    user_id: int,
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> AutomationConfigRead:
    service = AutomationService(db, client)
    try:
        config = service.get_or_create_config(owned_user_id(member, user_id))
        db.commit()
        return config
    except AutomationServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.put("/automation/{user_id}", response_model=AutomationConfigRead)
def update_automation_config(
    user_id: int,
    payload: AutomationConfigUpdateRequest,
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> AutomationConfigRead:
    service = AutomationService(db, client)
    try:
        config = service.update_config(owned_user_id(member, user_id), payload)
        db.commit()
        return config
    except AutomationConfigConflict as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail={
            'code': 'config_version_conflict', 'message': str(exc),
            'current': exc.current.model_dump(mode='json'),
        }) from exc
    except AutomationConfigValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=[{
            'loc': ['body', exc.field], 'type': 'value_error', 'msg': str(exc),
        }]) from exc
    except AutomationServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/signals", response_model=list[StrategySignalRead])
def list_signals(
    scope: Literal['market', 'personal'] = Query(default='market'),
    analysis_context: Literal['after_close', 'intraday'] = Query(default='after_close'),
    strategy_version: str | None = Query(default=None, min_length=1),
    strategy_name: str | None = Query(default=None),
    industry: str | None = Query(default=None),
    latest_only: bool = Query(default=False),
    limit: int | None = Query(default=None, ge=1, le=1000),
    db: Session = Depends(get_db_session),
    member=Depends(require_member),
) -> list[StrategySignalRead]:
    service = StrategyService(db)
    return service.list_signals(
        scope=scope,
        analysis_context=analysis_context,
        strategy_version=strategy_version,
        owner_id=member.id if scope == 'personal' else None,
        strategy_name=strategy_name,
        industry=industry,
        latest_only=latest_only,
        limit=limit,
    )
