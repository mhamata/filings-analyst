"""Alert inbox, rule and watchlist contracts (PHASE-8-SPEC D8.4)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

RuleKind = Literal["filing", "8k_items", "guidance_disclosure", "figure_revised", "thesis_check_changed"]
RuleStatus = Literal["active", "paused", "withdrawn"]


class AlertEventOut(BaseModel):
    event_id: str
    rule_id: str
    kind: RuleKind
    ticker: str
    title: str = Field(description="Plain text; the desktop notifier shows it as-is")
    body: str = Field(description="Plain text; the desktop notifier shows it as-is")
    accession: str | None = None
    form: str | None = None
    items: list[str] = Field(default_factory=list)
    accepted_at: str | None = Field(default=None, description="SEC acceptance time, ISO 8601 UTC")
    discovered_at: str | None = None
    created_at: str
    shown_at: str | None = None
    shown_channel: Literal["web", "os"] | None = None
    read_at: str | None = None
    source_url: str | None = None
    explanation: dict[str, Any] = Field(
        description="rule, filing (accession, form, items, accepted_at, url), matched, checked, checked_at")
    space_id: str | None = Field(default=None, description="Set when the event comes from a team space's rule")
    space_name: str | None = Field(default=None, description="The team space's name, for labelling the alert")


class InboxOut(BaseModel):
    events: list[AlertEventOut]
    next_cursor: str | None = None
    durable: bool = Field(description="False in demo mode: the inbox lives in process memory")


class ShownIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Literal["web", "os"]


class RuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(min_length=1, max_length=10)
    kind: RuleKind
    params: dict[str, Any] = Field(default_factory=dict)


class RuleEditIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    params: dict[str, Any] = Field(default_factory=dict)


class RuleActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int | None = Field(default=None, ge=1)


class RuleOut(BaseModel):
    rule_id: str
    ticker: str
    cik: int
    kind: RuleKind
    params: dict[str, Any]
    status: RuleStatus
    effective_from: str
    created_at: str
    updated_at: str
    version: int
    space_id: str | None = Field(default=None, description="Set for a team space's rule; null for a personal rule")


class SpaceRuleIn(BaseModel):
    """A team space's rule: any kind except thesis_check_changed, which stays personal."""
    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(min_length=1, max_length=10)
    kind: Literal["filing", "8k_items", "guidance_disclosure", "figure_revised"]
    params: dict[str, Any] = Field(default_factory=dict)


class RuleListOut(BaseModel):
    rules: list[RuleOut]
    durable: bool


class RuleChangeOut(BaseModel):
    change_id: int
    rule_id: str
    action: Literal["create", "edit", "pause", "resume", "withdraw"]
    changed_at: str
    before: dict[str, Any] | None = None
    after: dict[str, Any]


class RuleChangesOut(BaseModel):
    changes: list[RuleChangeOut]


class WatchlistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    tickers: list[str] = Field(default_factory=list, max_length=200)
    version: int | None = Field(default=None, ge=0, description="The version last read; null or 0 to create")


class WatchlistOut(BaseModel):
    watchlist_id: str
    name: str
    tickers: list[str]
    version: int
    created_at: str
    updated_at: str


class WatchlistListOut(BaseModel):
    watchlists: list[WatchlistOut]
    durable: bool
