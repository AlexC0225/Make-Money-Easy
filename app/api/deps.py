from collections.abc import Generator
from fastapi import Depends, HTTPException, Request

from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.twstock_client import TwStockClient
from app.services.auth_service import AuthService, SESSION_COOKIE
from app.config import get_settings


def get_db_session() -> Generator[Session, None, None]:
    yield from get_db()


def get_twstock_client() -> TwStockClient:
    return TwStockClient()


def require_member(request: Request, db: Session = Depends(get_db_session)):
    user = AuthService(db).current_user(request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise HTTPException(status_code=401, detail='請登入工作區。')
    return user


def require_admin(user=Depends(require_member)):
    if not user.is_admin:
        raise HTTPException(status_code=403, detail='此操作需要管理權限。')
    return user


def require_trusted_request(request: Request):
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return
    origin = request.headers.get('origin')
    same_origin = f'{request.url.scheme}://{request.url.netloc}'
    if (request.headers.get('X-MME-Request') != '1'
            or (origin and origin not in [same_origin, *get_settings().cors_origins])):
        raise HTTPException(status_code=403, detail='請從工作區頁面重新送出操作。')
