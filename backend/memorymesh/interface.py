"""What every surface shares: errors, the inputs callers send, times and contexts as they write them, and the
shape of what comes back. The REST API, the MCP server, the CLI and the service all use these."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .adjudicate import show_value
from .model import Decision, Key, utc
from .query import Answer, Evidence
from .timeparse import resolve

Kind = Literal["observed", "reported", "planned", "hypothetical"]
CURATOR_SOURCE = "you"  # the person using the interface, as a source (kind `curator`)
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")


class MeshError(ValueError):
    """A request MemoryMesh cannot carry out, with a code and a hint for the caller."""

    def __init__(self, code: str, message: str, hint: str | None = None, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.hint, self.status = code, message, hint, status

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **({"hint": self.hint} if self.hint else {})}


# ------------------------------------------------------------------- inputs
class Fact(BaseModel):
    """A typed statement about a subject, as a caller sends it."""

    model_config = ConfigDict(extra="forbid")

    entity: str = Field(description="The subject, by id or alias, e.g. 'pay-api-01'")
    attribute: str = Field(description="What is stated, from the catalog, e.g. 'runtime.default_python'")
    value: Any = Field(description="The value, e.g. '3.12'. Quote version numbers as strings")
    context: dict[str, str] = Field(default_factory=dict, description="Context such as {'env': 'prod'}")
    since: str | datetime | None = Field(None, description="When it became true; default: when it was reported")
    until: str | datetime | None = Field(None, description="When it stopped being true, if stated")
    exact: bool | None = Field(None, description="False when `since` is only when it was seen, not when it changed")
    kind: Kind = Field("reported", description="observed or reported state, or a planned or hypothetical change")
    present: bool = Field(True, description="For many-valued attributes: false records a removal")
    quote: str | None = Field(None, description="The exact words this fact rests on")


class SettleIn(BaseModel):
    """A person settles what the memory could not: picks a value for a fact, or gives a question its context."""

    model_config = ConfigDict(extra="forbid")

    entity: str | None = Field(None, description="The fact's subject (with attribute, context, member and value)")
    attribute: str | None = None
    context: dict[str, str] = Field(default_factory=dict, description="The fact's context; for a question, the "
                                    "context it was missing, e.g. {'backend': 'cuda'}")
    member: str | None = Field(None, description="For many-valued attributes: the member, with value true or false")
    value: Any = Field(None, description="The value you checked")
    claim: str | None = Field(None, description="An open question's claim id: give it `context` instead of a value")
    note: str | None = Field(None, description="How you know, in a few words")


class EvidenceIn(BaseModel):
    """Something a source said: typed facts, or a message for the local model to read."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(description="Source id from the catalog, e.g. 'deploy'")
    facts: list[Fact] = Field(default_factory=list)
    text: str | None = Field(None, description="The original message; read by the local model when no facts are given")
    id: str | None = Field(None, description="Your id for this evidence; repeats are ignored")
    external_id: str | None = Field(None, description="The producer's event id; repeats are ignored")
    reported_at: str | datetime | None = Field(None, description="When the source produced it")
    quotes: str | None = Field(None, description="Id of the evidence this copies")
    amends: str | None = Field(None, description="Id of earlier evidence from the same source that this corrects")
    retracts: str | None = Field(None, description="Id of earlier evidence from the same source that this withdraws")
    recorded_at: str | datetime | None = Field(None, description="Replays only: when MemoryMesh records it")


