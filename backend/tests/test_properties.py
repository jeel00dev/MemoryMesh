"""System properties: idempotent writes, order-independent state, immutable knowledge history."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import pytest

from memorymesh.engine import ClockError, EntityDef
from memorymesh.scenario import load_scenario, run

from .conftest import SCENARIOS

SERVER_A = load_scenario(SCENARIOS / "server-a.yaml")
PROD = {"env": "prod"}


def fingerprint(memory, tenant):
    def shape(rows):
        return [(r.start, r.end, r.status, r.value, sorted(str(a["value"]) for a in r.alternatives),
                 sorted(r.support)) for r in rows]

    return (
        shape(memory.timeline(tenant, "server-a", "runtime.default_python", PROD)),
        shape(memory.timeline(tenant, "server-a", "build.wheel_tag", PROD)),
        shape(memory.timeline(tenant, "server-a", "runtime.default_python", {"env": "staging"})),
    )


def setup(engine, tenant):
    engine.create_tenant(tenant, SERVER_A.pack, {sid: (s.kind, s.name) for sid, s in SERVER_A.sources.items()},
                         {"server-a": EntityDef("server", "Server A", ["Server A"])}, replace=True)


def test_arrival_order_does_not_change_what_is_believed_now(mesh, tenant):
    engine, memory = mesh
    run(engine, memory, SERVER_A, tenant=tenant)
    reference = fingerprint(memory, tenant)
    statuses = {r["id"]: r["status"] for r in engine.store.conn.execute(
        "SELECT id, status FROM claim WHERE tenant = %s", (tenant,)).fetchall()}

    rng = random.Random(7)
    base = datetime(2026, 3, 11, tzinfo=timezone.utc)
    for attempt in range(6):
        events = list(SERVER_A.events)
        rng.shuffle(events)
        shuffled = f"{tenant}-{attempt}"
        setup(engine, shuffled)
        for i, event in enumerate(events):
            engine.ingest(shuffled, event.observation(recorded_at=base + timedelta(hours=i)))
        assert fingerprint(memory, shuffled) == reference, [e.id for e in events]
        again = {r["id"]: r["status"] for r in engine.store.conn.execute(
            "SELECT id, status FROM claim WHERE tenant = %s", (shuffled,)).fetchall()}
        assert again == statuses, [e.id for e in events]


def test_duplicate_evidence_is_a_no_op(mesh, tenant):
    engine, memory = mesh
    run(engine, memory, SERVER_A, tenant=tenant)
    before = fingerprint(memory, tenant)
    e4 = SERVER_A.events[3]
    retry = engine.ingest(tenant, e4.observation())  # same id, old timestamp: a retry, not new evidence
    assert retry.duplicate_of == "E4" and retry.decisions == []
    copy = e4.observation(recorded_at=datetime(2026, 3, 12, tzinfo=timezone.utc)).model_copy(update={"id": None})
    assert engine.ingest(tenant, copy).duplicate_of == "E4"  # same content from the same source
    assert fingerprint(memory, tenant) == before


def test_recorded_time_never_moves_backwards(mesh, tenant):
    engine, memory = mesh
    run(engine, memory, SERVER_A, tenant=tenant)
    late = SERVER_A.events[0].observation(recorded_at=datetime(2026, 3, 2, tzinfo=timezone.utc))
    late = late.model_copy(update={"id": "E1-again", "text": "re-scan"})
    with pytest.raises(ClockError):
        engine.ingest(tenant, late)


def test_belief_about_one_day_evolves_and_stays_reproducible(mesh, tenant):
    engine, memory = mesh
    run(engine, memory, SERVER_A, tenant=tenant)
    rows = memory.evolution(tenant, "server-a", "runtime.default_python", PROD,
                            datetime(2026, 3, 5, 12, tzinfo=timezone.utc))
    values = [r.value for r in rows]
    collapsed = [v for i, v in enumerate(values) if i == 0 or v != values[i - 1]]
    assert collapsed == ["3.10", "3.12", "3.10"]
    assert rows[0].known_to is not None and rows[-1].known_to is None


def test_fleet_question_is_one_index_query(mesh, tenant):
    engine, memory = mesh
    run(engine, memory, SERVER_A, tenant=tenant)
    on_310 = memory.find(tenant, "runtime.default_python", "3.10", PROD,
                         valid_at=datetime(2026, 3, 5, 12, tzinfo=timezone.utc),
                         known_by=datetime(2026, 3, 9, 23, tzinfo=timezone.utc))
    assert [r["entity"] for r in on_310] == ["server-a"]
    on_312 = memory.find(tenant, "runtime.default_python", "3.12", PROD,
                         valid_at=datetime(2026, 3, 5, 12, tzinfo=timezone.utc),
                         known_by=datetime(2026, 3, 7, 23, tzinfo=timezone.utc))
    assert [r["entity"] for r in on_312] == ["server-a"]
