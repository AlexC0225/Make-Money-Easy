from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.services.portfolio.simulation_cash import CashScope


class ValidationPlan(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)

    strategy_name: str = Field(min_length=1, max_length=100)
    codes: list[str] = Field(default_factory=list, max_length=200)
    use_exclusions: bool = False
    start_date: date = Field(ge=date(1990, 1, 1))
    split_date: date | None = None
    end_date: date
    initial_cash: float = Field(default=1_000_000, gt=0, le=1e12)
    max_open_positions: int = Field(default=5, ge=1, le=20)
    cash_allocation_pct: float = Field(default=20, gt=0, le=100)
    slippage_bps: float = Field(default=10, ge=0, le=500)

    @field_validator('codes')
    @classmethod
    def validate_codes(cls, codes):
        normalized = sorted({code.strip().upper() for code in codes})
        if any(not code or len(code) > 16 or not code.isalnum() for code in normalized):
            raise ValueError('請填寫有效的股票代碼。')
        return normalized

    @model_validator(mode='after')
    def check_dates(self):
        if self.start_date >= self.end_date:
            raise ValueError('開始日必須早於結束日。')
        if self.split_date is not None and not self.start_date < self.split_date < self.end_date:
            raise ValueError('後段起日必須介於開始日與結束日之間。')
        if (self.end_date - self.start_date).days > 1827:
            raise ValueError('驗證期間最長為五年。')
        return self


class ValidationSubmission(ValidationPlan):
    """Only a new submission can select a snapshot. The worker always receives a fixed amount."""
    cash_scope: CashScope | None = None
    expected_cash: float | None = Field(default=None, gt=0, allow_inf_nan=False)
