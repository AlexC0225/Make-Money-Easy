from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe

from sqlalchemy import delete, select
from sqlalchemy.orm import joinedload

from backend.config import get_settings
from backend.core.security import verify_password
from backend.db.models.auth import AuthSession
from backend.db.models.user import User
from backend.db.repositories.user_repository import UserRepository


SESSION_COOKIE = 'mme_session'


class LoginThrottled(Exception):
    pass


def lock_credential_change(db):
    """Serialize login/reset, including password validation and session issuance."""
    connection = db.connection()
    if connection.dialect.name == 'sqlite':
        connection.exec_driver_sql('BEGIN IMMEDIATE')
    elif connection.dialect.name == 'postgresql':
        connection.exec_driver_sql('SELECT pg_advisory_xact_lock(5066054)')


def auth_now():
    return datetime.now(timezone.utc)


def token_hash(token):
    return sha256(token.encode('utf-8')).hexdigest()


class AuthService:
    def __init__(self, db):
        self.db = db
        self.users = UserRepository(db)

    def local_owner(self):
        # Even a disabled second identity makes this a multi-user workspace.
        users = list(self.db.scalars(select(User).options(joinedload(User.account)).limit(2)))
        if len(users) != 1:
            return None
        owner = users[0]
        if not owner.login_enabled or not owner.is_admin or owner.account is None:
            return None
        until = owner.login_locked_until
        if until is not None:
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            if until > auth_now():
                return None
        return owner

    def login(self, login: str, password: str):
        lock_credential_change(self.db)
        user = self.users.get_by_login(login)
        # Only operator-enabled identities authenticate; public/member creation remains closed.
        if user is None or not user.login_enabled:
            return None
        now = auth_now()
        locked_until = user.login_locked_until
        if locked_until is not None:
            if locked_until.tzinfo is None:
                locked_until = locked_until.replace(tzinfo=timezone.utc)
            if locked_until > now:
                raise LoginThrottled
            user.failed_login_count = 0
            user.login_locked_until = None
        if not verify_password(password, user.hashed_password):
            user.failed_login_count += 1
            if user.failed_login_count >= 5:
                user.login_locked_until = now + timedelta(minutes=15)
            self.db.flush()
            return None
        user.failed_login_count = 0
        user.login_locked_until = None
        token = token_urlsafe(32)
        self.db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
        self.db.add(AuthSession(token_hash=token_hash(token), user_id=user.id,
                               expires_at=now + timedelta(seconds=get_settings().session_max_age_seconds)))
        self.db.flush()
        return user, token

    def current_user(self, token: str | None):
        if not token or len(token) > 128:
            return None
        session = self.db.get(AuthSession, token_hash(token))
        if session is None:
            return None
        expiry = session.expires_at
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= auth_now():
            return None
        user = self.users.get_user(session.user_id)
        return user if user is not None and user.login_enabled else None

    def revoke(self, token: str | None):
        if token:
            self.db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(token)))
