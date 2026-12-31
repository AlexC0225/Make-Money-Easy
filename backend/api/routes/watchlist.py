from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, get_twstock_client, require_member, owned_user_id
from backend.schemas.watchlist import WatchlistCreateRequest, WatchlistItemRead, WatchlistQuote
from backend.services.market.twstock_client import TwStockClient
from backend.services.research.watchlist_quotes import watchlist_quotes
from backend.services.research.watchlist_service import WatchlistService, WatchlistServiceError

router = APIRouter(prefix="/watchlist", tags=["watchlist"])


@router.get('/quotes')
def list_watchlist_quotes(
    user_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db_session),
    member=Depends(require_member),
) -> list[WatchlistQuote]:
    return watchlist_quotes(db, owned_user_id(member, user_id))


@router.get('/exclusions')
def list_exclusions(db: Session = Depends(get_db_session), member=Depends(require_member)):
    return WatchlistService(db, TwStockClient()).exclusions(member.id)


@router.put('/exclusions/{code}', status_code=204)
def exclude_stock(code: str, db: Session = Depends(get_db_session), member=Depends(require_member)):
    try:
        WatchlistService(db, TwStockClient()).exclude(member.id, code, True)
        db.commit()
    except WatchlistServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete('/exclusions/{code}', status_code=204)
def restore_stock(code: str, db: Session = Depends(get_db_session), member=Depends(require_member)):
    try:
        WatchlistService(db, TwStockClient()).exclude(member.id, code, False)
        db.commit()
    except WatchlistServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("", response_model=list[WatchlistItemRead])
def list_watchlist(
    user_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> list[WatchlistItemRead]:
    return WatchlistService(db, client).list_items(user_id=owned_user_id(member, user_id))


@router.post("", response_model=WatchlistItemRead, status_code=status.HTTP_201_CREATED)
def add_watchlist_item(
    payload: WatchlistCreateRequest,
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> WatchlistItemRead:
    service = WatchlistService(db, client)
    try:
        user_id = owned_user_id(member, payload.user_id)
        if payload.market == 'US':
            if not db.info.get('local_personal_mode'):
                raise HTTPException(403, '美股關注限本機帳戶使用。')
            item = service.add_us_item(user_id, payload.code, payload.note)
        else:
            item = service.add_item(user_id=user_id, code=payload.code, note=payload.note)
        db.commit()
        return item
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, '關注清單已變更，請重新整理。') from exc
    except WatchlistServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.delete("/{code}", status_code=status.HTTP_204_NO_CONTENT)
def remove_watchlist_item(
    code: str,
    user_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> None:
    service = WatchlistService(db, client)
    try:
        service.remove_item(user_id=owned_user_id(member, user_id), code=code)
        db.commit()
    except WatchlistServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
