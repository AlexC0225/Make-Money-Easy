from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class IntradayBar(BaseModel):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: int | None


class IntradayRead(BaseModel):
    """All timestamps are Unix seconds. Session dates use the exchange time zone."""

    market: Literal['TW', 'US']
    symbol: str
    provider_symbol: str
    currency: Literal['TWD', 'USD']
    source: Literal['Yahoo Finance', 'Yahoo 股市'] = 'Yahoo Finance'
    timezone: Literal['Asia/Taipei', 'America/New_York']
    session_date: date
    session_start: int
    session_end: int
    as_of: int
    fetched_at: int
    previous_close: float | None
    bars: list[IntradayBar]
    warning: str | None = None


class MarketLeaderItem(BaseModel):
    code: str
    name: str
    close_price: float
    change_percent: float
    volume: int
    turnover: float | None = None


class MarketOverviewRead(BaseModel):
    as_of_date: date
    top_gainers: list[MarketLeaderItem]
    top_losers: list[MarketLeaderItem]
    top_volume: list[MarketLeaderItem]


class CoverageStock(BaseModel):
    code: str
    name: str
    market: str
    industry: str
    instrument_type: str
    is_active: bool
    listed: bool
    history_days: int
    first_date: date | None
    latest_date: date | None
    current: bool
    close: float | None
    change_pct: float | None
    turnover: float | None
    valid_days: int
    eligible: bool
    strategies: list[str]
    reason: str
    liquid_days: int
    selection_eligible: bool
    selection_strategies: list[str]
    selection_reason: str
    matched_strategies: list[str]
    ranks: dict[str, int]
    signals: dict[str, dict]


class CoverageSummary(BaseModel):
    total: int
    collected: int
    listed: int
    current: int
    eligible: int
    selection_eligible: int
    matched: int
    strategy_counts: dict[str, int]
    selection_counts: dict[str, int]
    matched_counts: dict[str, int]
    compared: int
    up: int
    flat: int
    down: int
    median_return: float | None
    turnover: float | None


class IndustryCoverage(CoverageSummary):
    industry: str


class MarketCoverageRead(CoverageSummary):
    expected: date | None
    as_of: date | None
    previous: date | None
    strategy_requirements: dict[str, int]
    industries: list[IndustryCoverage]
    stocks: list[CoverageStock]
    source: str
    notice: str
    warning: str | None


class MarketEvent(BaseModel):
    symbol: str
    name: str
    subject: str
    description: str
    announced_at: datetime
    published: date
    fetched_at: datetime
    source: str
    origin: Literal['live', 'archive']
    category: str


class MarketEventsRead(BaseModel):
    start_date: date
    end_date: date
    source: str
    published: date | None
    fetched_at: datetime | None
    live_available: bool
    archive_available: bool
    archive_days: list[date]
    warning: str | None
    notice: str
    rows: list[MarketEvent]
