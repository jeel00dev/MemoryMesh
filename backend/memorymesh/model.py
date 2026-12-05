"""Core data types shared by the engine, the store and the API.

Vocabulary (see docs/architecture.md):

* An **observation** is one piece of incoming evidence: a deploy receipt, a chat
  message, a wiki page, a probe reading. It is stored once and never changed.
* A **claim** is one typed assertion extracted from an observation: entity,
  attribute, context (scope), value, modality and effective time.
* A **key** identifies what a claim is about: (entity, attribute, scope[, member]).
  Claims only compete with claims under the same key.
* A **timeline** is the accepted history of one key, computed deterministically
  from its claims and the domain policy.
* A **decision** explains what one new claim did to the timeline.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


class Modality(StrEnum):
    OBSERVED = "observed"  # measured or issued by the system of record (scan, probe, receipt)
    REPORTED = "reported"  # someone states it as fact
    PLANNED = "planned"  # an intended change; never alters accepted state
    HYPOTHETICAL = "hypothetical"  # a conditional or speculative statement


STATE_MODALITIES = frozenset({Modality.OBSERVED, Modality.REPORTED})


class Action(StrEnum):
    RECORD = "record"
    CORROBORATE = "corroborate"
    REPLACE = "replace"
    MODIFY = "modify"
    COEXIST = "coexist"
    REJECT = "reject"
    DEFER = "defer"


class ClaimStatus(StrEnum):
    ACCEPTED = "accepted"  # supports the accepted value of an interval
    CORROBORATING = "corroborating"  # agrees but adds no independent weight (copy or low authority)
    DISPUTED = "disputed"  # one side of an unresolved, equally authoritative conflict
    OVERRULED = "overruled"  # lost to stronger evidence, or lacks the authority to change state
    REJECTED = "rejected"  # below the admission threshold and contradicts accepted state
    UNVERIFIED = "unverified"  # too little authority to establish a value on its own
    SUPERSEDED = "superseded"  # replaced by an amendment from the same source (or a copy of such)
    RETRACTED = "retracted"  # withdrawn by its source
    PLAN = "plan"  # a planned change
    HYPOTHETICAL = "hypothetical"
    NEEDS_SCOPE = "needs_scope"  # missing a required context qualifier


def utc(dt: datetime) -> datetime:
    """Return a timezone-aware UTC datetime; naive values are taken to be UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def scope_key(scope: dict[str, str]) -> str:
    """Canonical, unambiguous representation of a scope ('' when unscoped)."""
    return canonical_json(dict(sorted(scope.items()))) if scope else ""


def parse_scope_key(key: str) -> dict[str, str]:
    return json.loads(key) if key else {}


def same_value(a: Any, b: Any) -> bool:
    return canonical_json(a) == canonical_json(b)


@dataclass(frozen=True, order=True)
class Key:
    entity: str
    attribute: str
    scope_key: str = ""
    member: str = ""  # multi-valued attributes: the member this key tracks

    @staticmethod
    def make(entity: str, attribute: str, scope: dict[str, str] | None = None, member: str = "") -> Key:
        return Key(entity, attribute, scope_key(scope or {}), member)

    @property
    def scope(self) -> dict[str, str]:
        return parse_scope_key(self.scope_key)

    def label(self) -> str:
        scope = ", ".join(f"{k}={v}" for k, v in self.scope.items())
        text = f"{self.entity} · {self.attribute}"
        if scope:
            text += f" [{scope}]"
        if self.member:
            text += f" ∋ {self.member}"
        return text

    def as_dict(self) -> dict[str, Any]:
        return {"entity": self.entity, "attribute": self.attribute, "scope": self.scope, "member": self.member}


