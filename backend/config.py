from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Make Money Easy"
    env: str = "development"
    debug: bool = True
    shared_deployment: bool = False
    local_personal_mode: bool = True
    local_proxy_key_file: Path | None = None
    api_v1_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./data/backend.db"
    job_log_dir: str = "./data/logs"
    default_lot_size: int = 1000
    default_cash_allocation_pct: float = Field(default=10.0, gt=0, le=100)
    max_open_positions: int = Field(default=20, gt=0)
    default_fee_rate: float = Field(default=0.001425, ge=0)
    default_tax_rate: float = Field(default=0.003, ge=0)
    quote_max_age_seconds: int = Field(default=120, gt=0, le=3600)
    minute_data_source: Literal['fugle', 'shioaji', 'twse_trade_file'] | None = None
    minute_permission_reference: str | None = None
    minute_retention_allowed: bool = False
    minute_member_sharing_allowed: bool = False
    minute_cost_confirmed: bool = False
    minute_fugle_api_key: SecretStr | None = None
    minute_timestamp_label: Literal['unknown', 'start', 'end'] = 'unknown'
    minute_price_adjustment: Literal['unknown', 'unadjusted', 'adjusted'] = 'unknown'
    minute_contract_reference: str | None = None
    scheduler_timezone: str = "Asia/Taipei"
    scheduler_enabled: bool = True
    listed_history_enabled: bool = True
    listed_history_batch_days: int = Field(default=40, ge=1, le=60)
    backtest_worker_enabled: bool = True
    session_max_age_seconds: int = Field(default=28_800, ge=60, le=86_400)
    session_cookie_secure: bool = True
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="MME_",
        extra="ignore",
    )

    @property
    def personal_access_enabled(self) -> bool:
        return self.local_personal_mode and not self.shared_deployment


@lru_cache
def get_settings() -> Settings:
    return Settings()
