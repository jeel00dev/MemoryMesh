"""Five verbs, one vocabulary: the REST API, the MCP server, the CLI and the UI all speak it.

    remember   add evidence: typed facts, or a message the local model reads in the background
    recall     what holds for a fact, true at one time, as known at another
    why        the evidence and the decisions behind that answer
    history    the whole record of a fact: every belief on both time axes, every piece of evidence
    which      the subjects holding a value ("which prod servers run an end-of-life Python?")

`catalog` lists what MemoryMesh holds and the vocabulary of its domain; `ledger` is the
stream of decisions; `lineage` is the provenance graph of one subject.

Times are accepted as ISO 8601 or as phrases such as "yesterday 18:00" or "3 March", read
in UTC against the current time.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .adjudicate import show_value
from .ask import Understood, Vocabulary, model_understand, understand
from .engine import Engine, EntityDef
from .extract import Extractor
from .inputs import ClaimIn, ObservationIn
from .llm import LocalLLM
from .model import Decision, Key, Modality, canonical_json, parse_scope_key, utc
from .policy import DomainPack
from .query import Answer, Evidence, Memory
from .store import Store, connect
from .story import tell
from .timeparse import resolve

Kind = Literal["observed", "reported", "planned", "hypothetical"]
EXPORT_FORMAT = "memorymesh.export"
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


def _evidence_view(e: Evidence) -> dict[str, Any]:
    return {"claim": e.claim, "observation": e.observation, "source": e.source, "source_name": e.source_name,
            "source_kind": e.source_kind, "authority": e.authority, "status": e.status,
            "recorded_at": e.recorded_at, "true_from": e.valid_from, "text": e.text}


def answer_view(a: Answer) -> dict[str, Any]:
    return {
        "fact": {"entity": a.entity, "attribute": a.attribute, "context": a.scope,
                 **({"member": a.member} if a.member else {})},
        "true_at": a.valid_at, "known_at": a.known_by, "status": a.status, "value": a.value,
        "shown": show_value(a.value) if a.status == "accepted" else None,
        "alternatives": [{"value": alt.value, "evidence": [_evidence_view(e) for e in alt.support]}
                         for alt in a.alternatives],
        "since": a.start, "until": a.end, "exact": a.start_exact, "changed_after": a.earliest_start,
        "evidence": [_evidence_view(e) for e in a.support],
        "copies_and_weak": [_evidence_view(e) for e in a.corroboration],
        "strength": a.strength, "independent_sources": a.independent_sources, "derived": a.derived,
        "justification": a.justification,
        "plans": [p.model_dump() for p in a.plans], "explanation": a.explanation,
    }


def _ledger_view(row: dict[str, Any]) -> dict[str, Any]:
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


def _inbox_view(row: dict[str, Any]) -> dict[str, Any]:
    return {"inbox": row["id"], "source": row["source"], "text": row["text"], "status": row["status"],
            "received_at": row["received_at"], "updated_at": row["updated_at"], "note": row["note"],
            "observation": row["observation_id"], "facts": row["facts"], "dropped": row["dropped"]}


def _check_name(tenant: str) -> None:
    if not _NAME.match(tenant):
        raise MeshError("bad_name", f"{tenant!r} cannot name a memory",
                        "Use lowercase letters, digits, dots, dashes or underscores (at most 63), e.g. 'fleet-2'.", 422)


def _day(t: datetime | None) -> str:
    return f"{t.day} {t:%b %Y}" if t else ""


def _freshness(spec: Any, confirmed: datetime | None, at: datetime) -> dict[str, Any]:
    """For an attribute that should be confirmed every so often: when the held value was last confirmed by
    independent support, and from when it counts as stale (null while fresh)."""
    window = spec.stale_window
    if window is None:
        return {}
    stale = confirmed + window if confirmed and at - confirmed > window else None
    return {"confirmed": confirmed, "confirm_every": spec.stale_after, "stale": stale}


def _describe(name: str, label: str, answer: dict[str, Any]) -> str:
    """One answer in a sentence: the value and since when, the dispute, or why there is none."""
    context = answer["fact"]["context"]
    ctx = f" ({', '.join(context.values())})" if context else ""
    member = f" {answer['fact']['member']}" if answer["fact"].get("member") else ""
    head = f"{name} · {label}{member}{ctx}"
    if answer["status"] == "accepted":
        sources = list(dict.fromkeys(e["source_name"] for e in answer["evidence"]))
        since = f" since {_day(answer['since'])}" if answer.get("since") else ""
        by = (f", per {sources[0]}" if len(sources) == 1 else f", per {sources[0]} and {sources[1]}" if len(sources) == 2
              else f", per {sources[0]}, {sources[1]} and others" if sources else "")
        stale = f" Not confirmed since {_day(answer['confirmed'])}." if answer.get("stale") else ""
        return f"{head}: {answer['shown']}{since}{by}.{stale}"
    if answer["status"] == "disputed":
        sides = " vs ".join(show_value(a["value"]) for a in answer["alternatives"])
        return f"{head} is disputed: {sides}, at equal weight."
    return f"{head} has no settled answer yet."


# ------------------------------------------------------------------ service
# What a claim that is not part of a current fact is, in the memory map's words.
MAP_STATES = {"plan": "planned", "unverified": "pending", "rejected": "rejected", "overruled": "overruled",
              "superseded": "corrected", "retracted": "withdrawn", "needs_scope": "needs_context",
              "hypothetical": "hypothetical", "disputed": "disputed"}


class MeshService:
    """The verbs over one database connection."""

    def __init__(self, store: Store, packs: dict[str, DomainPack]):
        self.store = store
        self.packs = packs
        self.engine = Engine(store, packs)
        self.memory = Memory(store, packs)

    # ------------------------------------------------------------- helpers
    def _pack(self, tenant: str) -> DomainPack:
        row = self.store.tenant(tenant)
        if row is None:
            known = ", ".join(t["id"] for t in self.store.tenants()) or "none yet"
            raise MeshError("unknown_tenant", f"no memory named {tenant!r}", f"Known: {known}.", 404)
        return self.packs[row["pack"]]

    def _key(self, tenant: str, entity: str, attribute: str, context: dict[str, str], member: str | None) -> Key:
        pack = self._pack(tenant)
        if attribute not in pack.attributes:
            raise MeshError("unknown_attribute", f"{attribute!r} is not part of the {pack.pack} domain",
                            f"Attributes: {', '.join(sorted(pack.attributes))}.", 422)
        return Key.make(self.store.resolve_entity(tenant, entity), attribute, context, member or "")

    # ------------------------------------------------------------ remember
    def remember(self, tenant: str, evidence: EvidenceIn) -> dict[str, Any]:
        pack = self._pack(tenant)
        if self.store.source(tenant, evidence.source) is None:
            known = ", ".join(s["id"] for s in self.store.sources(tenant))
            raise MeshError("unknown_source", f"no source {evidence.source!r} in {tenant}", f"Sources: {known}.", 422)
        if not evidence.facts and evidence.text and not evidence.retracts:
            links = {k: v for k, v in (("quotes", evidence.quotes), ("amends", evidence.amends)) if v}
            item = self.store.inbox_add(tenant, evidence.id or f"msg-{uuid.uuid4().hex[:10]}", evidence.source,
                                        evidence.text, when(evidence.reported_at, field="reported_at"), links)
            return {"queued": True, **_inbox_view(item),
                    "next": "The local model reads it in the background; its decisions appear in the ledger."}
        if not evidence.facts and not evidence.retracts:
            raise MeshError("empty_evidence", "evidence needs facts, a text message, or a retraction",
                            "Send facts: [{entity, attribute, value, ...}] or text: '...'.", 422)
        for fact in evidence.facts:
            if fact.attribute not in pack.attributes:
                raise MeshError("unknown_attribute", f"{fact.attribute!r} is not part of the {pack.pack} domain",
                                f"Attributes: {', '.join(sorted(pack.attributes))}.", 422)
        observation = ObservationIn(
            id=evidence.id, source=evidence.source, external_id=evidence.external_id, text=evidence.text,
            recorded_at=when(evidence.recorded_at, field="recorded_at"),
            reported_at=when(evidence.reported_at, field="reported_at"),
            quotes=evidence.quotes, amends=evidence.amends, retracts=evidence.retracts,
            claims=[ClaimIn(entity=f.entity, attribute=f.attribute, value=f.value, scope=f.context,
                            modality=Modality(f.kind), valid_from=when(f.since, field="since"),
                            valid_to=when(f.until, field="until"), start_exact=f.exact, present=f.present,
                            evidence=f.quote) for f in evidence.facts],
        )
        result = self.engine.ingest(tenant, observation)
        return {"queued": False, "observation": result.observation_id, "recorded_at": result.recorded_at,
                "duplicate_of": result.duplicate_of, "decisions": [decision_view(d) for d in result.decisions]}

    def inbox(self, tenant: str, item_id: str) -> dict[str, Any]:
        self._pack(tenant)
        row = self.store.inbox_item(tenant, item_id)
        if row is None:
            raise MeshError("unknown_message", f"no message {item_id!r} in {tenant}", status=404)
        return _inbox_view(row)

    # -------------------------------------------------------------- recall
    def recall(self, tenant: str, entity: str, attribute: str, context: dict[str, str] | None = None,
               true_at: str | datetime | None = None, known_at: str | datetime | None = None,
               member: str | None = None) -> dict[str, Any]:
        key = self._key(tenant, entity, attribute, context or {}, member)
        valid_at = when(true_at, field="true_at")
        answers = self.memory.ask(tenant, key.entity, attribute, context or {}, member=member,
                                  valid_at=valid_at, known_by=when(known_at, field="known_at"))
        views = [answer_view(a) for a in answers]
        spec, reference = self._pack(tenant).attribute(attribute), valid_at or datetime.now(UTC)
        for view in views:
            if view["status"] == "accepted":
                support = [e["recorded_at"] for e in view["evidence"] if e["recorded_at"] <= reference]
                view.update(_freshness(spec, max(support, default=None), reference))
        note = None
        if len(views) > 1 and not any(a.member for a in answers):
            dims = sorted({d for a in answers for d in a.scope})
            note = f"The question left out {', '.join(dims)}: one answer per context."
        return {"answers": views, **({"note": note} if note else {})}

    # ----------------------------------------------------------------- why
    def why(self, tenant: str, entity: str, attribute: str, context: dict[str, str] | None = None,
            true_at: str | datetime | None = None, known_at: str | datetime | None = None,
            member: str | None = None) -> dict[str, Any]:
        recalled = self.recall(tenant, entity, attribute, context, true_at, known_at, member)
        pack = self._pack(tenant)
        trails = []
        for answer in recalled["answers"]:
            fact = answer["fact"]
            key = Key.make(fact["entity"], fact["attribute"], fact["context"], fact.get("member", ""))
            keys = [key]
            if pack.attribute(key.attribute).derived:
                keys = [Key(key.entity, rule.premise, key.scope_key) for rule in pack.derivations_to(key.attribute)]
            decisions = [_ledger_view(r) for k in keys for r in self.store.decisions_of_key(tenant, k, answer["known_at"])]
            trails.append({"answer": answer, "decisions": decisions,
                           "derived_from": [fact_view(k) for k in keys] if keys[0] != key else []})
        return {"trails": trails, **({"note": recalled["note"]} if "note" in recalled else {})}

    # ------------------------------------------------------------- history
    def history(self, tenant: str, entity: str, attribute: str, context: dict[str, str] | None = None,
                member: str | None = None) -> dict[str, Any]:
        key = self._key(tenant, entity, attribute, context or {}, member)
        pack = self._pack(tenant)
        spec = pack.attribute(attribute)
        beliefs = [{
            "status": b["status"], "value": b["value"], "shown": show_value(b["value"]) if b["status"] == "accepted" else None,
            "alternatives": b["alternatives"], "from": b["valid"].lower, "to": b["valid"].upper,
            "known_from": b["known"].lower, "known_to": b["known"].upper, "exact": b["start_exact"],
            "changed_after": b["earliest_start"], "derived": b["derived"],
        } for b in self.store.beliefs_of_key(tenant, key)]
        evidence = [{
            "claim": c["id"], "observation": c["observation_id"], "source": c["source_id"],
            "source_name": c["source_name"], "source_kind": c["source_kind"], "authority": c["authority"],
            "value": c["value"], "kind": c["modality"], "true_from": c["valid_from"], "true_to": c["valid_to"],
            "exact": c["start_exact"], "recorded_at": c["recorded_at"], "status": c["status"],
            "reason": c["status_reason"], "text": c["evidence"] or c["observation_text"],
            "quotes": c["quotes"], "amends": c["amends"], "superseded_by": c["superseded_by"],
            "retracted_by": c["retracted_by"],
        } for c in self.store.evidence_of_key(tenant, key)]
        premises = [Key(key.entity, rule.premise, key.scope_key) for rule in pack.derivations_to(attribute)]
        decisions = [_ledger_view(r) for k in (premises if spec.derived else [key])
                     for r in self.store.decisions_of_key(tenant, k)]
        clock = self.store.tenant(tenant)["last_recorded_at"]
        result = {"fact": fact_view(key), "description": spec.description, "derived": spec.derived,
                  "derived_from": [fact_view(k) for k in premises] if spec.derived else [],
                  "clock": clock, "beliefs": beliefs, "evidence": evidence, "decisions": decisions}
        now = datetime.now(UTC)
        answer = next((a for a in self.recall(tenant, key.entity, attribute, key.scope, None, None, key.member or None)["answers"]
                       if a["fact"]["context"] == key.scope), None)
        result["story"] = tell(result, spec, now, answer)
        return result

    # --------------------------------------------------------------- which
    def which(self, tenant: str, attribute: str, value: Any, context: dict[str, str] | None = None,
              true_at: str | datetime | None = None, known_at: str | datetime | None = None) -> dict[str, Any]:
        pack = self._pack(tenant)
        if attribute not in pack.attributes:
            raise MeshError("unknown_attribute", f"{attribute!r} is not part of the {pack.pack} domain",
                            f"Attributes: {', '.join(sorted(pack.attributes))}.", 422)
        valid_at, known_by = when(true_at, field="true_at"), when(known_at, field="known_at")
        rows = self.memory.find(tenant, attribute, value, context, valid_at=valid_at, known_by=known_by)
        if not rows and isinstance(value, str):  # 'true' or '3' typed in a URL may mean the JSON value
            try:
                parsed = json.loads(value)
            except ValueError:
                parsed = value
            if parsed != value and not isinstance(parsed, float):  # "3.12" stays a version string
                rows = self.memory.find(tenant, attribute, parsed, context, valid_at=valid_at, known_by=known_by)
                value = parsed
        return {"attribute": attribute, "value": value, "context": context or {},
                "true_at": valid_at or datetime.now(UTC), "known_at": known_by or datetime.now(UTC),
                "subjects": [{"entity": r["entity"], "context": r["scope"], "since": r["since"]} for r in rows]}

    # ----------------------------------------------------------------- ask
    def _vocabulary(self, tenant: str) -> Vocabulary:
        values: dict[str, set[str]] = {}
        current = self.store.current_beliefs_at(tenant, datetime.now(UTC))
        for b in current:
            if b["status"] == "accepted" and (not b["member"] or b["value"] is True):
                values.setdefault(b["attribute"], set()).add(b["member"] or show_value(b["value"]))
        # Every fact with evidence, and every conclusion held now (derived facts have no evidence of their own).
        keys = {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]) for r in self.store.fact_stats(tenant)}
        keys |= {(b["entity_id"], b["attribute"], b["scope_key"], b["member"]) for b in current}
        return Vocabulary(
            names=self.store.entity_names(tenant),
            subjects={e["id"]: (e["type"], e["name"] or e["id"]) for e in self.store.entities(tenant)},
            keys=[(e, a, parse_scope_key(scope), m) for e, a, scope, m in sorted(keys)],
            values=values,
        )

    def ask(self, tenant: str, question: str, *, model: bool = True) -> dict[str, Any]:
        """A question in plain words: read into one of the verbs (in code, or by the local model when the words are
        not enough), then answered by that verb. Without an answer, the facts that come closest."""
        pack = self._pack(tenant)
        question = (question or "").strip()
        if not question:
            raise MeshError("empty_question", "the question is empty",
                            "Ask something like 'What port does the server use?' or 'Why is batch-01 flagged?'", 422)
        now = datetime.now(UTC)
        vocab = self._vocabulary(tenant)
        reading = understand(question, pack, vocab, now)
        found = reading.understood
        if found is None and model:
            llm = LocalLLM(timeout=120)
            if llm.available():
                found = model_understand(llm, question, pack, vocab, now, reading.suggestions or vocab.keys)
        if found is None:
            suggestions = [self._key_view(pack, vocab, k) for k in reading.suggestions]
            lead = {"subject": "Which subject do you mean?", "attribute": "What do you want to know about it?"}
            text = lead.get(reading.missing or "", "I could not tell which fact you mean.")
            return {"question": question, "understood": None, "missing": reading.missing, "suggestions": suggestions,
                    "text": text + (" Closest: " + "; ".join(f"{v['name']} · {v['label']}" for v in suggestions[:3])
                                    if suggestions else "")}
        if found.verb == "history":  # history needs one fact: a question that leaves context open gets answers
            keys = [k for k in vocab.keys if k[0] == found.entity and k[1] == found.attribute
                    and found.context.items() <= k[2].items() and (found.member is None or k[3] == found.member)]
            if len(keys) == 1:
                found.context, found.member = keys[0][2], keys[0][3] or None
            else:
                found.verb = "recall"
        result = self._run(tenant, found)
        return {"question": question, "understood": self._understood_view(pack, vocab, found), "verb": found.verb,
                "result": result, "text": self._say(pack, vocab, found, result)}

    def _run(self, tenant: str, u: Understood) -> dict[str, Any]:
        if u.verb == "rank":  # every context the question left open, settled values first in order
            answers = self.recall(tenant, u.entity, u.attribute, u.context, u.true_at, u.known_at)["answers"]
            held = sorted((a for a in answers if a["status"] == "accepted" and isinstance(a["value"], (int, float))),
                          key=lambda a: a["value"], reverse=u.order == "desc")
            return {"answers": held + [a for a in answers if a not in held], "order": u.order, "word": u.word}
        if u.verb == "which":
            return self.which(tenant, u.attribute, u.value, u.context or None, u.true_at, u.known_at)
        if u.verb == "history":
            return self.history(tenant, u.entity, u.attribute, u.context, u.member)
        verb = self.why if u.verb == "why" else self.recall
        return verb(tenant, u.entity, u.attribute, u.context, u.true_at, u.known_at, u.member)

    @staticmethod
    def _key_view(pack: DomainPack, vocab: Vocabulary, key: tuple[str, str, dict[str, str], str]) -> dict[str, Any]:
        entity, attribute, context, member = key
        spec = pack.attributes.get(attribute)
        return {"entity": entity, "name": vocab.subjects.get(entity, (None, entity))[1], "attribute": attribute,
                "label": (spec.label if spec else "") or attribute, "context": context,
                **({"member": member} if member else {})}

    def _understood_view(self, pack: DomainPack, vocab: Vocabulary, u: Understood) -> dict[str, Any]:
        spec = pack.attribute(u.attribute)
        return {"verb": u.verb, "via": u.via, "entity": u.entity,
                "name": vocab.subjects.get(u.entity, (None, u.entity))[1] if u.entity else None,
                "attribute": u.attribute, "label": spec.label or u.attribute, "context": u.context,
                **({"member": u.member} if u.member else {}), **({"value": u.value} if u.verb == "which" else {}),
                **({"order": u.order, "word": u.word} if u.verb == "rank" else {}),
                "true_at": u.true_at, "known_at": u.known_at}

    def _say(self, pack: DomainPack, vocab: Vocabulary, u: Understood, result: dict[str, Any]) -> str:
        """The answer in one or two sentences, for agents and for the answer card's headline."""
        label = pack.attribute(u.attribute).label or u.attribute
        name = vocab.subjects.get(u.entity, (None, u.entity))[1] if u.entity else ""
        at = f" on {_day(u.true_at)}" if u.true_at else ""
        if u.verb == "which":
            subjects = result["subjects"]
            ctx = "".join(f" in {v}" for v in u.context.values())
            shown = "" if u.value is True else f" {show_value(u.value)}"
            names = ", ".join(vocab.subjects.get(s["entity"], (None, s["entity"]))[1] for s in subjects[:6])
            return (f"{len(subjects)} subject{'' if len(subjects) == 1 else 's'} with {label}{shown}{ctx}{at}"
                    + (f": {names}{' …' if len(subjects) > 6 else '.'}" if subjects else "."))
        if u.verb == "rank":
            answers = result["answers"]
            held = [a for a in answers if a["status"] == "accepted"]
            free = lambda a: ", ".join(v for k, v in a["fact"]["context"].items() if k not in u.context) or name  # noqa: E731
            if not held:
                return f"No settled {label.lower()} to compare{at}."
            fixed = f" ({', '.join(u.context.values())})" if u.context else ""
            text = f"{(u.word or 'top').capitalize()}{fixed}: {free(held[0])}, {held[0]['shown']}."
            if len(held) > 1:
                text += " Then " + ", ".join(f"{free(a)} {a['shown']}" for a in held[1:3]) + "."
            disputed = [a for a in answers if a["status"] == "disputed"]
            if disputed:
                text += f" {', '.join(free(a) for a in disputed[:2])} {'is' if len(disputed) == 1 else 'are'} disputed."
            return text
        if u.verb == "history":
            current = sorted((b for b in result["beliefs"] if b["known_to"] is None and b["status"] == "accepted"),
                             key=lambda b: b["from"])
            steps = [f"{b['shown']} (from {_day(b['from'])})" for b in current]
            return f"{name} · {label}: " + (" → ".join(steps) if steps else "no settled value yet") + "."
        answers = [t["answer"] for t in result["trails"]] if u.verb == "why" else result["answers"]
        if not answers:
            return f"Nothing is known about {name} · {label}{at} yet."
        lead = f"On {_day(u.true_at)}" + (" as known then" if u.known_at else "") + ": " if u.true_at else ""
        if pack.attribute(u.attribute).cardinality == "many" and not u.member and len(answers) > 1:
            held = [a["fact"]["member"] for a in answers if a["status"] == "accepted" and a["value"] is True]
            disputed = sum(a["status"] == "disputed" for a in answers)
            listed = f", among them {', '.join(held[:4])}{' …' if len(held) > 4 else ''}" if held else ""
            return f"{lead}{name} · {label}: {len(held)}{listed}" + (f"; {disputed} disputed." if disputed
                                                                     else "" if listed.endswith("…") else ".")
        said = [_describe(name, label, a) for a in answers[:3]]
        if len(answers) > 1:
            return f"{lead}{len(answers)} answers, one per context. " + " ".join(said) + (" …" if len(answers) > 3 else "")
        text = lead + said[0]
        if u.verb == "why" and result["trails"] and result["trails"][0]["decisions"]:
            text += " " + result["trails"][0]["decisions"][-1]["reason"]
        return text

    # -------------------------------------------------------------- settle
    def _curator(self, tenant: str) -> str:
        source = self.store.source(tenant, CURATOR_SOURCE)
        if source is None:
            self.store.upsert_source(tenant, CURATOR_SOURCE, "curator", "You")
        elif source["kind"] != "curator":
            raise MeshError("source_taken", f"source {CURATOR_SOURCE!r} in {tenant} is a {source['kind']}",
                            "Settle through another memory, or rename that source.", 409)
        return CURATOR_SOURCE

    def settle(self, tenant: str, request: SettleIn) -> dict[str, Any]:
        """Record what a person checked. A value for a fact is evidence from "you" (the curator, at full weight),
        dated from the start of the open conflict so that it settles it; the other side stays, overruled, with its
        reason. Context for an open question amends the original report, which keeps its source and its weight."""
        pack = self._pack(tenant)
        if request.claim:
            return self._answer_question(tenant, pack, request)
        if not request.entity or not request.attribute:
            raise MeshError("bad_settle", "settle needs entity, attribute and value, or a question's claim",
                            "Send {entity, attribute, context, value} or {claim, context}.", 422)
        if request.attribute not in pack.attributes:
            raise MeshError("unknown_attribute", f"{request.attribute!r} is not part of the {pack.pack} domain",
                            f"Attributes: {', '.join(sorted(pack.attributes))}.", 422)
        spec = pack.attribute(request.attribute)
        label = spec.label or request.attribute
        if spec.derived:
            raise MeshError("derived", f"{label} is concluded from other facts by rules",
                            "Settle the facts it follows from; it follows by itself.", 422)
        many = spec.cardinality == "many"
        if many and (request.member is None or not isinstance(request.value, bool)):
            raise MeshError("bad_settle", f"{label} holds several values: name the member and send value true or false",
                            status=422)
        key = self._key(tenant, request.entity, request.attribute, request.context, request.member)
        chosen = request.value
        # When the open conflict began: the current answer's start if it is disputed, else the earliest open report.
        since = None
        answers = self.memory.ask(tenant, key.entity, key.attribute, key.scope, member=key.member or None)
        current = next((a for a in answers if a.scope == key.scope and (a.member or "") == key.member), None)
        if current is not None and current.status == "disputed":
            since = current.start
        else:
            open_ = [r for r in self.store.evidence_of_key(tenant, key)
                     if r["status"] in ("unverified", "disputed") and not r["superseded_by"] and not r["retracted_by"]]
            agreeing = [r for r in open_ if r["value"] == chosen] or open_
            since = min((r["valid_from"] for r in agreeing if r["valid_from"]), default=None)
        source = self._curator(tenant)
        shown = ("present" if chosen else "absent") if many else show_value(chosen)
        fact = Fact(entity=key.entity, attribute=key.attribute, value=key.member if many else chosen,
                    context=key.scope, since=since, exact=False if since else None, kind="observed",
                    present=bool(chosen) if many else True, quote=request.note or None)
        what = f"{label}{' ' + key.member if many else ''}"
        text = f"Checked and settled in the interface: {what} is {shown}." + (f" {request.note}" if request.note else "")
        # Reported now, when you checked: the same check made again after an undo is new evidence, not a repeat.
        result = self.remember(tenant, EvidenceIn(source=source, facts=[fact], text=text, reported_at=datetime.now(UTC)))
        return {**result, "settled": {"fact": fact_view(key), "value": chosen, "since": since}}

    def _answer_question(self, tenant: str, pack: DomainPack, request: SettleIn) -> dict[str, Any]:
        row = self.store.claim_rows(tenant, [request.claim]).get(request.claim)
        if row is None:
            raise MeshError("unknown_claim", f"no claim {request.claim!r} in {tenant}", status=404)
        if row["status"] != "needs_scope" or row["superseded_by"] or row["retracted_by"]:
            raise MeshError("not_a_question", f"{request.claim} is not waiting for its context", status=409)
        spec = pack.attribute(row["attribute"])
        stray = sorted(set(request.context) - set(spec.scope_dims))
        missing = sorted(set(spec.required_scope) - set(row["scope"]) - set(request.context))
        if stray or missing or not request.context:
            raise MeshError("bad_context", f"{spec.label or row['attribute']} takes context {spec.scope_dims}",
                            f"Give {', '.join(missing) or 'the missing context'}, e.g. "
                            f"{{'{(missing or spec.scope_dims or ['env'])[0]}': '...'}}.", 422)
        obs = self.store.observation(tenant, row["observation_id"])
        index = int(request.claim.rsplit("#", 1)[1]) - 1
        facts = []
        for i, c in enumerate(obs["payload"].get("claims", [])):
            scope = {**(c.get("scope") or {}), **(request.context if i == index else {})}
            facts.append(Fact(entity=c["entity"], attribute=c["attribute"], value=c["value"], context=scope,
                              since=c.get("valid_from"), until=c.get("valid_to"), exact=c.get("start_exact"),
                              kind=c.get("modality", "reported"), present=c.get("present", True),
                              quote=c.get("evidence")))
        added = ", ".join(f"{k} {v}" for k, v in request.context.items())
        note = f" {request.note}" if request.note else ""
        text = f"{obs['content'] or ''}\n[Context added by you in the interface: {added}.{note}]".strip()
        result = self.remember(tenant, EvidenceIn(source=obs["source_id"], facts=facts, text=text, amends=obs["id"],
                                                   quotes=obs["quotes"], reported_at=obs["reported_at"]))
        return {**result, "answered": {"claim": request.claim, "context": request.context}}

    # ------------------------------------------------------------- changes
    def changes(self, tenant: str, since: str | datetime, until: str | datetime | None = None,
                limit: int = 200) -> dict[str, Any]:
        """What changed in what the memory holds between two moments, each as known then: new facts, changed values,
        disputes opened and settled, facts that ended, open questions asked and answered, and facts that went stale.
        Newest first. An agent starting a session asks for the changes since its last one."""
        pack = self._pack(tenant)
        t0 = when(since, field="since")
        if t0 is None:
            raise MeshError("bad_time", "since is required", "Give a time, e.g. since=2026-12-01 or since=yesterday.", 422)
        t1 = when(until, field="until") or datetime.now(UTC)
        names = {e["id"]: e["name"] or e["id"] for e in self.store.entities(tenant)}

        def snapshot(t: datetime) -> dict[tuple[str, str, str, str], dict[str, Any]]:
            return {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r
                    for r in self.store.beliefs_known_at(tenant, t)}

        def state(r: dict[str, Any] | None) -> dict[str, Any] | None:
            if r is None:
                return None
            return {"status": r["status"], "value": r["value"],
                    "shown": show_value(r["value"]) if r["status"] == "accepted" else None,
                    "alternatives": r["alternatives"], "since": r["since"]}

        def item(kind: str, k: tuple[str, str, str, str], at: datetime | None, before=None, after=None, **extra) -> dict:
            entity, attribute, scope, member = k
            spec = pack.attributes.get(attribute)
            return {"kind": kind, "at": at, "fact": {"entity": entity, "attribute": attribute,
                                                     "context": parse_scope_key(scope), **({"member": member} if member else {})},
                    "name": names.get(entity, entity), "label": (spec.label if spec else "") or attribute,
                    "before": state(before), "after": state(after), **extra}

        old, new = snapshot(t0), snapshot(t1)
        items: list[dict[str, Any]] = []
        for k in old.keys() | new.keys():
            b, a = old.get(k), new.get(k)
            if b and a and b["status"] == a["status"] and canonical_json(b["value"]) == canonical_json(a["value"]) \
                    and canonical_json(b["alternatives"]) == canonical_json(a["alternatives"]):
                continue
            if a is None:
                items.append(item("ended", k, b["forgotten"] or b["until"], before=b))
            elif b is None:
                items.append(item("new" if a["status"] == "accepted" else "disputed", k, a["learned"], after=a))
            elif a["status"] == "disputed":
                items.append(item("disputed", k, a["learned"], before=b, after=a))
            elif b["status"] == "disputed":
                items.append(item("settled", k, a["learned"], before=b, after=a))
            else:
                items.append(item("changed", k, a["learned"], before=b, after=a))

        # Questions asked and answered between the two moments.
        asked_then = {q["id"] for q in self.store.open_questions(tenant, t0)}
        open_now = self.store.open_questions(tenant, t1)
        for q in open_now:
            if q["id"] not in asked_then:
                items.append(item("question", (q["entity_id"], q["attribute"], "", ""), q["recorded_at"],
                                  question=f"Which {q['status_reason'].removeprefix('missing ')} does this apply to?"))
        answered = asked_then - {q["id"] for q in open_now}
        if answered:
            for c in self.store.claim_rows(tenant, sorted(answered)).values():
                items.append(item("answered", (c["entity_id"], c["attribute"], "", ""), None))

        # Facts that went stale between the two moments.
        then, now = self.store.confirmations(tenant, t0), self.store.confirmations(tenant, t1)
        for k, a in new.items():
            spec = pack.attributes.get(k[1])
            if a["status"] != "accepted" or spec is None or spec.stale_window is None:
                continue
            fresh_now = _freshness(spec, now.get(k), t1)
            was = old.get(k)
            fresh_then = _freshness(spec, then.get(k), t0) if was and was["status"] == "accepted" else {}
            if fresh_now.get("stale") and not fresh_then.get("stale") and fresh_now["stale"] > t0:
                items.append(item("stale", k, fresh_now["stale"], after=a, confirmed=fresh_now.get("confirmed")))

        items.sort(key=lambda i: i["at"] or t0, reverse=True)
        counts: dict[str, int] = {}
        for i in items:
            counts[i["kind"]] = counts.get(i["kind"], 0) + 1
        return {"since": t0, "until": t1, "counts": counts, "changes": items[:limit]}

    def timeline(self, tenant: str) -> dict[str, Any]:
        """The memory's life for a time scrubber: facts held and disputed at each step (as known then), evidence and
        changes per step, and the moments that changed something."""
        pack = self._pack(tenant)
        first = self.store.conn.execute("SELECT min(recorded_at) AS t FROM observation WHERE tenant = %s",
                                        (tenant,)).fetchone()["t"]
        end = datetime.now(UTC)
        if first is None:
            return {"start": None, "end": end, "step": None, "points": [], "moments": []}
        step = "1 day" if end - first <= timedelta(days=62) else "1 week"
        names = {e["id"]: e["name"] or e["id"] for e in self.store.entities(tenant)}
        moments = []
        for m in self.store.moments(tenant, limit=1000):
            spec = pack.attributes.get(m["attribute"])
            moments.append({"at": m["at"], "action": m["action"], "name": names.get(m["entity_id"], m["entity_id"]),
                            "label": (spec.label if spec else "") or m["attribute"],
                            "fact": {"entity": m["entity_id"], "attribute": m["attribute"], "context": m["scope"] or {},
                                     **({"member": m["member"]} if m["member"] else {})},
                            # a member of a many-valued fact is the news ("Flash attention"), not "true"
                            "value": m["member"] or m["claim_member"] or (show_value(m["value"]) if m["value"] is not None else None)})
        points = self.store.timeline(tenant, first, end, step)
        if points and points[-1]["at"] < end:  # end on now
            points += self.store.timeline(tenant, end, end, step)
        return {"start": first, "end": end, "step": step, "points": points, "moments": moments}

    # ------------------------------------------------------------ memories
    def memories(self) -> list[dict[str, Any]]:
        return [{"tenant": t["id"], "domain": t["pack"], "clock": t["last_recorded_at"], **self.store.counts(t["id"])}
                for t in self.store.tenants()]

    def create(self, tenant: str, domain: str, sources: dict[str, dict[str, str]], replace: bool = False) -> dict:
        """A new memory for one domain pack, with its sources ({id: {kind, name}})."""
        _check_name(tenant)
        if domain not in self.packs:
            raise MeshError("unknown_domain", f"no domain pack {domain!r}", f"Packs: {', '.join(sorted(self.packs))}.", 422)
        if self.store.tenant(tenant) is not None and not replace:
            raise MeshError("exists", f"a memory named {tenant!r} exists", "Pass replace=true to start it over.", 409)
        self.engine.create_tenant(tenant, domain, {sid: (s["kind"], s.get("name", sid)) for sid, s in sources.items()},
                                  replace=replace)
        return self.catalog(tenant)

    def load_scenario(self, tenant: str, path: str) -> dict[str, Any]:
        """Replay a scenario file into `tenant` (replacing it) and report its checks."""
        from .scenario import load_scenario, run

        report = run(self.engine, self.memory, load_scenario(path), tenant=tenant)
        return {"tenant": tenant, "observations": len(report.events), "checks_failed": report.problems()}

    def delete(self, tenant: str) -> dict[str, Any]:
        """Delete a memory and everything in it."""
        self._pack(tenant)
        counts = self.store.counts(tenant)
        self.store.drop_tenant(tenant)
        self.engine.forget(tenant)
        return {"deleted": tenant, **counts}

    def export(self, tenant: str) -> dict[str, Any]:
        """Everything needed to rebuild this memory: its sources, subjects and every piece of evidence in the order
        it was recorded, with the typed facts it carried (as read, for messages the local model read)."""
        pack = self._pack(tenant)
        extractors = self.store.observation_extractors(tenant)
        aliases: dict[str, list[str]] = {}
        for alias, entity in self.store.aliases(tenant):
            aliases.setdefault(entity, []).append(alias)
        return {
            "format": EXPORT_FORMAT, "version": 1, "exported_at": datetime.now(UTC), "memory": tenant,
            "domain": pack.pack, "policy": pack.policy_version, "counts": self.store.counts(tenant),
            "sources": [{"id": s["id"], "kind": s["kind"], "name": s["name"]} for s in self.store.sources(tenant)],
            "subjects": [{"id": e["id"], "type": e["type"], "name": e["name"], "aliases": aliases.get(e["id"], [])}
                         for e in self.store.entities(tenant)],
            "observations": [{
                "id": o["id"], "source": o["source_id"], "external_id": o["external_id"], "text": o["content"],
                "reported_at": o["reported_at"], "recorded_at": o["recorded_at"], "quotes": o["quotes"],
                "amends": o["amends"], "retracts": o["retracts"], "extractor": extractors.get(o["id"], "structured"),
                "claims": o["payload"].get("claims", []),
            } for o in self.store.observations(tenant)],
        }

    def import_memory(self, tenant: str, doc: dict[str, Any], replace: bool = False) -> dict[str, Any]:
        """Rebuild an exported memory under `tenant` by replaying its evidence in order. Decisions are a pure
        function of the evidence and the policy, so the result matches the original."""
        _check_name(tenant)
        if doc.get("format") != EXPORT_FORMAT or doc.get("version") != 1:
            raise MeshError("bad_export", "this is not a MemoryMesh export (version 1)",
                            "Export a memory with GET /v1/memories/{memory}/export.", 422)
        domain = doc.get("domain")
        if domain not in self.packs:
            raise MeshError("unknown_domain", f"no domain pack {domain!r}", f"Packs: {', '.join(sorted(self.packs))}.", 422)
        if self.store.tenant(tenant) is not None and not replace:
            raise MeshError("exists", f"a memory named {tenant!r} exists", "Choose another name, or pass replace=true.", 409)
        sources = {s["id"]: (s["kind"], s.get("name") or s["id"]) for s in doc.get("sources", [])}
        subjects = {e["id"]: EntityDef(type=e.get("type"), name=e.get("name"), aliases=list(e.get("aliases") or []))
                    for e in doc.get("subjects", [])}
        self.engine.create_tenant(tenant, domain, sources, subjects, replace=replace)
        try:
            for o in doc.get("observations", []):
                self.engine.ingest(tenant, ObservationIn(
                    id=o["id"], source=o["source"], external_id=o.get("external_id"), text=o.get("text"),
                    recorded_at=o["recorded_at"], reported_at=o.get("reported_at"), quotes=o.get("quotes"),
                    amends=o.get("amends"), retracts=o.get("retracts"), extractor=o.get("extractor") or "structured",
                    claims=[ClaimIn.model_validate(c) for c in o.get("claims", [])]))
        except Exception:
            self.store.drop_tenant(tenant)  # no half-built memory
            self.engine.forget(tenant)
            raise
        return {"memory": tenant, "domain": domain, **self.store.counts(tenant)}

    # ------------------------------------------------------------- catalog
    def catalog(self, tenant: str, at: str | datetime | None = None) -> dict[str, Any]:
        """What the memory holds now, or at the moment `at` as it was known then (time travel)."""
        pack = self._pack(tenant)
        row = self.store.tenant(tenant)
        moment = when(at, field="at")
        now = moment or datetime.now(UTC)
        entities = {r["id"]: r for r in self.store.entities(tenant)}
        stats = {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r
                 for r in self.store.fact_stats(tenant, moment)}
        current = {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r
                   for r in (self.store.beliefs_known_at(tenant, moment) if moment
                             else self.store.current_beliefs_at(tenant, now))}
        confirmed = self.store.confirmations(tenant, now)
        subjects: dict[str, list[dict[str, Any]]] = {}
        for k in sorted(set(stats) | set(current)):
            entity, attribute, scope, member = k
            b, s = current.get(k), stats.get(k)
            if b is None and (s is None or not s["live"]):
                continue  # only corrected or withdrawn evidence: history, not a fact
            pending = None
            if b is None:  # evidence, but no answer: say why
                kinds = set(s["statuses"])
                pending = next((p for p in ("unverified", "disputed", "plan", "hypothetical") if p in kinds), None)
            subjects.setdefault(entity, []).append({
                "attribute": attribute, "context": parse_scope_key(scope), **({"member": member} if member else {}),
                "derived": pack.attribute(attribute).derived, "status": b["status"] if b else "unknown",
                **({"pending": pending} if pending else {}),
                "value": b["value"] if b else None, "shown": show_value(b["value"]) if b and b["status"] == "accepted" else None,
                "alternatives": b["alternatives"] if b else [], "since": b["since"] if b else None,
                "evidence": s["evidence"] if s else 0, "last_recorded": s["last_recorded"] if s else None,
                **(_freshness(pack.attribute(attribute), confirmed.get(k), now) if b and b["status"] == "accepted" else {}),
            })
        questions = [{"claim": q["id"], "observation": q["observation_id"], "entity": q["entity_id"],
                      "attribute": q["attribute"], "value": q["value"], "source": q["source_name"],
                      "text": q["content"], "question": f"Which {q['status_reason'].removeprefix('missing ')} "
                      f"does this apply to?", "recorded_at": q["recorded_at"], "context": q["scope"] or {},
                      "missing": q["status_reason"].removeprefix("missing ").split(", ")}
                     for q in self.store.open_questions(tenant, moment)]
        clock = row["last_recorded_at"]
        return {
            "tenant": tenant, "at": moment, "clock": min(clock, moment) if moment and clock else clock,
            "counts": self.store.counts(tenant, moment),
            "domain": {"pack": pack.pack, "version": pack.version, "description": pack.description,
                       "map": pack.map.model_dump()},
            "sources": [{"id": s["id"], "name": s["name"], "kind": s["kind"],
                         "authority": pack.source_kinds[s["kind"]].authority} for s in self.store.sources(tenant)],
            "attributes": [{"name": name, "label": spec.label or name.rsplit(".", 1)[-1].replace("_", " ").capitalize(),
                            "entity_type": spec.entity_type, "description": spec.description, "cardinality": spec.cardinality,
                            "context": spec.scope_dims, "required_context": spec.required_scope,
                            "derived": spec.derived,
                            "derived_from": [d.premise for d in pack.derivations_to(name)],
                            "ref": spec.ref, "scope_refs": spec.scope_refs, "relation": spec.relation,
                            # the weight a source needs: to count as support, to set a first value, to change one
                            "thresholds": {"counts": spec.min_authority, "first_value": spec.establish_min,
                                           "change": spec.change_min},
                            **({"confirm_every": spec.stale_after} if spec.stale_after else {})}
                           for name, spec in pack.attributes.items()],
            "subjects": [{"entity": e, "name": (entities.get(e) or {}).get("name") or e,
                          "type": (entities.get(e) or {}).get("type"), "facts": facts}
                         for e, facts in sorted(subjects.items())],
            "questions": questions,
        }

    # -------------------------------------------------------------- ledger
    def ledger(self, tenant: str, after: int | None = None, limit: int = 50, *, before: int | None = None,
               actions: list[str] | None = None, entity: str | None = None, text: str | None = None,
               until: str | datetime | None = None) -> dict[str, Any]:
        """Decisions newest first (`before` pages back), filtered by action, subject or words; with the number of
        decisions per action over the whole memory, and recent messages for the local model."""
        self._pack(tenant)
        moment = when(until, field="until")
        rows = self.store.ledger(tenant, after, limit, before=before, actions=actions or None, entity=entity, text=text,
                                 until=moment)
        return {"decisions": [_ledger_view(r) for r in rows], "counts": self.store.decision_counts(tenant, moment),
                "inbox": [_inbox_view(r) for r in self.store.inbox_recent(tenant)]}

    # ------------------------------------------------------------- lineage
    def activity(self, tenant: str, days: int = 30) -> dict[str, Any]:
        """Per UTC day, for the latest `days` days with any: evidence received (in all and by source), decisions
        made (by action) and claims read (by the kind of subject they are about)."""
        self._pack(tenant)
        data = self.store.activity_by_day(tenant)
        by_day: dict[str, dict[str, Any]] = {}

        def day(d: Any) -> dict[str, Any]:
            return by_day.setdefault(d.isoformat(), {"day": d.isoformat(), "evidence": 0, "decisions": {}, "sources": {},
                                                     "kinds": {}})
        for r in data["decisions"]:
            day(r["day"])["decisions"][r["action"]] = r["n"]
        for r in data["evidence"]:
            d = day(r["day"])
            d["evidence"] += r["n"]
            d["sources"][r["source_id"]] = r["n"]
        for r in data["kinds"]:
            day(r["day"])["kinds"][r["type"] or "other"] = r["n"]
        return {"days": sorted(by_day.values(), key=lambda d: d["day"])[-days:]}

    # ------------------------------------------------------------- the memory map
    def memory_map(self, tenant: str) -> dict[str, Any]:
        """Every memory as a node: the facts held now (saved or disputed), each with the sources that support it, and
        every other claim with its state: planned, pending, needs context, hypothetical, rejected, overruled,
        corrected, withdrawn, a side of a dispute, or a past value that held before the current one. A claim points
        at the fact of its key when there is one; a corrected claim also at the fact its correction is about."""
        pack = self._pack(tenant)
        now = datetime.now(UTC)
        entities = {e["id"]: e for e in self.store.entities(tenant)}
        current = {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r
                   for r in self.store.current_beliefs_at(tenant, now) if not r["derived"]}
        claims = self.store.map_claims(tenant)

        def fid(k: tuple[str, str, str, str]) -> str:
            return "|".join(k)

        facts: dict[str, dict[str, Any]] = {}
        for k, b in current.items():
            facts[fid(k)] = {"id": fid(k), "entity": k[0], "attribute": k[1], "context": parse_scope_key(k[2]),
                             **({"member": k[3]} if k[3] else {}), "status": b["status"], "value": b["value"],
                             "alternatives": b["alternatives"], "since": b["since"], "sources": [], "support": 0,
                             "first_recorded": None, "last_recorded": None}
        keys_of_observation: dict[str, list[str]] = {}
        for c in claims:
            keys_of_observation.setdefault(c["observation_id"], []).append(
                fid((c["entity_id"], c["attribute"], c["scope_key"], c["member"])))
        items: list[dict[str, Any]] = []
        for c in claims:
            k = (c["entity_id"], c["attribute"], c["scope_key"], c["member"])
            f = facts.get(fid(k))
            status = c["status"]
            if f and status in ("accepted", "corroborating") and f["status"] == "accepted" and c["value"] == f["value"]:
                f["support"] += 1  # backs the fact as it stands: a source of it, not a node of its own
                if c["source_id"] not in f["sources"]:
                    f["sources"].append(c["source_id"])
                f["first_recorded"] = f["first_recorded"] or c["recorded_at"]
                f["last_recorded"] = c["recorded_at"]
                continue
            if status in ("accepted", "corroborating"):
                state = "disputed" if f and f["status"] == "disputed" else "past"
            else:
                state = MAP_STATES.get(status, status)
            if state == "disputed" and f and f["status"] == "disputed" and c["source_id"] not in f["sources"]:
                f["sources"].append(c["source_id"])  # a side of the dispute the fact is in now
            corrected_to = None
            if c["superseded_by"]:
                corrected_to = next((x for x in keys_of_observation.get(c["superseded_by"], []) if x in facts), None)
            text = c["evidence"] or c["content"] or ""
            items.append({
                "id": c["id"], "fact": fid(k) if f else None, "entity": c["entity_id"], "attribute": c["attribute"],
                "context": parse_scope_key(c["scope_key"]), **({"member": c["member"]} if c["member"] else {}),
                "state": state, "value": c["value"], "source": c["source_id"], "observation": c["observation_id"],
                "recorded_at": c["recorded_at"], "valid_from": c["valid_from"], "reason": c["status_reason"],
                "text": text,
                **({"corrected_to": corrected_to} if corrected_to and corrected_to != fid(k) else {}),
            })
        observed = self.store.observations_per_source(tenant)
        sources = [{"id": s["id"], "name": s["name"], "kind": s["kind"], "authority": pack.source_kinds[s["kind"]].authority,
                    "observations": observed.get(s["id"], 0)} for s in self.store.sources(tenant)]
        used = {f["entity"] for f in facts.values()} | {i["entity"] for i in items}
        subjects = [{"entity": e, "name": (entities.get(e) or {}).get("name") or e, "type": (entities.get(e) or {}).get("type")}
                    for e in sorted(used)]
        return {"sources": sources, "subjects": subjects, "facts": list(facts.values()), "items": items}

    def graph(self, tenant: str, links: bool = True, relations: bool = True) -> dict[str, Any]:
        """The whole memory as a graph. `links`: how many claims each source made about each subject, by status
        (provenance). `relations`: how subjects point to each other in what the memory holds now, from attributes
        whose values are subjects (an owner, an API called, a library in the build). `lineage` expands one subject
        into its evidence, facts and conclusions."""
        pack = self._pack(tenant)
        entities = {e["id"]: e for e in self.store.entities(tenant)}
        out_relations = self._relations(tenant, pack, entities) if relations else []
        if not links:
            sources = [{"id": s["id"], "name": s["name"], "kind": s["kind"],
                        "authority": pack.source_kinds[s["kind"]].authority} for s in self.store.sources(tenant)]
            subjects = [{"entity": e, "name": r["name"] or e, "type": r["type"]} for e, r in sorted(entities.items())]
            return {"sources": sources, "subjects": subjects, "links": [], "relations": out_relations}
        links: dict[tuple[str, str], dict[str, Any]] = {}
        for r in self.store.source_subject_links(tenant):
            link = links.setdefault((r["source_id"], r["entity_id"]), {
                "source": r["source_id"], "entity": r["entity_id"], "claims": 0, "statuses": {},
                "last_recorded": r["last_recorded"]})
            link["claims"] += r["claims"]
            link["statuses"][r["status"]] = r["claims"]
            link["last_recorded"] = max(link["last_recorded"], r["last_recorded"])
        sources = [{"id": s["id"], "name": s["name"], "kind": s["kind"],
                    "authority": pack.source_kinds[s["kind"]].authority} for s in self.store.sources(tenant)]
        subjects = [{"entity": e, "name": (entities.get(e) or {}).get("name") or e, "type": (entities.get(e) or {}).get("type")}
                    for e in sorted({e for _, e in links} | {x for r in out_relations for x in (r["from"], r["to"])})]
        return {"sources": sources, "subjects": subjects, "links": list(links.values()), "relations": out_relations}

    def _relations(self, tenant: str, pack: DomainPack, entities: dict[str, Any]) -> list[dict[str, Any]]:
        """Subject → subject links in the current beliefs: values and members of `ref` attributes, and scope values
        of `scope_refs` dimensions. One relation per (from, to, attribute), with the contexts it holds in."""
        specs = {name: spec for name, spec in pack.attributes.items() if spec.ref or spec.scope_refs}
        if not specs:
            return []
        found: dict[tuple[str, str, str], dict[str, Any]] = {}
        for b in self.store.current_beliefs_at(tenant, datetime.now(UTC)):
            spec = specs.get(b["attribute"])
            if spec is None or b["status"] != "accepted":
                continue
            scope = parse_scope_key(b["scope_key"])
            targets: list[tuple[str, Any]] = []
            if spec.ref:
                if spec.cardinality == "many":
                    if b["value"] is True and b["member"]:
                        targets.append((b["member"], None))
                elif isinstance(b["value"], str):
                    targets.append((b["value"], None))
            for dim in spec.scope_refs:
                if scope.get(dim):
                    targets.append((scope[dim], b["value"]))
            for target, shown in targets:
                if target not in entities or target == b["entity_id"]:
                    continue
                rel = found.setdefault((b["entity_id"], target, b["attribute"]), {
                    "from": b["entity_id"], "to": target, "attribute": b["attribute"], "relation": spec.relation or "link",
                    "contexts": []})
                context = {k: v for k, v in scope.items() if k not in spec.scope_refs}
                if context and context not in rel["contexts"]:
                    rel["contexts"].append(context)
                if shown is not None and not isinstance(shown, bool):
                    rel["value"] = shown
        return list(found.values())

    def lineage(self, tenant: str, entity: str) -> dict[str, Any]:
        pack = self._pack(tenant)
        entity = self.store.resolve_entity(tenant, entity)
        data = self.store.entity_lineage(tenant, entity)
        if not data["claims"]:
            raise MeshError("unknown_subject", f"nothing is known about {entity!r}", status=404)
        current = {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r
                   for r in self.store.current_beliefs_at(tenant, datetime.now(UTC)) if r["entity_id"] == entity}

        def fact_id(attribute: str, scope_key: str, member: str) -> str:
            return f"fact:{attribute}|{scope_key}|{member}"

        def fact_node(attribute: str, scope_key: str, member: str) -> dict[str, Any]:
            b = current.get((entity, attribute, scope_key, member))
            return {"id": fact_id(attribute, scope_key, member), "attribute": attribute,
                    "context": parse_scope_key(scope_key), **({"member": member} if member else {}),
                    "status": b["status"] if b else "unknown", "value": b["value"] if b else None,
                    "shown": show_value(b["value"]) if b and b["status"] == "accepted" else None,
                    "alternatives": b["alternatives"] if b else []}

        facts: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []
        for c in data["claims"]:
            if c["status"] == "needs_scope":
                continue
            fid = fact_id(c["attribute"], c["scope_key"], c["member"])
            facts.setdefault(fid, fact_node(c["attribute"], c["scope_key"], c["member"]))
            edges.append({"from": f"obs:{c['observation_id']}", "to": fid, "kind": "states", "status": c["status"],
                          "claim": c["id"], "value": c["value"]})
        conclusions = {}
        for d in data["derived"]:
            node = fact_node(d["attribute"], d["scope_key"], d["member"])
            conclusions[node["id"]] = node
            for rule in pack.derivations_to(d["attribute"]):
                edges.append({"from": fact_id(rule.premise, d["scope_key"], d["member"]), "to": node["id"],
                              "kind": "derives", "rule": rule.id})
        used_sources = set()
        observations = []
        for o in data["observations"]:
            used_sources.add(o["source_id"])
            observations.append({"id": f"obs:{o['id']}", "observation": o["id"], "source": o["source_id"],
                                 "text": o["content"], "recorded_at": o["recorded_at"]})
            edges.append({"from": f"src:{o['source_id']}", "to": f"obs:{o['id']}", "kind": "said"})
            for link in ("quotes", "amends", "retracts"):
                if o[link]:
                    edges.append({"from": f"obs:{o['id']}", "to": f"obs:{o[link]}", "kind": link})
        sources = [{"id": f"src:{s['id']}", "source": s["id"], "name": s["name"], "kind": s["kind"],
                    "authority": pack.source_kinds[s["kind"]].authority}
                   for s in data["sources"] if s["id"] in used_sources]
        return {"entity": entity, "sources": sources, "observations": observations,
                "facts": list(facts.values()), "conclusions": list(conclusions.values()), "edges": edges}


