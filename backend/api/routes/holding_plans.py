from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_local_personal
from backend.services.portfolio import holding_plans
from backend.services.portfolio.holding_technicals import holding_technicals
from backend.services.portfolio.personal_assets import AssetError


router = APIRouter(prefix='/personal-assets', tags=['holding-plans'],
                   dependencies=[Depends(require_local_personal)])


@router.get('/insights')
def insights(db: Session = Depends(get_db_session)):
    try:
        snapshot, plans = holding_plans.current()
    except (OSError, AssetError) as exc:
        raise HTTPException(503, '無法讀取本機持有計畫。') from exc
    if not snapshot:
        return dict(imported_at=None, insights={})
    positions = [(o, p) for o, summary in snapshot['summaries'].items() for p in summary['positions']]
    codes = sorted({p['symbol'] for _, p in positions if p['currency'] == 'TWD'})
    readings = holding_technicals(db, codes) if codes else {}
    results = {}
    for owner, p in positions:
        code = holding_plans.key(owner, p)
        if p['currency'] == 'USD':
            reading = dict(level='unknown', status='按需分析',
                           explanation='單人模式會以美股代碼查詢公開行情與新聞，不傳送帳戶或股數。個股研究也可匯入 CSV。')
        else:
            reading = readings.get(p['symbol']) or dict(level='unknown', status='資料待確認',
                                                         explanation='本機尚無可核對的收盤資料。')
        results[code] = {**reading, **plans.get(code, {})}
    return dict(imported_at=snapshot['imported_at'], insights=results)


@router.put('/plan')
def save_plan(payload: holding_plans.Update):
    try:
        return holding_plans.save(payload)
    except holding_plans.Changed as exc:
        raise HTTPException(409, '持股或計畫已更新，請重新檢查。') from exc
    except (OSError, AssetError) as exc:
        raise HTTPException(503, '無法寫入本機持有計畫。') from exc
