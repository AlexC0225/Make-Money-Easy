from datetime import date
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError


class MinutePreflightRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    codes: list[Annotated[str, Field(pattern=r'^[0-9A-Z]{2,10}$')]] = Field(min_length=1, max_length=2)
    dates: list[date] = Field(min_length=1, max_length=2)

    @field_validator('codes', 'dates')
    @classmethod
    def distinct_values(cls, values):
        if len(values) != len(set(values)):
            raise PydanticCustomError('duplicate_sample', '小範圍預檢不能包含重複股票或日期。')
        return values


class MinuteSyncRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    preflight_id: str = Field(min_length=36, max_length=36)