# -------------------------------------------------------------- inbox reader
class InboxReader:
    """Reads queued messages with the local model, one at a time, in a background thread."""

    OFFLINE = "Waiting for the local model. Start it with scripts/llm-server.sh; queued messages are read then."

    def __init__(self, dsn: str | None, packs: dict[str, DomainPack], llm: LocalLLM | None = None,
                 idle_seconds: float = 1.0, offline_seconds: float = 10.0):
        self.dsn, self.packs = dsn, packs
        self.llm = llm or LocalLLM()
        self.idle_seconds, self.offline_seconds = idle_seconds, offline_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="memorymesh-inbox", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                with connect(self.dsn) as conn:
                    while not self._stop.is_set():
                        pause = self.read_one(Store(conn))
                        if pause:
                            self._stop.wait(pause)
            except Exception:  # noqa: BLE001 - the reader outlives database restarts: reconnect after a pause
                self._stop.wait(self.offline_seconds)

    def read_one(self, store: Store) -> float:
        """Read the oldest waiting message. Returns how long to pause before the next look."""
        with store.transaction():
            item = store.inbox_claim_next()
            if item is None:
                return self.idle_seconds
            if not self.llm.available():
                store.inbox_waiting(self.OFFLINE)
                store.inbox_set(item["tenant"], item["id"], "waiting", self.OFFLINE)
                return self.offline_seconds
            store.inbox_set(item["tenant"], item["id"], "reading", "The local model is reading this message.")
        tenant = item["tenant"]
        try:
            service = MeshService(store, self.packs)
            pack = service._pack(tenant)
            extractor = Extractor(self.llm, pack, cache=store)
            result, extraction = service.engine.ingest_text(
                tenant, extractor, source=item["source"], text=item["text"], reported_at=item["reported_at"],
                id=item["id"], quotes=item["links"].get("quotes"), amends=item["links"].get("amends"),
            )
            facts = [c.model_dump(mode="json") for c in extraction.claims]
            dropped = [{"quote": d.fact.get("quote"), "reason": d.reason} for d in extraction.dropped]
            note = (f"{len(facts)} fact(s) read; {len(result.decisions)} decision(s)." if facts else
                    "No fact this domain records was found in the message.")
            store.inbox_set(tenant, item["id"], "done", note, observation_id=result.observation_id, facts=facts,
                            dropped=dropped)
        except Exception as exc:  # noqa: BLE001 - a bad message is recorded as failed, never stops the reader
            store.inbox_set(tenant, item["id"], "failed", f"{type(exc).__name__}: {exc}")
        return 0.0


def wait_for(store: Store, tenant: str, item_id: str, timeout: float = 120.0) -> dict[str, Any]:
    """Block until a queued message is read (CLI and tests)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = store.inbox_item(tenant, item_id)
        if row and row["status"] in ("done", "failed"):
            return _inbox_view(row)
        time.sleep(0.5)
    row = store.inbox_item(tenant, item_id)
    return _inbox_view(row) if row else {}
