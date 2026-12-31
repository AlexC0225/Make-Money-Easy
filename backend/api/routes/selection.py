"""Local-only selection. No caller-supplied evidence, prompts or batches of model calls."""
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_local_personal, simulation_cash
from backend.services.portfolio import personal_assets
from backend.services.portfolio.simulation_cash import CashScope
from backend.services.evidence import public_analysis
from backend.services.selection import selection_engine, selection_queue, selection_store
from backend.services.evidence.holding_evidence import public_material, revision
from backend.services.selection.selection_market import MarketUnavailable

Owner = Literal['CCC', 'YA']
router = APIRouter(prefix='/selection', tags=['selection'], dependencies=[Depends(require_local_personal)])


class Review(BaseModel):
    model_config = ConfigDict(extra='forbid')
    owner: Owner
    batch_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    code: str = Field(pattern=r'^[0-9A-Z]{4,8}$')
    generate: StrictBool = False
    expected_revision: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')


class ValidationCash(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    cash_scope: CashScope | None = None
    expected_cash: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    initial_cash: float | None = Field(default=None, gt=0, le=1e12)


def _view(db, member_id, owner, *, refresh=False, study_capital=None):
    try:
        study = None
        if refresh or study_capital is not None:
            study = selection_engine.refresh(db, fetch=refresh, study_capital=study_capital)
        response = selection_queue.view(db, member_id, owner, *selection_store.latest())
        if study:
            if study['batch_id'] != response['batch_id']:
                raise HTTPException(409, '選股批次已變更，請重新驗證。')
            response['validation'] = study
        return response
    except MarketUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    except selection_engine.SelectionBusy as exc:
        raise HTTPException(409, str(exc)) from None
    except (sqlite3.Error, OSError):
        raise HTTPException(503, '選股存檔無法使用，請檢查本機儲存空間。') from None


@router.get('')
def latest(owner: Owner, db: Session = Depends(get_db_session), member=Depends(require_local_personal)):
    return _view(db, member.id, owner)


@router.post('/refresh')
def refresh(owner: Owner, db: Session = Depends(get_db_session), member=Depends(require_local_personal)):
    return _view(db, member.id, owner, refresh=True)


@router.post('/validate')
def validate(owner: Owner, cash: ValidationCash | None = None, db: Session = Depends(get_db_session),
             member=Depends(require_local_personal)):
    cash = cash or ValidationCash()
    scope = cash.cash_scope if cash.initial_cash is not None else cash.cash_scope or owner
    amount, source = simulation_cash(db, scope, cash.initial_cash, expected_cash=cash.expected_cash)
    response = _view(db, member.id, owner, study_capital=amount)
    if source:
        response['validation']['cash_source'] = source
    return response


@router.post('/research')
def research(query: Review, db: Session = Depends(get_db_session), member=Depends(require_local_personal)):
    current = _view(db, member.id, query.owner)
    if query.batch_id != current['batch_id'] or current['stale']:
        raise HTTPException(409, '請先確認最新一批選股結果。')
    if query.code not in current['queue']:
        raise HTTPException(409, '此公司不在目前的優先研究清單。')
    if query.generate and not query.expected_revision:
        raise HTTPException(409, '請先讀取並核對這檔公司的公開資料。')
    db.rollback()
    docs, issues = public_material('TWD', query.code)
    version = revision('TWD', query.code, docs)
    if query.expected_revision and query.expected_revision != version:
        raise HTTPException(409, '公開資料已更新，請先重新核對原文。')
    analysis = public_analysis.analyze(personal_assets.SNAPSHOT_PATH.parent / 'research',
                                       'TWD', query.code, docs, query.generate)
    return dict(symbol=query.code, batch_id=query.batch_id, revision=version,
                documents=docs, limitations=issues, analysis=analysis)
