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
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .adjudicate import show_value
from .engine import Engine
from .extract import Extractor
from .inputs import ClaimIn, ObservationIn
from .llm import LocalLLM
from .model import Decision, Key, Modality, parse_scope_key, utc
from .policy import DomainPack
from .query import Answer, Evidence, Memory
from .store import Store, connect
from .timeparse import resolve

Kind = Literal["observed", "reported", "planned", "hypothetical"]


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
        answers = self.memory.ask(tenant, key.entity, attribute, context or {}, member=member,
                                  valid_at=when(true_at, field="true_at"), known_by=when(known_at, field="known_at"))
        views = [answer_view(a) for a in answers]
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
        return {"fact": fact_view(key), "description": spec.description, "derived": spec.derived,
                "derived_from": [fact_view(k) for k in premises] if spec.derived else [],
                "clock": clock, "beliefs": beliefs, "evidence": evidence, "decisions": decisions}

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

    # ------------------------------------------------------------ memories
    def memories(self) -> list[dict[str, Any]]:
        return [{"tenant": t["id"], "domain": t["pack"], "clock": t["last_recorded_at"], **self.store.counts(t["id"])}
                for t in self.store.tenants()]

    def create(self, tenant: str, domain: str, sources: dict[str, dict[str, str]], replace: bool = False) -> dict:
        """A new memory for one domain pack, with its sources ({id: {kind, name}})."""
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

    # ------------------------------------------------------------- catalog
    def catalog(self, tenant: str) -> dict[str, Any]:
        pack = self._pack(tenant)
        row = self.store.tenant(tenant)
        now = datetime.now(UTC)
        entities = {r["id"]: r for r in self.store.entities(tenant)}
        stats = {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r for r in self.store.fact_stats(tenant)}
        current = {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r
                   for r in self.store.current_beliefs_at(tenant, now)}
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
            })
        questions = [{"claim": q["id"], "observation": q["observation_id"], "entity": q["entity_id"],
                      "attribute": q["attribute"], "value": q["value"], "source": q["source_name"],
                      "text": q["content"], "question": f"Which {q['status_reason'].removeprefix('missing ')} "
                      f"does this apply to?", "recorded_at": q["recorded_at"]}
                     for q in self.store.open_questions(tenant)]
        return {
            "tenant": tenant, "clock": row["last_recorded_at"], "counts": self.store.counts(tenant),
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
                                           "change": spec.change_min}}
                           for name, spec in pack.attributes.items()],
            "subjects": [{"entity": e, "name": (entities.get(e) or {}).get("name") or e,
                          "type": (entities.get(e) or {}).get("type"), "facts": facts}
                         for e, facts in sorted(subjects.items())],
            "questions": questions,
        }

    # -------------------------------------------------------------- ledger
    def ledger(self, tenant: str, after: int | None = None, limit: int = 50, *, before: int | None = None,
               actions: list[str] | None = None, entity: str | None = None, text: str | None = None) -> dict[str, Any]:
        """Decisions newest first (`before` pages back), filtered by action, subject or words; with the number of
        decisions per action over the whole memory, and recent messages for the local model."""
        self._pack(tenant)
        rows = self.store.ledger(tenant, after, limit, before=before, actions=actions or None, entity=entity, text=text)
        return {"decisions": [_ledger_view(r) for r in rows], "counts": self.store.decision_counts(tenant),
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
                "text": text if len(text) <= 240 else text[:239] + "…",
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
