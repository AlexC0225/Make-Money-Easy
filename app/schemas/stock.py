from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DailyDataReadinessRead(BaseModel):
    status: Literal['ready', 'pending', 'stale', 'missing', 'incomplete', 'insufficient_history', 'calendar_unavailable', 'signal_stale', 'unknown', 'not_tradable']
    ready: bool = False
    latest_data_date: date | None = None
    expected_data_date: date | None = None
    checked_at: datetime
    source_fetched_at: datetime | None = None
    retryable: bool = True
    reason: str
    policy_version: str = 'daily_readiness_v1'
    missing_dates: list[date] = Field(default_factory=list)


class StockRead(BaseModel):
    id: int
    code: str
    name: str
    market: str
    industry: str | None = None
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class StockLookupRead(BaseModel):
    code: str
    name: str
    market: str
    industry: str | None = None
    latest_price: float | None = None


class HistoricalPriceRead(BaseModel):
    trade_date: date
    open_price: float | None = None
    high_price: float | None = None
    low_price: float | None = None
    close_price: float | None = None
    volume: int | None = None
    turnover: float | None = None
    transaction_count: int | None = None
    trading_status: Literal["tradable", "suspended", "not_tradable", "delisted"] | None = None


class HistoricalPricesResponse(BaseModel):
    code: str
    year: int
    month: int
    prices: list[HistoricalPriceRead]


class HistoricalRangeResponse(BaseModel):
    data_readiness: DailyDataReadinessRead | None = None
    code: str
    start_date: date
    end_date: date
    prices: list[HistoricalPriceRead]


class RealtimeQuoteRead(BaseModel):
    code: str
    name: str | None = None
    quote_time: datetime | None = None
    price_as_of: datetime | None = None
    observed_at: datetime | None = None
    snapshot_time: datetime | None = None
    price_time_basis: str | None = None
    freshness_checked_at: datetime | None = None
    price_age_seconds: float | None = None
    freshness_status: Literal['fresh', 'stale', 'unknown_time', 'future_time', 'unavailable'] = 'unknown_time'
    is_stale: bool = True
    executable: bool = False
    freshness_reason: str = '價格時間未知，無法用於成交。'
    freshness_policy: dict = Field(default_factory=dict)
    latest_trade_price: float | None = None
    latest_trade_price_available: bool = True
    latest_trade_price_source: str = "realtime"
    warning_message: str | None = None
    reference_price: float | None = None
    open_price: float | None = None
    high_price: float | None = None
    low_price: float | None = None
    accumulate_trade_volume: int | None = None
    best_bid_price: list[float] = Field(default_factory=list)
    best_ask_price: list[float] = Field(default_factory=list)
    best_bid_volume: list[int] = Field(default_factory=list)
    best_ask_volume: list[int] = Field(default_factory=list)


class StockSyncResponse(BaseModel):
    run_id: str
    data_readiness: DailyDataReadinessRead | None = None
    code: str
    name: str
    year: int
    month: int
    synced_count: int
