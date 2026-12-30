from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_admin
from backend.db.repositories.user_repository import UserRepository
from backend.schemas.user import MemberCreate, MemberRead, MemberUpdate
from backend.services.accounts.user_service import UserService, UserServiceError


def require_member_management(request: Request, admin=Depends(require_admin)):
    if request.state.local_personal_mode:
        raise HTTPException(status_code=403, detail='本機單人工作區不提供成員管理。')
    return admin


router = APIRouter(prefix='/members', tags=['members'], dependencies=[Depends(require_member_management)])


@router.get('', response_model=list[MemberRead])
def list_members(db: Session = Depends(get_db_session)):
    return UserRepository(db).list_users()


@router.post('', response_model=MemberRead, status_code=201)
def create_member(payload: MemberCreate, db: Session = Depends(get_db_session)):
    try:
        user = UserService(db).create_member(payload)
    except UserServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    db.commit()
    return user


@router.patch('/{member_id}', response_model=MemberRead)
def update_member(member_id: int, payload: MemberUpdate,
                  admin=Depends(require_admin), db: Session = Depends(get_db_session)):
    try:
        user = UserService(db).set_member_enabled(member_id, payload.login_enabled, admin.id)
    except UserServiceError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    if user is None:
        raise HTTPException(status_code=404, detail='找不到對應的成員。')
    db.commit()
    return user
