"""You, as a source: settling a dispute, confirming a value, giving an open question its context.

What a person checks is evidence like any other, from the source "you" (kind `curator`, at full weight): nothing is
overwritten, the other side stays on record, and withdrawing it brings the conflict back as it was.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from .adjudicate import show_value
from .interface import CURATOR_SOURCE, EvidenceIn, Fact, MeshError, SettleIn, fact_view
from .policy import DomainPack

if TYPE_CHECKING:
    from .model import Key
    from .query import Memory
    from .store import Store


class Curation:
    """Mixed into MeshService, whose store, memory and verbs it uses."""

    store: Store
    memory: Memory

    if TYPE_CHECKING:
        def _pack(self, tenant: str) -> DomainPack: ...
        def _key(self, tenant: str, entity: str, attribute: str, context: dict[str, str], member: str | None) -> Key: ...
        def remember(self, tenant: str, evidence: EvidenceIn) -> dict[str, Any]: ...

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
