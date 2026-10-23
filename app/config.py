from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Make Money Easy"
    env: str = "development"
    debug: bool = True
    shared_deployment: bool = False
    api_v1_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./data/app.db"
    job_log_dir: str = "./data/logs"
    default_lot_size: int = 1000
    default_cash_allocation_pct: float = Field(default=10.0, gt=0, le=100)
    max_open_positions: int = Field(default=20, gt=0)
    default_fee_rate: float = Field(default=0.001425, ge=0)
    default_tax_rate: float = Field(default=0.003, ge=0)
    quote_max_age_seconds: int = Field(default=120, gt=0, le=3600)
    scheduler_timezone: str = "Asia/Taipei"
    scheduler_enabled: bool = True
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
