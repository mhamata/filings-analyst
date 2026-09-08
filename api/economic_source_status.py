"""Original-file availability is separate from verified economic readings."""
from __future__ import annotations

from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from api.economic_source_schemas import EconomicSourceCapture

if TYPE_CHECKING:
    from api.economic_release_schemas import EconomicRelease

COMPARISON_FIELDS = ("prior_period", "prior_estimate", "prior_period_unrevised", "prior_year")


class EconomicSourceRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_url: str = Field(min_length=1, max_length=2048)
    role: Literal["primary", "comparison"]
    bindings: tuple[str, ...] = Field(min_length=1, max_length=128)

    @field_validator("source_url")
    @classmethod
    def preserve_exact_public_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.fragment or any(char.isspace() or ord(char) < 32 for char in value)):
            raise ValueError("An original source requires an exact public HTTPS URL.")
        return value

    @field_validator("bindings")
    @classmethod
    def preserve_distinct_bindings(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if (value != tuple(sorted(set(value))) or any(not path.startswith("readings.") or len(path) > 240 for path in value)):
            raise ValueError("Original-source dependencies must be distinct, sorted reading paths.")
        return value


def required_original_sources(release: EconomicRelease) -> tuple[EconomicSourceRequirement, ...]:
    """A separately sourced comparison cannot borrow the current document's file."""
    groups: dict[tuple[str, str], list[str]] = {(release.source_url, "primary"): []}
    for reading in release.readings:
        path = f"readings.{reading.id}"
        groups[(release.source_url, "primary")].append(path)
        for field in COMPARISON_FIELDS:
            comparison = getattr(reading, field)
            if comparison is None:
                continue
            url = comparison.source_url or release.source_url
            role = "primary" if url == release.source_url else "comparison"
            groups.setdefault((url, role), []).append(f"{path}.{field}")
    return tuple(EconomicSourceRequirement(source_url=url, role=role, bindings=tuple(sorted(bindings)))
                 for (url, role), bindings in groups.items())


def _requirement_key(value) -> tuple[str, str, tuple[str, ...]]:
    return value.source_url, value.role, tuple(value.bindings)


class EconomicSourcePreservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["retained", "partial", "unavailable"]
    required: tuple[EconomicSourceRequirement, ...] = Field(min_length=1, max_length=16)
    captures: tuple[EconomicSourceCapture, ...] = Field(default=(), max_length=16)
    reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def preserve_complete_dependency_status(self):
        required = {_requirement_key(value) for value in self.required}
        captured = {_requirement_key(value) for value in self.captures}
        if (len(required) != len(self.required) or len(captured) != len(self.captures)
                or not captured <= required or len({value.capture_id for value in self.captures}) != len(self.captures)):
            raise ValueError("Retained originals must match distinct required source dependencies.")
        expected = "retained" if captured == required else "partial" if captured else "unavailable"
        if self.status != expected or (self.status != "retained" and not self.reason):
            raise ValueError("Original-source availability must describe the complete required set.")
        return self

    def validate_release(self, release: EconomicRelease) -> None:
        if ({_requirement_key(value) for value in self.required}
                != {_requirement_key(value) for value in required_original_sources(release)}
                or any(value.release_id != release.id or value.family != release.family for value in self.captures)):
            raise ValueError("Original-source references cannot change release ownership or omit comparisons.")
        for capture in self.captures:
            if capture.role == "primary" and (capture.retrieved_at != release.retrieved_at
                    or capture.parsed_source_sha256 != release.source_sha256
                    or capture.source_updated_at != release.source_updated_at):
                raise ValueError("The retained primary input must preserve the parsed release's provenance.")
