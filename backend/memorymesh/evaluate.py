"""Measure free-text extraction against the hand-written scenarios.

For every event that has both text and hand-written (gold) claims, the model
extracts claims from the text alone. The claims are compared with the gold ones
field by field. The scenario is then replayed from the extracted claims and its
decisions and answers are compared with the structured replay. Links between
observations (quotes, amends, retracts) still come from the scenario in this
version; extracting them from text is future work.

Caveat for readers of the numbers: the scenario texts were written by the same
team that wrote the prompt, so this is a development set, not a held-out test.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .engine import Engine, EntityDef
from .extract import Dropped, Extractor
from .inputs import ClaimIn
from .model import Action
from .query import Memory
from .scenario import EventSpec, Scenario, check_answers, run


@dataclass
class ClaimCheck:
    event: str
    gold: dict[str, Any] | None
    got: dict[str, Any] | None
    problems: list[str]


@dataclass
class EvalReport:
    scenario: str
    gold_claims: int = 0
    predicted_claims: int = 0
    matched: int = 0  # same entity, attribute, context (and member)
    exact: int = 0  # matched with every compared field equal
    field_errors: Counter = field(default_factory=Counter)
    decision_events: int = 0
    decisions_same: int = 0
    queries: int = 0
    queries_passed: int = 0
    extractions: int = 0
    cached: int = 0
    latency_ms: list[float] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    checks: list[ClaimCheck] = field(default_factory=list)
    dropped: list[tuple[str, Dropped]] = field(default_factory=list)
    decision_diffs: list[str] = field(default_factory=list)
    query_problems: list[str] = field(default_factory=list)


def _shape(engine: Engine, tenant: str, claim: ClaimIn, event: EventSpec, many: bool) -> tuple[tuple, dict]:
    entity = engine.resolve_mention(tenant, claim.entity)
    member = str(claim.value) if many else ""
    key = (entity, claim.attribute, tuple(sorted(claim.scope.items())), member)
    default_time = event.reported_at or event.at
    state = claim.modality.value in ("observed", "reported")
    fields = {
        "value": claim.present if many else claim.value,
        "modality": claim.modality.value,
        "time": (claim.valid_from or default_time).isoformat(),
        # Whether a start is exact only matters for state; plans and hypotheticals never change state.
        "exact": (claim.start_exact if claim.start_exact is not None else claim.valid_from is not None) if state else None,
    }
    return key, fields


def evaluate(engine: Engine, memory: Memory, extractor: Extractor, scenario: Scenario, tenant: str) -> EvalReport:
    report = EvalReport(scenario.scenario)
    reference = run(engine, memory, scenario, tenant=f"{tenant}-ref")
    expected_actions = {o.event.id: [d.action for d in o.result.decisions] for o in reference.events}

    engine.create_tenant(
        tenant, scenario.pack, {sid: (s.kind, s.name) for sid, s in scenario.sources.items()},
        {eid: EntityDef(e.type, e.name, e.aliases) for eid, e in scenario.entities.items()}, replace=True,
    )
    pack = engine.pack_for(tenant)
    for event in scenario.events:
        # Every message is read by the model, including ones that state no fact, except pure
        # retractions, whose meaning is a link between observations (not yet extracted from text).
        if event.text and not (event.retracts and not event.claims):
            result, extraction = engine.ingest_text(
                tenant, extractor, source=event.source, text=event.text, recorded_at=event.at,
                reported_at=event.reported_at, id=event.id, external_id=event.external_id, quotes=event.quotes,
                amends=event.amends, retracts=event.retracts,
            )
            report.extractions += 1
            report.cached += extraction.cached
            if not extraction.cached:
                report.latency_ms.append(extraction.latency_ms)
                report.prompt_tokens += extraction.prompt_tokens
                report.completion_tokens += extraction.completion_tokens
            report.dropped += [(event.id, d) for d in extraction.dropped]
            gold = {}
            for claim in event.claims:
                many = pack.attribute(claim.attribute).cardinality == "many"
                key, fields = _shape(engine, tenant, claim, event, many)
                gold[key] = fields
            got = {}
            for claim in extraction.claims:
                many = pack.attribute(claim.attribute).cardinality == "many"
                key, fields = _shape(engine, tenant, claim, event, many)
                got[key] = fields
            report.gold_claims += len(gold)
            report.predicted_claims += len(got)
            for key in sorted(set(gold) | set(got), key=str):
                g, p = gold.get(key), got.get(key)
                if g is None or p is None:
                    report.checks.append(ClaimCheck(event.id, {"key": key, **(g or {})} if g else None,
                                                    {"key": key, **(p or {})} if p else None,
                                                    ["missed" if p is None else "extra"]))
                    continue
                report.matched += 1
                wrong = [name for name in g if g[name] != p[name]]
                report.field_errors.update(wrong)
                if wrong:
                    report.checks.append(ClaimCheck(event.id, {"key": key, **g}, {"key": key, **p}, wrong))
                else:
                    report.exact += 1
        else:
            result = engine.ingest(tenant, event.observation())
        actions: list[Action] = [d.action for d in result.decisions]
        report.decision_events += 1
        if actions == expected_actions.get(event.id):
            report.decisions_same += 1
        else:
            report.decision_diffs.append(
                f"{event.id}: structured {[a.value for a in expected_actions.get(event.id, [])]}, "
                f"from text {[a.value for a in actions]}"
            )

    for q in scenario.queries:
        answers = memory.ask(tenant, q.entity, q.attribute, q.scope, valid_at=q.valid_at, known_by=q.known_by,
                             member=q.member)
        problems = check_answers(q, answers)
        report.queries += 1
        report.queries_passed += not problems
        report.query_problems += problems
    return report


def summarise(reports: list[EvalReport]) -> dict[str, Any]:
    total = EvalReport("all")
    for r in reports:
        for name in ("gold_claims", "predicted_claims", "matched", "exact", "decision_events", "decisions_same",
                     "queries", "queries_passed", "extractions", "cached", "prompt_tokens", "completion_tokens"):
            setattr(total, name, getattr(total, name) + getattr(r, name))
        total.field_errors.update(r.field_errors)
        total.latency_ms += r.latency_ms
    lat = sorted(total.latency_ms)
    return {
        "scenarios": [r.scenario for r in reports],
        "claims_exact": f"{total.exact}/{total.gold_claims}",
        "claim_recall": f"{total.matched}/{total.gold_claims}",
        "claim_precision": f"{total.matched}/{total.predicted_claims}",
        "field_errors": dict(total.field_errors),
        "same_decisions": f"{total.decisions_same}/{total.decision_events}",
        "answers_correct": f"{total.queries_passed}/{total.queries}",
        "model_calls": len(lat),
        "latency_ms_p50": round(lat[len(lat) // 2]) if lat else None,
        "latency_ms_max": round(lat[-1]) if lat else None,
        "prompt_tokens": total.prompt_tokens,
        "completion_tokens": total.completion_tokens,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
