"""The read path: what holds here, as of when, according to what evidence.

Every question has two times. `valid_at` is the moment in the world being asked
about; `known_by` is the moment whose knowledge is used. Asking about 5 March
with what was known on 7 March can legitimately differ from asking with what is
known today; both answers are reproducible.

Structured questions are answered with index lookups only; no language model is
involved on this path.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel

from psycopg.types.range import Range

from .adjudicate import fmt_time
from .derive import conclusion
from .model import Key, parse_scope_key, same_value, scope_key, utc
from .policy import DomainPack
from .store import Store


class Evidence(BaseModel):
    claim: str
    observation: str
    source: str
    source_name: str
    source_kind: str
    authority: int
    status: str
    recorded_at: datetime
    valid_from: datetime | None
    text: str | None = None


class AlternativeView(BaseModel):
    value: Any
    support: list[Evidence]


class Plan(BaseModel):
    value: Any
    effective: datetime | None
    observation: str
    source_name: str
    state: Literal["confirmed", "pending", "not confirmed"]


class Answer(BaseModel):
    entity: str
    attribute: str
    scope: dict[str, str]
    member: str | None = None
    valid_at: datetime
    known_by: datetime
    status: Literal["accepted", "disputed", "unknown"]
    value: Any = None
    alternatives: list[AlternativeView] = []
    start: datetime | None = None
    end: datetime | None = None
    start_exact: bool | None = None
    earliest_start: datetime | None = None
    support: list[Evidence] = []
    corroboration: list[Evidence] = []
    strength: str = "none"
    independent_sources: int = 0
    derived: bool = False
    justification: list[dict[str, Any]] = []
    plans: list[Plan] = []
    explanation: str = ""

    def support_observations(self) -> set[str]:
        observations = {e.observation for e in self.support}
        for alt in self.alternatives:
            observations |= {e.observation for e in alt.support}
        return observations


class IntervalView(BaseModel):
    start: datetime
    end: datetime | None
    status: str
    value: Any = None
    alternatives: list[dict[str, Any]] = []
    support: list[str] = []
    corroboration: list[str] = []
    start_exact: bool = True
    earliest_start: datetime | None = None
    derived: bool = False
    known_from: datetime | None = None
    known_to: datetime | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Memory:
    def __init__(self, store: Store, packs: dict[str, DomainPack]):
        self.store = store
        self.packs = packs

    def pack_for(self, tenant: str) -> DomainPack:
        return self._tenant(tenant)[0]

    def _tenant(self, tenant: str) -> tuple[DomainPack, datetime | None]:
        """The tenant's domain pack and its latest recorded time."""
        row = self.store.tenant(tenant)
        if row is None:
            raise KeyError(f"unknown tenant {tenant!r}")
        return self.packs[row["pack"]], row["last_recorded_at"]

    # ------------------------------------------------------------- questions
    def ask(self, tenant: str, entity: str, attribute: str, scope: dict[str, str] | None = None, *,
            valid_at: datetime | None = None, known_by: datetime | None = None,
            member: str | None = None) -> list[Answer]:
        """Answer for one context, or one answer per matching context when the question is underspecified."""
        pack, clock = self._tenant(tenant)
        spec = pack.attribute(attribute)
        entity = self.store.resolve_entity(tenant, entity)
        scope = dict(scope or {})
        valid_at = utc(valid_at) if valid_at else _now()
        known_by = utc(known_by) if known_by else _now()
        latest = clock is None or known_by >= clock  # nothing was recorded after known_by

        if spec.derived:
            keys = self._derived_keys(tenant, pack, entity, attribute, scope)
        else:
            keys = [k for k in self.store.known_keys(tenant, entity, attribute)
                    if all(k.scope.get(d) == v for d, v in scope.items())]

        if spec.cardinality == "many":
            keys = [k for k in keys if member is None or k.member == member]
            answers = [self._answer(tenant, pack, k, valid_at, known_by, latest) for k in keys]
            known = [a for a in answers if a.status != "unknown"]
            return known or [self._answer(tenant, pack, Key.make(entity, attribute, scope, member or ""),
                                          valid_at, known_by, latest)]

        exact = scope_key(scope)
        if not keys or exact in {k.scope_key for k in keys}:
            keys = [Key(entity, attribute, exact)]  # one context, possibly with no evidence yet
        # Otherwise the question left out context: answer once per matching context.
        return [self._answer(tenant, pack, k, valid_at, known_by, latest) for k in keys]

    def _derived_keys(self, tenant: str, pack: DomainPack, entity: str, attribute: str,
                      scope: dict[str, str]) -> list[Key]:
        keys: dict[str, Key] = {}
        for rule in pack.derivations_to(attribute):
            for k in self.store.known_keys(tenant, entity, rule.premise):
                if all(k.scope.get(d) == v for d, v in scope.items()):
                    keys[k.scope_key] = Key(entity, attribute, k.scope_key)
        return list(keys.values()) or [Key.make(entity, attribute, scope)]

    def _evidence(self, tenant: str, claim_ids: list[str]) -> list[Evidence]:
        rows = self.store.claim_rows(tenant, claim_ids)
        out = []
        for cid in claim_ids:
            r = rows.get(cid)
            if r is None:
                continue
            out.append(Evidence(
                claim=cid, observation=r["observation_id"], source=r["source_id"], source_name=r["source_name"],
                source_kind=r["source_kind"], authority=r["authority"], status=r["status"],
                recorded_at=r["recorded_at"], valid_from=r["valid_from"], text=r["evidence"] or r["observation_text"],
            ))
        return out

    def _answer(self, tenant: str, pack: DomainPack, key: Key, valid_at: datetime, known_by: datetime,
                latest: bool = False) -> Answer:
        spec = pack.attribute(key.attribute)
        row = self.store.belief_at(tenant, key, valid_at, known_by, current=latest)
        answer = Answer(entity=key.entity, attribute=key.attribute, scope=key.scope, member=key.member or None,
                        valid_at=valid_at, known_by=known_by, status="unknown", derived=spec.derived)
        answer.plans = self._plans(tenant, key, valid_at, known_by)
        if row is None:
            answer.explanation = self._explain_unknown(tenant, pack, key, valid_at, known_by, latest)
            return answer

        answer.status = row["status"]
        answer.start, answer.end = row["valid"].lower, row["valid"].upper
        answer.start_exact, answer.earliest_start = row["start_exact"], row["earliest_start"]
        answer.justification = row["justification"]
        support, corroboration = self._links(tenant, pack, key, row, known_by)
        answer.support = self._evidence(tenant, [cid for cid, _ in support])
        answer.corroboration = self._evidence(tenant, corroboration)
        if row["status"] == "accepted":
            answer.value = row["value"]
            answer.independent_sources = len({e.source for e in answer.support})
            top = max((e.authority for e in answer.support), default=0)
            if spec.derived:
                answer.strength = "derived"
            elif answer.independent_sources >= 2 and top >= spec.change_min:
                answer.strength = "corroborated"
            elif top >= spec.change_min:
                answer.strength = "authoritative"
            else:
                answer.strength = "provisional"
        else:
            answer.alternatives = [
                AlternativeView(value=v, support=self._evidence(tenant, [c for c, x in support if same_value(x, v)]))
                for v in row["alternatives"]
            ]
            answer.strength = "disputed"
        answer.explanation = self._explain(answer, spec.change_min)
        return answer

    def _links(self, tenant: str, pack: DomainPack, key: Key, row: dict[str, Any],
               known_by: datetime) -> tuple[list[tuple[str, Any]], list[str]]:
        """Evidence behind a belief as known at `known_by`: ([(claim, value it supports)], [corroborating claims]).

        A derived belief cites the evidence of the premise beliefs it was derived from.
        """
        if not row["derived"]:
            links = self.store.evidence_in(tenant, key, row["valid"], known_by)
            return ([(r["claim_id"], r["value"]) for r in links if r["role"] == "support"],
                    [r["claim_id"] for r in links if r["role"] == "corroboration"])
        rules = {rule.id: rule for rule in pack.derivations_to(key.attribute)}
        support: list[tuple[str, Any]] = []
        for basis in row["justification"]:
            p = basis["premise"]
            premise = Key.make(p["entity"], p["attribute"], p["scope"], p.get("member", ""))
            valid = Range(datetime.fromisoformat(basis["premise_start"]),
                          datetime.fromisoformat(basis["premise_end"]) if basis["premise_end"] else None, "[)")
            rule = rules.get(basis["rule"])
            for r in self.store.evidence_in(tenant, premise, valid, known_by):
                if r["role"] == "support" and r["claim_id"] not in {c for c, _ in support}:
                    support.append((r["claim_id"], conclusion(rule, r["value"]) if rule else None))
        return support, []

    def _plans(self, tenant: str, key: Key, valid_at: datetime, known_by: datetime) -> list[Plan]:
        """Plans known by `known_by`, and whether accepted evidence has since confirmed them."""
        plans = []
        rows = None
        for r in self.store.plans_for_key(tenant, key, known_by):
            effective = r["valid_from"]
            if rows is None:
                rows = self.store.timeline_rows(tenant, key, known_by)
            confirmed = any(
                b["status"] == "accepted" and b["value"] == r["value"]
                and (effective is None or b["valid"].upper is None or b["valid"].upper > effective)
                for b in rows
            )
            if confirmed:
                state = "confirmed"
            elif effective is None or effective > known_by:
                state = "pending"
            else:
                state = "not confirmed"
            plans.append(Plan(value=r["value"], effective=effective, observation=r["observation_id"],
                              source_name=r["source_name"], state=state))
        return plans

    @staticmethod
    def _cite(evidence: list[Evidence]) -> str:
        return ", ".join(f"{e.observation} ({e.source_kind}, authority {e.authority})" for e in evidence) or "no claims"

    def _explain(self, a: Answer, change_min: int) -> str:
        if a.status == "disputed":
            sides = "; ".join(f"{alt.value} per {self._cite(alt.support)}" for alt in a.alternatives)
            return (f"Disputed from {fmt_time(a.start)}: {sides}. Equal authority, so nothing was overwritten. "
                    f"A fresh observation with authority ≥ {change_min} would settle it.")
        if a.start_exact:
            since = f"since {fmt_time(a.start)}"
        elif a.earliest_start:
            since = f"observed from {fmt_time(a.start)} (the change happened after {fmt_time(a.earliest_start)})"
        else:
            since = f"observed from {fmt_time(a.start)} (earlier history unknown)"
        until = f", until {fmt_time(a.end)}" if a.end else ""
        if a.derived:
            rules = sorted({j["rule"] for j in a.justification})
            premises = sorted({str(j.get("premise_value", j.get("premise_alternatives"))) for j in a.justification})
            text = (f"{a.value} {since}{until}, derived by rule {', '.join(rules)} from "
                    f"{', '.join(premises)}; premise evidence: {self._cite(a.support)}.")
        else:
            text = f"{a.value} {since}{until}. Evidence: {self._cite(a.support)}; strength {a.strength}."
        copies = [e for e in a.corroboration]
        if copies:
            text += f" Also repeated by {', '.join(e.observation for e in copies)} without adding independent weight."
        return text

    def _explain_unknown(self, tenant: str, pack: DomainPack, key: Key, valid_at: datetime,
                         known_by: datetime, latest: bool = False) -> str:
        spec = pack.attribute(key.attribute)
        if spec.derived:
            reasons = []
            for rule in pack.derivations_to(key.attribute):
                premise = self._answer(tenant, pack, Key(key.entity, rule.premise, key.scope_key), valid_at, known_by,
                                       latest)
                if premise.status == "disputed":
                    reasons.append(f"premise {rule.premise} is disputed "
                                   f"({' vs '.join(str(x.value) for x in premise.alternatives)}), and rule {rule.id} "
                                   f"does not reach one conclusion under every alternative")
                elif premise.status == "accepted":
                    reasons.append(f"premise {rule.premise} is {premise.value}; rule {rule.id} draws no conclusion "
                                   f"for that value")
                else:
                    reasons.append(f"premise {rule.premise} is unknown at that time")
            return "No justified conclusion: " + "; ".join(reasons) + "."
        rows = self.store.timeline_rows(tenant, key, known_by)
        if rows and valid_at < rows[0]["valid"].lower:
            return (f"Unknown: the earliest evidence starts {fmt_time(rows[0]['valid'].lower)}; "
                    f"nothing establishes the value before that.")
        if not rows:
            return f"Unknown: no accepted evidence for this context known by {fmt_time(known_by)}."
        return "Unknown: no accepted value covers that time."

    # -------------------------------------------------------------- history
    def timeline(self, tenant: str, entity: str, attribute: str, scope: dict[str, str] | None = None,
                 known_by: datetime | None = None, member: str = "") -> list[IntervalView]:
        key = Key.make(self.store.resolve_entity(tenant, entity), attribute, scope or {}, member)
        known_by = utc(known_by) if known_by else _now()
        pack = self.pack_for(tenant)
        return [self._view(tenant, pack, key, r, known_by) for r in self.store.timeline_rows(tenant, key, known_by)]

    def evolution(self, tenant: str, entity: str, attribute: str, scope: dict[str, str] | None,
                  valid_at: datetime, member: str = "") -> list[IntervalView]:
        """How the belief about one instant changed as evidence arrived."""
        key = Key.make(self.store.resolve_entity(tenant, entity), attribute, scope or {}, member)
        pack = self.pack_for(tenant)
        return [self._view(tenant, pack, key, r, r["known"].lower)
                for r in self.store.evolution_rows(tenant, key, utc(valid_at))]

    def _view(self, tenant: str, pack: DomainPack, key: Key, r: dict[str, Any], known_at: datetime) -> IntervalView:
        """One stored belief with the evidence it had at `known_at`."""
        support, corroboration = self._links(tenant, pack, key, r, known_at)
        return IntervalView(
            start=r["valid"].lower, end=r["valid"].upper, status=r["status"], value=r["value"],
            alternatives=[{"value": v, "support": [c for c, x in support if same_value(x, v)]}
                          for v in r["alternatives"]],
            support=[c for c, _ in support], corroboration=corroboration,
            start_exact=r["start_exact"], earliest_start=r["earliest_start"], derived=r["derived"],
            known_from=r["known"].lower, known_to=r["known"].upper,
        )

    def decisions(self, tenant: str, observation: str | None = None) -> list[dict[str, Any]]:
        return self.store.decisions(tenant, observation)

    def find(self, tenant: str, attribute: str, value: Any, scope: dict[str, str] | None = None, *,
             valid_at: datetime | None = None, known_by: datetime | None = None) -> list[dict[str, Any]]:
        """Which entities hold `value` for `attribute` (fleet-wide question, one index scan)."""
        _, clock = self._tenant(tenant)
        known_by = utc(known_by) if known_by else _now()
        rows = self.store.find(tenant, attribute, value, scope_key(scope) if scope is not None else None,
                               utc(valid_at) if valid_at else _now(), known_by,
                               current=clock is None or known_by >= clock)
        return [{"entity": r["entity_id"], "scope": parse_scope_key(r["scope_key"]), "since": r["valid"].lower}
                for r in rows]
