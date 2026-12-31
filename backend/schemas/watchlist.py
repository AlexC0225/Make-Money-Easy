from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class WatchlistCreateRequest(BaseModel):
    market: Literal['TW', 'US'] = 'TW'
    user_id: int | None = None
    code: str = Field(min_length=1, max_length=16)
    note: str | None = Field(default=None, max_length=255)


class WatchlistItemRead(BaseModel):
    id: int
    user_id: int
    code: str
    name: str
    market: str
    industry: str | None = None
    note: str | None = None
    created_at: datetime


class WatchlistQuote(BaseModel):
    market: Literal['TW', 'US']
    code: str
    as_of: str | None
    close: float | None
    change_pct: float | None
    closes: list[float]
    source: str
    issue: str | None
