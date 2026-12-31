from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.api.deps import get_db_session, require_local_personal
from backend.services.portfolio import holding_checks, holding_plans
from backend.services.portfolio.personal_assets import (
    AssetError, MAX_FILE_BYTES, ShareAnnotation, annotate_share_change, import_xlsx, read_assets, share_history_view,
    sync_attempt,
)


router = APIRouter(prefix='/personal-assets', tags=['personal-assets'],
                   dependencies=[Depends(require_local_personal)])


def _with_sync(result):
    sync = sync_attempt(result['snapshot'])
    if sync is not None:
        result['sync'] = sync
    return result


@router.get('')
def overview():
    try:
        return _with_sync(read_assets())
    except (OSError, AssetError) as exc:
        raise HTTPException(503, '本機資產快照暫時無法讀取。') from exc


@router.get('/checks')
def checks(db: Session = Depends(get_db_session)):
    try:
        return holding_checks.read_checks(db)
    except (OSError, AssetError) as exc:
        raise HTTPException(503, '持股檢查暫時無法讀取。') from exc


@router.post('/plans/history')
def plan_history(holding: holding_plans.Holding):
    # Use a request body to keep account and ticker pairs out of access logs.
    try:
        return dict(versions=holding_plans.history(holding))
    except (OSError, AssetError) as exc:
        raise HTTPException(503, '持有計畫版本暫時無法讀取。') from exc


@router.get('/history')
def history():
    try:
        return share_history_view()
    except (OSError, AssetError) as exc:
        raise HTTPException(503, '本機股數紀錄暫時無法讀取。') from exc


class AnnotationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: str = Field(min_length=1, max_length=128)
    expected: ShareAnnotation
    annotation: ShareAnnotation


@router.put('/history/annotation')
def annotate(payload: AnnotationRequest):
    try:
        if not annotate_share_change(payload.id, payload.expected, payload.annotation):
            raise HTTPException(409, '股數異動或註記已有變更，請重新讀取。')
    except (OSError, AssetError) as exc:
        raise HTTPException(503, '股數異動註記暫時無法儲存。') from exc
    return {'id': payload.id, 'annotation': payload.annotation}


@router.post('/import')
async def manual_import(request: Request):
    data = bytearray()
    async for block in request.stream():
        if len(data) + len(block) > MAX_FILE_BYTES:
            raise HTTPException(413, '檔案不可超過 5 MB。')
        data.extend(block)
    try:
        return _with_sync(await run_in_threadpool(import_xlsx, bytes(data)))
    except AssetError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, '無法儲存本機資產快照。') from exc