@dataclass
class Claim:
    id: str
    observation_id: str
    source_id: str
    source_kind: str
    key: Key
    value: Any  # JSON value; multi-valued attributes store presence (True/False)
    modality: Modality
    valid_from: datetime | None  # effective time; the anchor of a state claim
    valid_to: datetime | None
    start_exact: bool  # False when valid_from is only "observed by then"
    authority: int
    recorded_at: datetime
    quotes_observation: str | None = None
    amends_observation: str | None = None
    superseded_by: str | None = None
    retracted_by: str | None = None
    evidence: str | None = None
    status: ClaimStatus | None = None
    status_reason: str | None = None
    extractor: str = "structured"  # or "llm:<model>@<prompt version>"

    @property
    def anchor(self) -> datetime | None:
        return self.valid_from

    def ref(self) -> str:
        return self.observation_id


@dataclass
class Alternative:
    value: Any
    support: list[str] = field(default_factory=list)


@dataclass
class Interval:
    """A maximal span of valid time with one accepted value, or one dispute."""

    start: datetime
    end: datetime | None  # None: open-ended
    status: str  # "accepted" | "disputed"
    value: Any = None
    alternatives: list[Alternative] = field(default_factory=list)
    support: list[str] = field(default_factory=list)  # accepted original claims
    corroboration: list[str] = field(default_factory=list)  # copies and low-authority agreement
    start_exact: bool = True
    earliest_start: datetime | None = None  # when inexact: the change happened after this
    justification: list[dict[str, Any]] = field(default_factory=list)  # derived intervals only

    def covers(self, t: datetime) -> bool:
        return self.start <= t and (self.end is None or t < self.end)

    def values(self) -> list[Any]:
        if self.status == "accepted":
            return [self.value]
        return [a.value for a in self.alternatives]

    def signature(self) -> str:
        """Identity of what this belief asserts, used to diff timeline versions.

        Evidence lists are deliberately left out: another agreeing reading is recorded
        as an evidence link, not as a new version of the belief.
        """
        return canonical_json(
            {
                "start": self.start.isoformat(),
                "end": self.end.isoformat() if self.end else None,
                "status": self.status,
                "value": self.value,
                "alternatives": sorted(canonical_json(a.value) for a in self.alternatives),
                "start_exact": self.start_exact,
                "earliest_start": self.earliest_start.isoformat() if self.earliest_start else None,
                "justification": self.justification,
            }
        )


@dataclass
class Timeline:
    """The accepted history of one key, or the part of it from `since` on.

    A full computation has `since` None. An incremental one resumes from a stored
    checkpoint: `intervals` then cover valid time from `since` on, `statuses` cover
    the claims it reprocessed, and `history_before` says whether accepted history
    exists before `since`.
    """

    key: Key
    intervals: list[Interval] = field(default_factory=list)
    statuses: dict[str, tuple[ClaimStatus, str]] = field(default_factory=dict)
    since: datetime | None = None
    history_before: bool = False
    resumed_after: datetime | None = None  # group_at of the checkpoint the sweep resumed from
    checkpoints: list[tuple[datetime, dict[str, Any]]] = field(default_factory=list)
    positions: dict[str, datetime] = field(default_factory=dict)  # where a copy counts: its origin's anchor

    @property
    def empty(self) -> bool:
        """No accepted history at all for this key."""
        return not self.intervals and not self.history_before

    def at(self, t: datetime) -> Interval | None:
        for interval in self.intervals:
            if interval.covers(t):
                return interval
        return None

    def status_of(self, claim_id: str) -> ClaimStatus | None:
        entry = self.statuses.get(claim_id)
        return entry[0] if entry else None

    def reason_of(self, claim_id: str) -> str:
        entry = self.statuses.get(claim_id)
        return entry[1] if entry else ""


@dataclass
class StatusChange:
    claim_id: str
    observation_id: str
    before: str | None
    after: str
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "claim": self.claim_id,
            "observation": self.observation_id,
            "from": self.before,
            "to": self.after,
            "reason": self.reason,
        }


@dataclass
class Decision:
    action: Action
    rule: str  # stable identifier of the decision rule that fired
    reason: str
    claim_id: str | None
    observation_id: str
    key: Key | None
    affected: list[StatusChange] = field(default_factory=list)
    effects: list[str] = field(default_factory=list)  # derived conclusions that changed
