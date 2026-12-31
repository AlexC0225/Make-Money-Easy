from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator
from pydantic_core import PydanticCustomError

from backend.config import get_settings
from backend.core.research_context import INTRADAY_UNAVAILABLE_REASON
from backend.schemas.stock import DailyDataReadinessRead
from backend.services.portfolio.simulation_cash import CashScope
from backend.services.trading.position_sizing_service import POSITION_SIZING_CASH_PERCENT, POSITION_SIZING_FIXED_SHARES


class StrategyDefinitionRead(BaseModel):
    version: str
    minimum_required_history: int
    analysis_context: str
    paper_execution_policy: dict = Field(default_factory=dict)
    name: str
    title: str
    description: str
    trade_frequency: str
    execution_timing: str
    is_long_only: bool


class StrategyExecutionRead(BaseModel):
    order_id: int | None = None
    rejection_code: str | None = None
    quote_evidence: dict | None = None
    applied: bool
    action: str
    quantity: int
    status: str
    message: str
    available_cash: float | None = None
    market_value: float | None = None
    total_equity: float | None = None


class ExecutionIdentityRead(BaseModel):
    key: str
    attempt: int
    disposition: Literal['new', 'replayed', 'retry']
    original_signal_id: int
    retry_of_id: int | None = None
    replay_count: int


class StrategySignalRead(BaseModel):
    execution_identity: ExecutionIdentityRead | None = None
    strategy_version: str
    analysis_context: str
    analysis_batch_id: str
    scope: Literal['market', 'personal']
    portfolio_context: dict | None = None
    data_readiness: DailyDataReadinessRead | None = None
    actionable: bool = False
    id: int
    strategy_name: str
    stock_code: str
    stock_name: str
    industry: str | None = None
    signal: str
    signal_reason: str | None = None
    signal_time: datetime
    created_at: datetime | None = None
    snapshot: dict
    execution: StrategyExecutionRead | None = None


class StrategyRunRequest(BaseModel):
    scope: Literal['market', 'personal'] = 'personal'
    user_id: int | None = Field(default=None, ge=1)
    code: str = Field(min_length=1)
    strategy_name: str = Field(min_length=1)
    execute_trade: bool = False
    position_sizing_mode: Literal["fixed_shares", "cash_percent"] = POSITION_SIZING_FIXED_SHARES
    buy_quantity: int = Field(default=1000, gt=0)
    cash_allocation_pct: float = Field(default=10.0, gt=0, le=100)

    @model_validator(mode="after")
    def validate_sizing_mode(self):
        if self.scope == 'market' and self.execute_trade:
            raise ValueError('Market analysis cannot execute a personal trade.')
        lot_size = get_settings().default_lot_size
        if self.position_sizing_mode == POSITION_SIZING_FIXED_SHARES and self.buy_quantity % lot_size != 0:
            raise ValueError(f"buy_quantity must be a multiple of {lot_size}.")
        return self


class AutomationConfigRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    policy_compatible: bool = False
    current_policies: dict | None = None
    execution_policy: dict | None = None
    allocation_policy: dict | None = None
    version: int
    lot_size: int = Field(default_factory=lambda: get_settings().default_lot_size)
    user_id: int
    enabled: bool
    strategy_name: str
    position_sizing_mode: Literal["fixed_shares", "cash_percent"]
    buy_quantity: int
    cash_allocation_pct: float
    max_open_positions: int
    updated_at: datetime | None = None


class AutomationConfigUpdateRequest(BaseModel):
    expected_version: int = Field(gt=0, strict=True)
    enabled: bool = True
    strategy_name: str = Field(min_length=1)
    position_sizing_mode: Literal["fixed_shares", "cash_percent"] = POSITION_SIZING_FIXED_SHARES
    buy_quantity: int = Field(default=1000, gt=0, le=2147483647, strict=True, validate_default=True)
    cash_allocation_pct: float = Field(default=10.0, gt=0, le=100, allow_inf_nan=False)
    max_open_positions: int = Field(default_factory=lambda: get_settings().max_open_positions, gt=0, le=2147483647, strict=True)

    @field_validator('buy_quantity')
    @classmethod
    def validate_buy_quantity(cls, value: int, info: ValidationInfo):
        lot_size = get_settings().default_lot_size
        if info.data.get('position_sizing_mode') == POSITION_SIZING_FIXED_SHARES and value % lot_size != 0:
            raise PydanticCustomError('round_lot', 'buy_quantity must be a multiple of {lot_size}.', {'lot_size': lot_size})
        return value


class BacktestResultRead(BaseModel):
    experiment: dict | None = None
    source_result_id: int | None = None
    rerun_available: bool = False
    rerun_unavailable_reason: str | None = None
    engine_version: str | None = None
    data_version: str | None = None
    version_status: Literal['recorded', 'unknown'] = 'unknown'
    performance_status: Literal["recorded", "unknown"] = "unknown"
    execution_policy_status: Literal["recorded", "legacy_same_close", "unknown"] = "unknown"
    execution_policy_notice: str | None = None
    id: int
    strategy_name: str
    stock_code: str
    stock_name: str
    portfolio_codes: list[str] = Field(default_factory=list)
    is_portfolio: bool = False
    start_date: date
    end_date: date
    total_return: float
    max_drawdown: float
    win_rate: float | None
    profit_factor: float | None
    sharpe_ratio: float | None
    result: dict
    created_at: datetime


class BacktestRunRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    analysis_context: Literal['after_close', 'intraday'] = 'after_close'
    source_candidate_batch_id: str | None = Field(default=None, min_length=1, max_length=36)
    portfolio_mode: bool = False
    user_id: int | None = Field(default=None, ge=1)
    code: str = Field(default="")
    strategy_name: str = Field(min_length=1)
    start_date: date
    end_date: date
    initial_cash: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    cash_scope: CashScope | None = None
    expected_cash: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    position_sizing_mode: Literal["fixed_shares", "cash_percent"] = POSITION_SIZING_FIXED_SHARES
    lot_size: int = Field(default=1000, gt=0)
    cash_allocation_pct: float = Field(default=10.0, gt=0, le=100)
    max_open_positions: int = Field(default_factory=lambda: get_settings().max_open_positions, gt=0)

    @field_validator('analysis_context')
    @classmethod
    def validate_analysis_context(cls, value):
        if value == 'intraday':
            raise ValueError(INTRADAY_UNAVAILABLE_REASON)
        return value

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date.")
        lot_size = get_settings().default_lot_size
        if self.position_sizing_mode == POSITION_SIZING_FIXED_SHARES and self.lot_size % lot_size != 0:
            raise ValueError(f"lot_size must be a multiple of {lot_size}.")
        return self
