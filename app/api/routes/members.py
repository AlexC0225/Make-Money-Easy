from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, require_admin
from app.db.repositories.user_repository import UserRepository
from app.schemas.user import MemberCreate, MemberRead, MemberUpdate
from app.services.user_service import UserService, UserServiceError


router = APIRouter(prefix='/members', tags=['members'], dependencies=[Depends(require_admin)])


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
