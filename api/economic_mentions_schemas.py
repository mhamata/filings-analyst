"""Economic topic matches are filing keyword mentions, not exposure assertions."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from api.runtime import Availability
from api.workspace_schemas import FilingSearchHit

EconomicTopic = Literal["rates", "inflation", "consumer", "employment", "manufacturing", "gdp"]


class EconomicMentionsOut(BaseModel):
    topic: EconomicTopic
    tickers: list[str]
    query: str
    mentions: list[FilingSearchHit] = Field(default_factory=list, max_length=40)
    source: str
    is_synthetic: bool
    availability: Availability
    checked_at: datetime
    message: str
    coverage_note: str
    missing_tickers: list[str] = Field(default_factory=list)
    more_available: bool = False
