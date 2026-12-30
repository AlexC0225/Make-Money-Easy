from collections.abc import Generator
from fastapi import Depends, HTTPException, Request

from sqlalchemy.orm import Session

from backend.api.local_access import local_personal_request
from backend.db.session import get_db
from backend.services.market.twstock_client import TwStockClient
from backend.services.accounts.auth_service import AuthService, SESSION_COOKIE
from backend.config import get_settings


def get_db_session() -> Generator[Session, None, None]:
    yield from get_db()


def get_twstock_client() -> TwStockClient:
    return TwStockClient()


def require_member(request: Request, db: Session = Depends(get_db_session)):
    auth = AuthService(db)
    user = auth.local_owner() if local_personal_request(request) else None
    request.state.local_personal_mode = user is not None
    if user is None:
        user = auth.current_user(request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise HTTPException(status_code=401, detail='請登入工作區。')
    return user


def require_local_personal(request: Request, member=Depends(require_member)):
    if not request.state.local_personal_mode:
        raise HTTPException(status_code=403, detail='此資料僅限本機單人工作區。')
    return member


def require_admin(user=Depends(require_member)):
    if not user.is_admin:
        raise HTTPException(status_code=403, detail='此操作需要管理權限。')
    return user


def owned_user_id(member, claimed_user_id: int | None = None) -> int:
    if claimed_user_id is not None and claimed_user_id != member.id:
        raise HTTPException(status_code=404, detail='找不到要求的個人資源。')
    return member.id


def require_trusted_request(request: Request):
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return
    origin = request.headers.get('origin')
    same_origin = f'{request.url.scheme}://{request.url.netloc}'
    if (request.headers.get('X-MME-Request') != '1'
            or (origin and origin not in [same_origin, *get_settings().cors_origins])):
        raise HTTPException(status_code=403, detail='請從工作區頁面重新送出操作。')
