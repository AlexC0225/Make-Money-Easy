from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.models.auth import AuthSession
from app.services.auth_service import lock_credential_change
from app.db.repositories.user_repository import UserRepository
from app.schemas.user import UserCreate


class UserServiceError(Exception):
    pass


class UserService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.user_repository = UserRepository(session)

    def create_user(self, payload: UserCreate, password: str):
        self._validate_password(password)
        existing_workspace_user = self.user_repository.get_single_user()
        if existing_workspace_user is not None:
            raise UserServiceError("Only one workspace user is supported.")

        existing_user = self.user_repository.get_by_identity(payload.username, payload.email)
        if existing_user is not None:
            raise UserServiceError("Username or email already exists.")

        user = self.user_repository.create_user(
            username=payload.username,
            email=payload.email,
            hashed_password=hash_password(password),
        )
        self.user_repository.create_account(user_id=user.id, initial_cash=payload.initial_cash)
        user.is_admin = True
        user.login_enabled = True
        self.session.flush()
        self.session.refresh(user)
        return user

    def get_single_user(self):
        return self.user_repository.get_single_user()

    def initialize_credentials(self, login: str, password: str):
        self._validate_password(password)
        lock_credential_change(self.session)
        user = self.user_repository.get_by_login(login)
        if user is None:
            raise UserServiceError("User not found.")
        if user.id != self.user_repository.get_single_user().id:
            raise UserServiceError('Multi-member access is not enabled yet.')
        user.hashed_password = hash_password(password)
        user.is_admin = True
        user.login_enabled = True
        user.failed_login_count = 0
        user.login_locked_until = None
        self.session.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
        self.session.flush()
        return user

    @staticmethod
    def _validate_password(password: str):
        if not 15 <= len(password) <= 128:
            raise UserServiceError('Password must contain 15 to 128 characters.')
