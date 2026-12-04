"""Replayable scenarios: evidence in arrival order, plus the decisions and answers it should produce.

A scenario file is both a regression test and a demonstration script. Expected
values live next to the events, so a reviewer can predict each step before
running it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from .engine import Engine, EntityDef, IngestResult
from .inputs import ClaimIn, ObservationIn
from .model import Action, ClaimStatus
from .query import Answer, Memory


class SourceDef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    name: str


class EntitySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str | None = None
    name: str | None = None
    aliases: list[str] = []


class EventSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    at: datetime  # when MemoryMesh records it (transaction time)
    source: str
    text: str | None = None
    reported_at: datetime | None = None
    external_id: str | None = None
    quotes: str | None = None
    amends: str | None = None
    retracts: str | None = None
    claims: list[ClaimIn] = []
    expect: list[Action] = []  # one decision per claim, in order

    def observation(self, recorded_at: datetime | None = None) -> ObservationIn:
        return ObservationIn(
            id=self.id, source=self.source, external_id=self.external_id, text=self.text,
            recorded_at=recorded_at or self.at, reported_at=self.reported_at, quotes=self.quotes,
            amends=self.amends, retracts=self.retracts, claims=self.claims,
        )


class QueryExpect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["accepted", "disputed", "unknown"] | None = None
    value: Any = None
    values: list[Any] | None = None  # the sides of a dispute
    members: list[str] | None = None  # multi-valued: the members present
    support: list[str] | None = None  # observations that must back the answer
    contexts: int | None = None  # number of qualified answers for an underspecified question
    explanation_contains: str | None = None


class QuerySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    question: str
    entity: str
    attribute: str
    scope: dict[str, str] = {}
    member: str | None = None
    valid_at: datetime
    known_by: datetime | None = None
    expect: QueryExpect


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: str
    title: str
    description: str = ""
    pack: str
    sources: dict[str, SourceDef]
    entities: dict[str, EntitySpec] = {}
    events: list[EventSpec]
    queries: list[QuerySpec] = []
    final_status: dict[str, ClaimStatus] = {}


def load_scenario(path: str | Path) -> Scenario:
    return Scenario.model_validate(yaml.safe_load(Path(path).read_text()))


@dataclass
class EventOutcome:
    event: EventSpec
    result: IngestResult
    problems: list[str] = field(default_factory=list)


@dataclass
class QueryOutcome:
    query: QuerySpec
    answers: list[Answer]
    problems: list[str] = field(default_factory=list)


@dataclass
class Report:
    scenario: Scenario
    tenant: str
    events: list[EventOutcome] = field(default_factory=list)
    queries: list[QueryOutcome] = field(default_factory=list)
    status_problems: list[str] = field(default_factory=list)

    def problems(self) -> list[str]:
        out = [p for e in self.events for p in e.problems]
        out += [p for q in self.queries for p in q.problems]
        return out + self.status_problems

    @property
    def ok(self) -> bool:
        return not self.problems()


def check_answers(q: QuerySpec, answers: list[Answer]) -> list[str]:
    e = q.expect
    problems: list[str] = []
    if e.contexts is not None and len(answers) != e.contexts:
        problems.append(f"{q.id}: expected {e.contexts} qualified answers, got {len(answers)}")
    if e.members is not None:
        present = sorted(a.member for a in answers if a.status == "accepted" and a.value is True and a.member)
        if present != sorted(e.members):
            problems.append(f"{q.id}: expected members {sorted(e.members)}, got {present}")
    if e.status is None and e.support is None and e.explanation_contains is None:
        return problems
    if len(answers) != 1:
        return problems + [f"{q.id}: expected one answer, got {len(answers)}"]
    a = answers[0]
    if e.status is not None and a.status != e.status:
        problems.append(f"{q.id}: expected status {e.status}, got {a.status} ({a.explanation})")
    if e.status == "accepted" and e.value is not None and a.value != e.value:
        problems.append(f"{q.id}: expected value {e.value!r}, got {a.value!r}")
    if e.values is not None and sorted(map(str, (x.value for x in a.alternatives))) != sorted(map(str, e.values)):
        problems.append(f"{q.id}: expected dispute {sorted(e.values)}, got {[x.value for x in a.alternatives]}")
    if e.support is not None and not set(e.support) <= a.support_observations():
        problems.append(f"{q.id}: expected support {sorted(e.support)}, got {sorted(a.support_observations())}")
    if e.explanation_contains and e.explanation_contains.lower() not in a.explanation.lower():
        problems.append(f"{q.id}: explanation lacks {e.explanation_contains!r}: {a.explanation}")
    return problems


def run(engine: Engine, memory: Memory, scenario: Scenario, tenant: str | None = None) -> Report:
    tenant = tenant or scenario.scenario
    engine.create_tenant(
        tenant, scenario.pack, {sid: (s.kind, s.name) for sid, s in scenario.sources.items()},
        {eid: EntityDef(e.type, e.name, e.aliases) for eid, e in scenario.entities.items()}, replace=True,
    )
    report = Report(scenario, tenant)
    for event in scenario.events:
        result = engine.ingest(tenant, event.observation())
        outcome = EventOutcome(event, result)
        actions = [d.action for d in result.decisions]
        if event.expect and actions != event.expect:
            outcome.problems.append(
                f"{event.id}: expected {[a.value for a in event.expect]}, got {[a.value for a in actions]} "
                f"({'; '.join(d.reason for d in result.decisions)})"
            )
        report.events.append(outcome)
    for q in scenario.queries:
        answers = memory.ask(tenant, q.entity, q.attribute, q.scope, valid_at=q.valid_at, known_by=q.known_by,
                             member=q.member)
        report.queries.append(QueryOutcome(q, answers, check_answers(q, answers)))
    if scenario.final_status:
        rows = engine.store.claim_rows(tenant, list(scenario.final_status))
        for claim_id, expected in scenario.final_status.items():
            got = rows.get(claim_id, {}).get("status")
            if got != expected.value:
                report.status_problems.append(f"claim {claim_id}: expected status {expected.value}, got {got}")
    return report
