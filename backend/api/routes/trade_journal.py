from datetime import date, time, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from backend.api.deps import get_db_session, require_member
from backend.db.models.trade_decision import TradeDecision
from backend.services.market import daily_data_readiness
from backend.services.portfolio.trade_journal import candidate_evidence, describe_decision
from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError


router = APIRouter(prefix='/trade-journal', tags=['trade-journal'])


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    batch_id: str = Field(min_length=1, max_length=36)
    code: str = Field(min_length=1, max_length=16)
    choice: Literal['follow', 'skip', 'watch']
    rationale: str = Field(min_length=1, max_length=600)


class FillRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    side: Literal['BUY', 'SELL']
    price: float = Field(ge=0.0001, le=1e9, allow_inf_nan=False)
    trade_date: date
    note: str = Field(default='', max_length=600)


@router.post('', status_code=201)
def record(payload: DecisionRequest, db: Session = Depends(get_db_session), member=Depends(require_member)):
    try:
        signal_day, evidence = candidate_evidence(db, payload.batch_id, payload.code)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    decision = TradeDecision(owner_id=member.id, created_at=daily_data_readiness.market_now().astimezone(timezone.utc),
                             signal_day=signal_day, evidence=evidence, **payload.model_dump())
    db.add(decision)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, '已記錄這筆取捨，請到交易日誌查看。') from exc
    return describe_decision(db, decision)


@router.get('')
def journal(before: int | None = None, limit: int = Query(20, ge=1, le=50),
            db: Session = Depends(get_db_session), member=Depends(require_member)):
    query = select(TradeDecision).where(TradeDecision.owner_id == member.id)
    if before is not None:
        query = query.where(TradeDecision.id < before)
    return [describe_decision(db, row) for row in db.scalars(query.order_by(TradeDecision.id.desc()).limit(limit))]


@router.post('/{decision_id}/fills')
def add_fill(decision_id: int, payload: FillRequest,
             db: Session = Depends(get_db_session), member=Depends(require_member)):
    item = db.scalar(select(TradeDecision).where(TradeDecision.owner_id == member.id, TradeDecision.id == decision_id))
    if item is None:
        raise HTTPException(404, '找不到這筆交易決策。')
    expected_side = {0: 'BUY', 1: 'SELL'}.get(len(item.fills))
    if item.choice == 'skip' or payload.side != expected_side:
        raise HTTPException(409, '請確認這筆決策的進出場順序。')
    now = daily_data_readiness.market_now()
    if (not item.signal_day < payload.trade_date <= now.date()
            or (item.fills and payload.trade_date < date.fromisoformat(item.fills[0]['trade_date']))):
        raise HTTPException(422, '請填入訊號日後的實際成交日期，出場日期不可早於進場。')
    if payload.trade_date == now.date() and now.time() < time(9):
        raise HTTPException(422, '今日尚未開盤，無法登記今日成交。')
    try:
        calendar = TradingCalendarService()
        if (not calendar.is_trading_day(payload.trade_date)
                or (payload.trade_date < now.date() and payload.trade_date in calendar.confirmed_closures([payload.trade_date]))):
            raise HTTPException(422, '成交日期必須為交易日。')
    except TradingCalendarServiceError as exc:
        raise HTTPException(503, '無法確認交易日曆。') from exc
    item.fills = [*item.fills, {**payload.model_dump(mode='json'), 'recorded_at': now.isoformat()}]
    try:
        db.commit()
    except StaleDataError as exc:
        db.rollback()
        raise HTTPException(409, '此筆交易已有更新，請重新整理。') from exc
    return describe_decision(db, item)
