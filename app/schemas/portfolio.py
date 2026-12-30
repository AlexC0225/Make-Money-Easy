from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class PositionAssessmentRead(BaseModel):
    checked_at: datetime
    strategy_name: str
    strategy_note: str | None = None
    status: Literal['evaluated', 'unevaluated']
    signal: str | None = None
    reason: str
    execution_status: str
    execution_message: str


class PositionRead(BaseModel):
    last_assessment: PositionAssessmentRead | None = None
    stock_code: str
    stock_name: str
    quantity: int
    avg_cost: float
    market_price: float
    unrealized_pnl: float
    realized_pnl: float
    updated_at: datetime


class TradeRead(BaseModel):
    quote_evidence: dict | None = None
    id: int
    order_id: int
    stock_code: str
    stock_name: str
    side: str
    fill_price: float
    fill_quantity: int
    fee: int
    tax: int
    executed_at: datetime


class OrderRead(BaseModel):
    id: int
    stock_code: str
    stock_name: str
    side: str
    quantity: int
    status: str
    filled_quantity: int
    avg_fill_price: float | None
    rejection_code: str | None = None
    rejection_reason: str | None = None
    quote_evidence: dict | None = None
    created_at: datetime


class PortfolioSummaryRead(BaseModel):
    user_id: int
    available_cash: float
    frozen_cash: float
    market_value: float
    total_equity: float
    unrealized_pnl: float
    realized_pnl: float


class ManualPositionInput(BaseModel):
    code: str = Field(min_length=1, max_length=16)
    quantity: int = Field(gt=0)
    avg_cost: float = Field(gt=0)
    market_price: float | None = Field(default=None, gt=0)


class PortfolioBootstrapRequest(BaseModel):
    user_id: int | None = None
    username: str = Field(min_length=3, max_length=64)
    email: EmailStr
    initial_cash: float = Field(gt=0)
    available_cash: float = Field(ge=0)
    positions: list[ManualPositionInput] = Field(default_factory=list)


class PortfolioBootstrapResponse(BaseModel):
    user_id: int
    username: str
    email: EmailStr
    initial_cash: float
    available_cash: float
    market_value: float
    total_equity: float
    positions: list[PositionRead]
