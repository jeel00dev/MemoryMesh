"""Five verbs, one vocabulary: the REST API, the MCP server, the CLI and the UI all speak it.

    remember   add evidence: typed facts, or a message the local model reads in the background
    recall     what holds for a fact, true at one time, as known at another
    why        the evidence and the decisions behind that answer
    history    the whole record of a fact: every belief on both time axes, every piece of evidence
    which      the subjects holding a value ("which prod servers run an end-of-life Python?")

`catalog` lists what MemoryMesh holds and the vocabulary of its domain; `ledger` is the
stream of decisions; `ask` reads a question in plain words; `changes` and `timeline` look across time.

The rest is split by concern: the shared shapes in `interface`, settling in `curation`, memory files in `transfer`,
the graphs in `graphs`, and the background reader in `reader`.

Times are accepted as ISO 8601 or as phrases such as "yesterday 18:00" or "3 March", read
in UTC against the current time.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from .adjudicate import show_value
from .ask import Understood, Vocabulary, model_understand, understand
from .engine import Engine
from .inputs import ClaimIn, ObservationIn
from .llm import LocalLLM
from .model import Key, Modality, canonical_json, parse_scope_key
from .policy import DomainPack
from .query import Memory
from .store import Store
from .story import tell

Kind = Literal["observed", "reported", "planned", "hypothetical"]
EXPORT_FORMAT = "memorymesh.export"
CURATOR_SOURCE = "you"  # the person using the interface, as a source (kind `curator`)
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")

from .curation import Curation
from .graphs import Graphs
from .interface import (
    EvidenceIn,
    MeshError,
    answer_view,
    check_name,
    decision_view,
    describe,
    fact_view,
    freshness,
    inbox_view,
    ledger_view,
    short_day,
    when,
)
from .transfer import Transfer


class MeshService(Curation, Transfer, Graphs):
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
            return {"queued": True, **inbox_view(item),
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
        return inbox_view(row)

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
                view.update(freshness(spec, max(support, default=None), reference))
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
            decisions = [ledger_view(r) for k in keys for r in self.store.decisions_of_key(tenant, k, answer["known_at"])]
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
        decisions = [ledger_view(r) for k in (premises if spec.derived else [key])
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
        at = f" on {short_day(u.true_at)}" if u.true_at else ""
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
            free = lambda a: ", ".join(v for k, v in a["fact"]["context"].items() if k not in u.context) or name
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
            steps = [f"{b['shown']} (from {short_day(b['from'])})" for b in current]
            return f"{name} · {label}: " + (" → ".join(steps) if steps else "no settled value yet") + "."
        answers = [t["answer"] for t in result["trails"]] if u.verb == "why" else result["answers"]
        if not answers:
            return f"Nothing is known about {name} · {label}{at} yet."
        lead = f"On {short_day(u.true_at)}" + (" as known then" if u.known_at else "") + ": " if u.true_at else ""
        if pack.attribute(u.attribute).cardinality == "many" and not u.member and len(answers) > 1:
            held = [a["fact"]["member"] for a in answers if a["status"] == "accepted" and a["value"] is True]
            disputed = sum(a["status"] == "disputed" for a in answers)
            listed = f", among them {', '.join(held[:4])}{' …' if len(held) > 4 else ''}" if held else ""
            return f"{lead}{name} · {label}: {len(held)}{listed}" + (f"; {disputed} disputed." if disputed
                                                                     else "" if listed.endswith("…") else ".")
        said = [describe(name, label, a) for a in answers[:3]]
        if len(answers) > 1:
            return f"{lead}{len(answers)} answers, one per context. " + " ".join(said) + (" …" if len(answers) > 3 else "")
        text = lead + said[0]
        if u.verb == "why" and result["trails"] and result["trails"][0]["decisions"]:
            text += " " + result["trails"][0]["decisions"][-1]["reason"]
        return text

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
            fresh_now = freshness(spec, now.get(k), t1)
            was = old.get(k)
            fresh_then = freshness(spec, then.get(k), t0) if was and was["status"] == "accepted" else {}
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
        check_name(tenant)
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
                **(freshness(pack.attribute(attribute), confirmed.get(k), now) if b and b["status"] == "accepted" else {}),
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
        return {"decisions": [ledger_view(r) for r in rows], "counts": self.store.decision_counts(tenant, moment),
                "inbox": [inbox_view(r) for r in self.store.inbox_recent(tenant)]}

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
