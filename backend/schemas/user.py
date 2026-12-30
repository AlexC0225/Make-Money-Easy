from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class AccountRead(BaseModel):
    id: int
    user_id: int
    initial_cash: float
    available_cash: float
    frozen_cash: float
    market_value: float
    total_equity: float

    model_config = ConfigDict(from_attributes=True)


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    email: EmailStr
    initial_cash: float = Field(default=1_000_000, gt=0)


class UserLoginRequest(BaseModel):
    login: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class UserRead(BaseModel):
    id: int
    username: str
    email: EmailStr
    created_at: datetime
    is_admin: bool

    model_config = ConfigDict(from_attributes=True)


class UserWithAccountRead(UserRead):
    account: AccountRead


class UserLoginResponse(BaseModel):
    user: UserWithAccountRead
    active_user_id: int
    local_personal_mode: bool = False


class SingleUserResponse(BaseModel):
    user: UserWithAccountRead | None = None
    active_user_id: int | None = None
    requires_setup: bool


class MemberCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r'^\S(?:.*\S)?$')
    email: EmailStr
    password: str = Field(min_length=15, max_length=128, repr=False)

    model_config = ConfigDict(extra='forbid')


class MemberRead(UserRead):
    login_enabled: bool


class MemberUpdate(BaseModel):
    login_enabled: bool = Field(strict=True)

    model_config = ConfigDict(extra='forbid')
