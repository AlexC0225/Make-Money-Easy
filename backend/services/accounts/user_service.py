from secrets import token_urlsafe

from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from backend.core.security import hash_password
from backend.db.models.auth import AuthSession
from backend.db.models.automation import AutomationConfig
from backend.services.accounts.auth_service import lock_credential_change
from backend.db.repositories.user_repository import UserRepository
from backend.schemas.user import MemberCreate, UserCreate


class UserServiceError(Exception):
    pass


class UserService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.user_repository = UserRepository(session)

    def initialize_local_workspace(self):
        """Only first use creates an owner. Existing identities are never modified."""
        lock_credential_change(self.session)
        if self.user_repository.get_single_user() is None:
            # No shared default credential. The operator can set a password later.
            self.create_user(UserCreate(username='local', email='local@example.com'), token_urlsafe(48))

    def create_user(self, payload: UserCreate, password: str):
        self._validate_password(password)
        existing_workspace_user = self.user_repository.get_single_user()
        if existing_workspace_user is not None:
            raise UserServiceError('Workspace already exists; add fixed members through member administration.')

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

    def create_member(self, payload: MemberCreate):
        lock_credential_change(self.session)
        if (self.user_repository.get_by_login(payload.username) is not None
                or self.user_repository.get_by_login(str(payload.email)) is not None):
            raise UserServiceError('帳號或電子郵件已被使用。')
        user = self.user_repository.create_user(
            payload.username, str(payload.email), hash_password(payload.password),
        )
        self.user_repository.create_account(user.id, 1_000_000)
        user.login_enabled = True
        self.session.flush()
        return user

    def set_member_enabled(self, member_id: int, enabled: bool, acting_admin_id: int):
        lock_credential_change(self.session)
        user = self.user_repository.get_user(member_id)
        if user is None:
            return None
        if not enabled and (member_id == acting_admin_id or user.is_admin):
            raise UserServiceError('此入口不能停用管理者帳號。')
        user.login_enabled = enabled
        if not enabled:
            self.session.execute(delete(AuthSession).where(AuthSession.user_id == member_id))
            self.session.execute(update(AutomationConfig).where(
                AutomationConfig.user_id == member_id, AutomationConfig.enabled.is_(True),
            ).values(enabled=False, version=AutomationConfig.version + 1))
        self.session.flush()
        return user

    def initialize_credentials(self, login: str, password: str):
        self._validate_password(password)
        lock_credential_change(self.session)
        user = self.user_repository.get_by_login(login)
        if user is None:
            raise UserServiceError("User not found.")
        user.hashed_password = hash_password(password)
        if user.id == self.user_repository.get_single_user().id:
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