# -------------------------------------------------------------------- times
def when(value: str | datetime | None, *, field: str = "time") -> datetime | None:
    """ISO 8601, or a phrase such as 'yesterday 18:00', in UTC against now."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return utc(value)
    text = value.strip()
    try:
        return utc(datetime.fromisoformat(text))
    except ValueError:
        pass
    found = resolve(text, datetime.now(UTC))
    if found is None:
        raise MeshError("bad_time", f"{field}: cannot read {value!r} as a time",
                        "Use ISO 8601 (2026-12-02T12:00Z) or a phrase like 'yesterday 18:00' or '3 March'.", 422)
    return found


def context_of(value: str | dict[str, str] | None) -> dict[str, str]:
    """{'env': 'prod'} or 'env:prod,region:eu'."""
    if not value:
        return {}
    if isinstance(value, dict):
        return dict(value)
    pairs = [p.strip() for p in value.split(",") if p.strip()]
    if not all(":" in p or "=" in p for p in pairs):
        raise MeshError("bad_context", f"cannot read context {value!r}", "Write it as env:prod or env:prod,region:eu.", 422)
    return dict(p.replace("=", ":", 1).split(":", 1) for p in pairs)


# -------------------------------------------------------------------- views
def fact_view(key: Key) -> dict[str, Any]:
    return {"entity": key.entity, "attribute": key.attribute, "context": key.scope,
            **({"member": key.member} if key.member else {})}


def decision_view(d: Decision) -> dict[str, Any]:
    return {"action": d.action.value, "rule": d.rule, "reason": d.reason, "claim": d.claim_id,
            "observation": d.observation_id, "fact": fact_view(d.key) if d.key else None,
            "affected": [a.as_dict() for a in d.affected], "effects": d.effects}


def evidence_view(e: Evidence) -> dict[str, Any]:
    return {"claim": e.claim, "observation": e.observation, "source": e.source, "source_name": e.source_name,
            "source_kind": e.source_kind, "authority": e.authority, "status": e.status,
            "recorded_at": e.recorded_at, "true_from": e.valid_from, "text": e.text}


def answer_view(a: Answer) -> dict[str, Any]:
    return {
        "fact": {"entity": a.entity, "attribute": a.attribute, "context": a.scope,
                 **({"member": a.member} if a.member else {})},
        "true_at": a.valid_at, "known_at": a.known_by, "status": a.status, "value": a.value,
        "shown": show_value(a.value) if a.status == "accepted" else None,
        "alternatives": [{"value": alt.value, "evidence": [evidence_view(e) for e in alt.support]}
                         for alt in a.alternatives],
        "since": a.start, "until": a.end, "exact": a.start_exact, "changed_after": a.earliest_start,
        "evidence": [evidence_view(e) for e in a.support],
        "copies_and_weak": [evidence_view(e) for e in a.corroboration],
        "strength": a.strength, "independent_sources": a.independent_sources, "derived": a.derived,
        "justification": a.justification,
        "plans": [p.model_dump() for p in a.plans], "explanation": a.explanation,
    }


def ledger_view(row: dict[str, Any]) -> dict[str, Any]:
    scope = row["scope"]
    return {
        "seq": row["seq"], "at": row["decided_at"], "observation": row["observation_id"],
        "source": row.get("source_name"), "source_kind": row.get("source_kind"), "text": row["observation_text"],
        "action": row["action"], "rule": row["rule"], "reason": row["reason"], "claim": row["claim_id"],
        **({"value": row["claim_value"], "kind": row["claim_kind"]} if "claim_value" in row and row["claim_id"] else {}),
        "fact": ({"entity": row["entity_id"], "attribute": row["attribute"], "context": scope or {},
                  **({"member": row["member"]} if row["member"] else {})} if row["entity_id"] else None),
        "affected": row["affected"], "effects": row["effects"], "policy": row["policy_version"],
    }


def inbox_view(row: dict[str, Any]) -> dict[str, Any]:
    return {"inbox": row["id"], "source": row["source"], "text": row["text"], "status": row["status"],
            "received_at": row["received_at"], "updated_at": row["updated_at"], "note": row["note"],
            "observation": row["observation_id"], "facts": row["facts"], "dropped": row["dropped"]}


def check_name(tenant: str) -> None:
    if not _NAME.match(tenant):
        raise MeshError("bad_name", f"{tenant!r} cannot name a memory",
                        "Use lowercase letters, digits, dots, dashes or underscores (at most 63), e.g. 'fleet-2'.", 422)


def short_day(t: datetime | None) -> str:
    return f"{t.day} {t:%b %Y}" if t else ""


def freshness(spec: Any, confirmed: datetime | None, at: datetime) -> dict[str, Any]:
    """For an attribute that should be confirmed every so often: when the held value was last confirmed by
    independent support, and from when it counts as stale (null while fresh)."""
    window = spec.stale_window
    if window is None:
        return {}
    stale = confirmed + window if confirmed and at - confirmed > window else None
    return {"confirmed": confirmed, "confirm_every": spec.stale_after, "stale": stale}


def describe(name: str, label: str, answer: dict[str, Any]) -> str:
    """One answer in a sentence: the value and since when, the dispute, or why there is none."""
    context = answer["fact"]["context"]
    ctx = f" ({', '.join(context.values())})" if context else ""
    member = f" {answer['fact']['member']}" if answer["fact"].get("member") else ""
    head = f"{name} · {label}{member}{ctx}"
    if answer["status"] == "accepted":
        sources = list(dict.fromkeys(e["source_name"] for e in answer["evidence"]))
        since = f" since {short_day(answer['since'])}" if answer.get("since") else ""
        by = (f", per {sources[0]}" if len(sources) == 1 else f", per {sources[0]} and {sources[1]}" if len(sources) == 2
              else f", per {sources[0]}, {sources[1]} and others" if sources else "")
        stale = f" Not confirmed since {short_day(answer['confirmed'])}." if answer.get("stale") else ""
        return f"{head}: {answer['shown']}{since}{by}.{stale}"
    if answer["status"] == "disputed":
        sides = " vs ".join(show_value(a["value"]) for a in answer["alternatives"])
        return f"{head} is disputed: {sides}, at equal weight."
    return f"{head} has no settled answer yet."
