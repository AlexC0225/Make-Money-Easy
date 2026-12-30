from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_member
from backend.config import get_settings
from backend.schemas.user import SingleUserResponse, UserLoginRequest, UserLoginResponse, UserWithAccountRead
from backend.services.accounts.auth_service import AuthService, LoginThrottled, SESSION_COOKIE

router = APIRouter(prefix='/users', tags=['users'])


@router.post('/login', response_model=UserLoginResponse)
def login_user(payload: UserLoginRequest, request: Request, response: Response,
               db: Session = Depends(get_db_session)):
    auth = AuthService(db)
    try:
        result = auth.login(payload.login, payload.password)
    except LoginThrottled:
        raise HTTPException(status_code=429, detail='登入嘗試過多，請 15 分鐘後再試。')
    if result is None:
        db.commit()
        raise HTTPException(status_code=401, detail='帳號或密碼不正確，或尚未啟用登入。')
    user, token = result
    auth.revoke(request.cookies.get(SESSION_COOKIE))
    db.commit()
    settings = get_settings()
    response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=settings.session_cookie_secure,
                        samesite='strict', max_age=settings.session_max_age_seconds, path='/')
    response.headers['Cache-Control'] = 'no-store'
    return UserLoginResponse(user=UserWithAccountRead.model_validate(user), active_user_id=user.id)


@router.post('/logout', status_code=204)
def logout_user(request: Request, response: Response, db: Session = Depends(get_db_session)):
    AuthService(db).revoke(request.cookies.get(SESSION_COOKIE))
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path='/', secure=get_settings().session_cookie_secure,
                           httponly=True, samesite='strict')


@router.get('/singleton', response_model=SingleUserResponse)
def get_singleton_user(user=Depends(require_member)):
    return SingleUserResponse(user=UserWithAccountRead.model_validate(user), active_user_id=user.id,
                              requires_setup=False)


@router.get('/me', response_model=UserLoginResponse)
def get_current_user(request: Request, user=Depends(require_member)):
    return UserLoginResponse(user=UserWithAccountRead.model_validate(user), active_user_id=user.id,
                             local_personal_mode=request.state.local_personal_mode)


@router.get('/{user_id}', response_model=UserWithAccountRead)
def get_user(user_id: int, user=Depends(require_member)):
    if user_id != user.id:
        raise HTTPException(status_code=404, detail='找不到對應的帳戶')
    return UserWithAccountRead.model_validate(user)
