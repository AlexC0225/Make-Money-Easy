from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CandidateBatchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    strategy_name: str = Field(min_length=1)
    analysis_context: Literal['after_close', 'intraday'] = 'after_close'
    codes: list[str] = Field(default_factory=list, min_length=1, max_length=200)
