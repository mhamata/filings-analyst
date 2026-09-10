"""Immutable identities for retained original inputs and their inert views.

The body digest describes captured HTTP bytes; the optional parser digest keeps
its existing meaning and may differ after text decoding. Neither authenticates
a publisher. Arrays are tuples in Python so a validated manifest cannot mutate.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EconomicSourceFamily = Literal[
    "gdp", "personal_income", "cpi", "ppi", "jobless_claims", "employment",
    "retail_sales", "fomc", "housing_starts", "durable_goods", "michigan_sentiment",
]
MAX_BODY_BYTES = 2_000_000
MAX_VIEW_BYTES = 4_000_000
MAX_MANIFEST_BYTES = 64_000
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}\Z")
_BINDING = re.compile(r"readings\.[a-z][a-z0-9_]{0,159}(?:\.(?:prior_period|prior_estimate|prior_period_unrevised|prior_year))?\Z")


def canonical_json_bytes(value: Any) -> bytes:
    """The one wire representation used for view and manifest identities."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


class EconomicSourceView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, revalidate_instances="always")
    kind: Literal["pdf_pages", "text"]
    pages: tuple[str, ...] = Field(min_length=1, max_length=45)

    @field_validator("pages", mode="before")
    @classmethod
    def immutable_pages(cls, value):
        return tuple(value) if isinstance(value, list) else value

    @model_validator(mode="after")
    def bound_extracted_view(self):
        limit = 400_000 if self.kind == "pdf_pages" else 2_000_000
        if (self.kind == "text" and len(self.pages) != 1) or sum(map(len, self.pages)) > limit:
            raise ValueError("The extracted view exceeds its page or character limit.")
        if len(canonical_json_bytes(self)) > MAX_VIEW_BYTES:
            raise ValueError("The serialized extracted view exceeds its byte limit.")
        return self


class EconomicSourceCapture(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, revalidate_instances="always")
    schema_version: Literal[1] = 1
    capture_id: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    family: EconomicSourceFamily
    release_id: str = Field(min_length=1, max_length=160)
    role: Literal["primary", "comparison"]
    bindings: tuple[str, ...] = Field(min_length=1, max_length=128)
    source_url: str = Field(min_length=1, max_length=2048)
    body_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    byte_length: int = Field(ge=1, le=MAX_BODY_BYTES)
    source_content_type: str | None = Field(default=None, max_length=200)
    media_type: Literal["pdf", "html", "feed"]
    retrieved_at: datetime
    source_updated_at: str | None = Field(default=None, max_length=200)
    parser_id: str = Field(min_length=1, max_length=160)
    parsed_source_sha256: str | None = Field(default=None, min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    view_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")

    @field_validator("schema_version", mode="before")
    @classmethod
    def exact_version(cls, value):
        if type(value) is not int:
            raise ValueError("The capture schema version must be an integer.")
        return value

    @field_validator("bindings", mode="before")
    @classmethod
    def immutable_bindings(cls, value):
        return tuple(value) if isinstance(value, list) else value

    @field_validator("bindings")
    @classmethod
    def explicit_dependencies(cls, value):
        if value != tuple(sorted(set(value))) or any(not _BINDING.fullmatch(path) for path in value):
            raise ValueError("Dependencies must be distinct, sorted reading paths.")
        return value

    @field_validator("release_id", "parser_id")
    @classmethod
    def stable_identifier(cls, value):
        if not _IDENTIFIER.fullmatch(value):
            raise ValueError("A source identifier must have a bounded stable spelling.")
        return value

    @field_validator("source_url")
    @classmethod
    def exact_https_url(cls, value):
        try:
            parsed = urlsplit(value)
            port = parsed.port
            valid = (value.startswith("https://") and parsed.scheme == "https" and parsed.hostname
                     and parsed.username is None and parsed.password is None and not parsed.fragment
                     and "#" not in value and "\\" not in value and (port is None or port > 0))
        except ValueError:
            valid = False
        if not valid or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("A source must keep its exact public HTTPS URL without credentials or fragments.")
        return value

    @field_validator("source_content_type", "source_updated_at")
    @classmethod
    def literal_header(cls, value):
        if value is not None and any(ord(char) < 32 or 127 <= ord(char) < 160 for char in value):
            raise ValueError("Source metadata cannot contain control characters.")
        return value

    @field_validator("retrieved_at")
    @classmethod
    def utc_retrieval_clock(cls, value):
        if value.utcoffset() is None:
            raise ValueError("A source retrieval clock must include its timezone.")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def complete_manifest_identity(self):
        if (self.media_type == "pdf" and self.source_content_type is not None
                and self.source_content_type.partition(";")[0].strip().lower() != "application/pdf"):
            raise ValueError("A captured PDF response must retain its PDF content type.")
        unsigned = self.model_dump(mode="json", exclude={"capture_id"})
        if sha256(canonical_json_bytes(unsigned)).hexdigest() != self.capture_id:
            raise ValueError("The capture identity does not match its complete manifest.")
        if len(canonical_json_bytes(self)) > MAX_MANIFEST_BYTES:
            raise ValueError("The capture manifest exceeds its byte limit.")
        return self
