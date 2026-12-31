"""Local holding review. No free-form prompt or externally supplied documents."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_local_personal
from backend.services.portfolio import holding_plans, personal_assets as assets
from backend.services.evidence import public_analysis
from backend.services.evidence.holding_evidence import public_material, revision
from backend.services.portfolio.holding_technicals import holding_technicals

router = APIRouter(prefix='/personal-assets', tags=['holding-research'],
                   dependencies=[Depends(require_local_personal)])


class Query(BaseModel):
    model_config = ConfigDict(extra='forbid')
    owner: Literal['CCC', 'YA']
    currency: Literal['TWD', 'USD']
    symbol: str = Field(min_length=1, max_length=16, pattern=r'^[A-Z0-9][A-Z0-9.-]*$')
    generate: StrictBool = False
    expected_revision: str | None = Field(default=None, pattern='^[a-f0-9]{64}$')


def _holding(query):
    try:
        snapshot, plans = holding_plans.current()
    except (OSError, assets.AssetError):
        raise HTTPException(503, '無法核對本機持股與計畫。') from None
    key = holding_plans.key(query.owner, query.model_dump())
    if not snapshot or not any(holding_plans.key(query.owner, p) == key
                               for p in snapshot['summaries'][query.owner]['positions']):
        raise HTTPException(404, '這個帳戶目前沒有該部位。')
    return snapshot['imported_at'], plans.get(key, {}).get('plan')


def _review(plan, documents, technical):
    # Search only the retrieved original text locally, never a model's interpretation.
    terms = ('毛利率', '營益率', '毛利', '營業利益', '營收', '獲利', '訂單', '出貨',
             '庫存', '現金流', '資本支出', '產能', '股利', '配息', '法說會', '新產品', '合約')
    checks = []
    if plan:
        text = ' '.join(plan[k] for k in ('review', 'thesis', 'invalidation'))
        for term in terms:
            if term in text and not (term == '毛利' and '毛利率' in text):
                refs = [doc['id'] for doc in documents if term in doc['text'] or (
                    term == '營收' and doc['kind'] == 'quarterly' and '營業收入' in doc['text'])]
                checks.append(dict(term=term, references=refs,
                                   status='有相關原文，待核對' if refs else '資料不足'))
    return dict(plan=plan, checks=checks, technical=technical,
                thesis_status='已儲存計畫' if plan else '尚未記錄持有理由',
                # The generic technical summary cannot establish a personal exit trigger.
                planned_response=plan.get('response') if plan and plan.get('exit_rule') else None)


@router.get('/research/status')
def status():
    return dict(connection=public_analysis.connection_state(),
                usage_url='https://chatgpt.com/settings/usage', automatic_generation=False)


@router.post('/research')
def research(query: Query, db: Session = Depends(get_db_session)):
    stamp, plan = _holding(query)
    docs, issues = public_material(query.currency, query.symbol)
    version = revision(query.currency, query.symbol, docs)
    if query.expected_revision and query.expected_revision != version:
        raise HTTPException(409, '公開資料已更新，請重新查看來源。')
    if query.currency == 'TWD':
        technical = holding_technicals(db, [query.symbol])[query.symbol]
    else:
        technical = dict(level='unknown', status='請至美股個股研究查核價格條件。')
    # No DB transaction needs to stay open during a remote inference.
    db.rollback()
    analysis = public_analysis.analyze(assets.SNAPSHOT_PATH.parent / 'research',
                                       query.currency, query.symbol, docs, query.generate)
    if query.generate:
        current, latest = _holding(query)
        if stamp != current or latest != plan:
            raise HTTPException(409, '帳戶資料已更新，請重新查看目前的持有理由。')
    return dict(owner=query.owner, currency=query.currency, symbol=query.symbol, imported_at=stamp,
                revision=version, documents=docs, limitations=issues, analysis=analysis,
                review=_review(plan, docs, technical))
