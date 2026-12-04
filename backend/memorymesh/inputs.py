"""Input contract for evidence entering MemoryMesh (shared by scenarios, API and MCP)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .model import Modality, canonical_json, utc


class ClaimIn(BaseModel):
    """One typed assertion. Structured sources send these directly; free text is extracted into them."""

    model_config = ConfigDict(extra="forbid")

    entity: str
    attribute: str
    value: Any
    scope: dict[str, str] = {}
    modality: Modality = Modality.REPORTED
    valid_from: datetime | None = None  # effective time; defaults to when the source reported it
    valid_to: datetime | None = None
    start_exact: bool | None = None  # default: True only when valid_from is given explicitly
    present: bool = True  # multi-valued attributes: False records a removal
    evidence: str | None = None  # the exact supporting text, when known

    @field_validator("valid_from", "valid_to")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        return utc(v) if v else None


class ObservationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    source: str
    external_id: str | None = None  # producer's event id, for idempotent retries
    text: str | None = None
    recorded_at: datetime | None = None  # transaction time; defaults to now
    reported_at: datetime | None = None  # when the source produced it
    quotes: str | None = None  # this observation copies another one
    amends: str | None = None  # this observation replaces an earlier one from the same source
    retracts: str | None = None  # this observation withdraws an earlier one from the same source
    claims: list[ClaimIn] = Field(default_factory=list)
    extractor: str = "structured"  # how the claims were obtained

    @field_validator("recorded_at", "reported_at")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        return utc(v) if v else None

    def content_hash(self) -> str:
        body = self.model_dump(mode="json", exclude={"id", "recorded_at", "external_id"})
        return hashlib.sha256(canonical_json(body).encode()).hexdigest()
