from datetime import datetime

from pydantic import BaseModel, Field
from backend.schemas.stock import DailyDataReadinessRead


class SyncTargetStockRead(BaseModel):
    code: str
    name: str
    industry: str | None = None


class StockUniverseSyncResponse(BaseModel):
    run_id: str
    synced_count: int


class ExecutionCounts(BaseModel):
    evaluated: int
    eligible: int
    applied: int
    skipped: int
    failed: int


class AutomationRunResponse(BaseModel):
    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    counts: ExecutionCounts
    skipped: bool
    reason: str | None = None
    processed_users: int
    applied_users: int
    failed_users: list[int] = Field(default_factory=list)
    execution_details: list[dict[str, object]] = Field(default_factory=list)


class HistorySyncRequest(BaseModel):
    codes: list[str] | None = None
    user_id: int | None = Field(default=None, ge=1)
    year: int = Field(ge=1990, le=2100)
    month: int = Field(ge=1, le=12)
    run_id: str | None = Field(default=None, min_length=1, max_length=128)


class HistoryRangeSyncRequest(BaseModel):
    codes: list[str] | None = None
    user_id: int | None = Field(default=None, ge=1)
    start_date: str
    end_date: str
    run_id: str | None = Field(default=None, min_length=1, max_length=128)


class SyncTargetPreviewResponse(BaseModel):
    holding_codes: list[str] = Field(default_factory=list)
    entry_candidate_codes: list[str] = Field(default_factory=list)
    selection_mode: str
    codes: list[str]
    watchlist_codes: list[str]
    default_pool_codes: list[str]
    default_pool_industries: list[str]
    default_pool_items: list[SyncTargetStockRead] = Field(default_factory=list)
    tradable_pool_codes: list[str] = Field(default_factory=list)
    tradable_pool_items: list[SyncTargetStockRead] = Field(default_factory=list)


class HistorySyncResponse(SyncTargetPreviewResponse):
    run_id: str
    readiness: dict[str, DailyDataReadinessRead] = Field(default_factory=dict)
    retry_codes: list[str] = Field(default_factory=list)
    year: int
    month: int
    synced_codes: int
    synced_rows: int
    skipped_codes: list[str] = Field(default_factory=list)
    failed_codes: list[str]


class HistoryRangeSyncResponse(SyncTargetPreviewResponse):
    run_id: str
    readiness: dict[str, DailyDataReadinessRead] = Field(default_factory=dict)
    retry_codes: list[str] = Field(default_factory=list)
    start_date: str
    end_date: str
    synced_codes: int
    synced_rows: int
    skipped_codes: list[str] = Field(default_factory=list)
    failed_codes: list[str]


class SyncProgressResponse(BaseModel):
    run_id: str
    job_name: str
    status: str
    total_codes: int
    completed_codes: int
    synced_codes: int
    synced_rows: int
    skipped_codes: list[str] = Field(default_factory=list)
    failed_codes: list[str] = Field(default_factory=list)
    pending_codes: list[str] = Field(default_factory=list)
    results: list[dict[str, object]] = Field(default_factory=list)
    current_code: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    error_message: str | None = None
