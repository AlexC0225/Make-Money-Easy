"""Single-person research desk. Requests can never create orders or fills."""
from datetime import timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_local_personal
from backend.db.models.stock import Stock
from backend.db.models.user import User
from backend.db.models.watchlist import OpportunityDecision, USWatchItem, WatchlistItem
from backend.services.market.daily_panel import MarketUnavailable
from backend.services.market.market_pulse import market_pulse
from backend.services.portfolio.personal_assets import AssetError
from backend.services.portfolio.simulation_cash import CashChanged, CashScope
from backend.services.selection.daily_opportunities import build_opportunities
from backend.services.selection import forward_tracking, scenario_history
from backend.services.selection.scenario import size_scenario

router = APIRouter(prefix='/desk', tags=['desk'], dependencies=[Depends(require_local_personal)])


@router.get('/pulse')
def pulse(db: Session = Depends(get_db_session)):
    return market_pulse(db)


@router.get('/opportunities')
def opportunities(owner: CashScope = 'CCC', db: Session = Depends(get_db_session),
                  member=Depends(require_local_personal)):
    return build_opportunities(db, member.id, owner)


@router.get('/breakout/history')
def breakout_history(code: str = Query(pattern=r'^[0-9]{4,6}[A-Z]?$'), owner: CashScope = 'CCC',
                     years: int = 3, data_version: str | None = Query(default=None, pattern=r'^[a-f0-9]{64}$'),
                     db: Session = Depends(get_db_session)):
    if years not in (1, 3, 5):
        raise HTTPException(422, '可選擇近一年、三年或五年。')
    try:
        return scenario_history.history(db, code, owner, years, data_version)
    except MarketUnavailable as exc:
        raise HTTPException(409, '本機尚無這檔股票的收盤日線。') from exc
    except (scenario_history.HistoryUnavailable, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get('/breakout/forward')
def breakout_observations(code: str | None = Query(default=None, pattern=r'^[0-9]{4,6}[A-Z]?$'),
                          limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
                          search: str | None = Query(default=None, max_length=80)):
    return forward_tracking.forward_report(code=code, limit=limit, offset=offset, search=search)


class Scenario(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    owner: CashScope
    currency: Literal['TWD', 'USD']
    expected_cash: float = Field(gt=0, le=1e12)
    price: float = Field(ge=.001, le=1e9)
    budget: float = Field(gt=0, le=1e12)


@router.post('/scenario')
def scenario(body: Scenario):
    try:
        return size_scenario(**body.model_dump())
    except CashChanged as exc:
        raise HTTPException(409, str(exc)) from exc
    except AssetError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, '無法核對現金快照。') from exc


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    owner: CashScope
    action: Literal['track', 'skip']
    note: str | None = Field(default=None, max_length=400)
    revision: str = Field(pattern='^[a-f0-9]{24}$')


def _read(row):
    return dict(id=row.id, owner=row.owner, action=row.action, note=row.note,
                evidence=row.evidence,
                created_at=row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc))


def _history(user_id, owner):
    return (select(OpportunityDecision).where(OpportunityDecision.user_id == user_id,
                                              OpportunityDecision.owner == owner)
            .order_by(OpportunityDecision.id.desc()))


@router.get('/decisions')
def decisions(owner: CashScope = 'CCC', before: int | None = Query(default=None, ge=1),
              db: Session = Depends(get_db_session), member=Depends(require_local_personal)):
    query = _history(member.id, owner)
    if before:
        query = query.where(OpportunityDecision.id < before)
    rows = list(db.scalars(query.limit(51)))
    return dict(rows=[_read(row) for row in rows[:50]], more=len(rows) > 50)


def _track(db, user_id, evidence):
    code = evidence['code']
    if evidence['market'] == 'US':
        model, key = USWatchItem, dict(symbol=code)
    else:
        stock_id = db.scalar(select(Stock.id).where(Stock.code == code, Stock.is_active.is_(True)))
        if not stock_id:
            raise HTTPException(409, '標的狀態已改變，請重新載入。')
        model, key = WatchlistItem, dict(stock_id=stock_id)
    if not db.scalar(select(model.id).filter_by(user_id=user_id, **key)):
        db.add(model(user_id=user_id, **key))


@router.post('/decisions')
def decide(body: Decision, db: Session = Depends(get_db_session), member=Depends(require_local_personal)):
    view = build_opportunities(db, member.id, body.owner)
    evidence = next((item for group in ('picks', 'ongoing', 'observe', 'lapsed')
                     for item in view[group] if item['revision'] == body.revision), None)
    if evidence is None:
        raise HTTPException(409, '研究依據或帳戶範圍已變更，請重新載入並核對。')
    # Serialize a double click per owner. Keep later changes to a decision as separate history.
    db.scalar(select(User.id).where(User.id == member.id).with_for_update())
    previous = db.scalar(_history(member.id, body.owner).where(
        OpportunityDecision.evidence['revision'].as_string() == body.revision).limit(1))
    if body.action == 'track':
        _track(db, member.id, evidence)
    if previous and previous.action == body.action and previous.note == body.note:
        row = previous
    else:
        row = OpportunityDecision(user_id=member.id, owner=body.owner, action=body.action,
                                  note=body.note, evidence=evidence)
        db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, '關注清單已變更，請重新整理。') from exc
    return _read(row)
