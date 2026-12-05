"""Incremental writes must store exactly what a full recomputation stores.

Random histories (backdated and near-simultaneous evidence, disputes, copies,
amendments that arrive before or after what they amend, retractions, plans, explicit
ends, multi-valued attributes, missing context) are written twice: by an engine that
resumes each key from a checkpoint, and by one that recomputes every key from all of
its claims. Every stored table must come out identical, including the known-time
history of beliefs and evidence, the decisions and their reasons, and the checkpoints.

MEMORYMESH_DIFF_SEEDS sets the number of random histories (default 12).
"""

from __future__ import annotations

import os
import random
from datetime import UTC, datetime, timedelta

from memorymesh.engine import Engine
from memorymesh.inputs import ClaimIn, ObservationIn
from memorymesh.model import Key, Modality
from memorymesh.store import Store, connect

SOURCES = {
    "inventory": ("inventory_scan", "Inventory"), "deploy": ("deploy_receipt", "Deploy"),
    "probe1": ("runtime_probe", "Probe 1"), "probe2": ("runtime_probe", "Probe 2"),
    "jira": ("ticket", "Tickets"), "chat": ("chat", "Chat"), "wiki": ("wiki", "Wiki"),
}
VALUES = ["3.10", "3.11", "3.12"]
T0 = datetime(2026, 3, 1, tzinfo=UTC)


def _claim(rng: random.Random, entity: str, env: str | None, at: datetime) -> ClaimIn:
    if rng.random() < 0.15:  # a multi-valued attribute: which versions are installed
        return ClaimIn(entity=entity, attribute="runtime.installed_python", value=rng.choice(VALUES),
                       present=rng.random() < 0.7, modality=Modality.OBSERVED, valid_from=at,
                       start_exact=rng.random() < 0.6)
    roll = rng.random()
    modality = (Modality.PLANNED if roll < 0.08 else Modality.HYPOTHETICAL if roll < 0.12
                else Modality.OBSERVED if roll < 0.7 else Modality.REPORTED)
    return ClaimIn(
        entity=entity, attribute="runtime.default_python", scope={"env": env} if env else {},
        value=rng.choice(VALUES), modality=modality, valid_from=at, start_exact=rng.random() < 0.6,
        valid_to=at + timedelta(hours=rng.randint(1, 96)) if rng.random() < 0.08 else None,
    )


def random_history(seed: int, n: int = 30) -> list[ObservationIn]:
    rng = random.Random(seed)
    events: list[dict] = []
    anchors: list[datetime] = []
    for i in range(n):
        source = rng.choice(list(SOURCES))
        event: dict = {"id": f"e{i}", "source": source, "claims": []}
        roll = rng.random()
        earlier = [e for e in events if e["claims"]]
        if roll < 0.06 and earlier:  # withdraw an earlier observation of the same source
            target = rng.choice(earlier)
            event.update(source=target["source"], retracts=target["id"])
        elif roll < 0.14 and earlier:  # amend an earlier observation of the same source
            target = rng.choice(earlier)
            old = target["claims"][0]
            event.update(source=target["source"], amends=target["id"], claims=[old.model_copy(update={
                "value": rng.choice(VALUES) if rng.random() < 0.5 else old.value,
                "valid_from": old.valid_from + timedelta(hours=rng.choice([-30, -1, 0, 2, 24])),
            })])
        elif roll < 0.22 and earlier:  # a copy quoting an earlier observation
            target = rng.choice(earlier)
            old = target["claims"][0]
            event.update(source=rng.choice(["wiki", "chat"]), quotes=target["id"], claims=[old.model_copy(update={
                "value": old.value if rng.random() < 0.85 else rng.choice(VALUES)})])
        else:
            if anchors and rng.random() < 0.35:  # simultaneous with earlier evidence: groups and disputes
                at = rng.choice(anchors) + timedelta(seconds=rng.choice([0, 0, 30, 299, 300, 301, 900]))
            else:
                at = T0 + timedelta(hours=rng.randint(0, 24 * 20))
            anchors.append(at)
            env = rng.choice(["prod", "prod", "staging"]) if rng.random() > 0.05 else None
            entity = rng.choice(["server-x", "server-x", "server-y"])
            event["claims"] = [_claim(rng, entity, env, at) for _ in range(1 if rng.random() < 0.9 else 2)]
        events.append(event)
    # An amendment that arrives before the observation it amends.
    with_claims = [i for i, e in enumerate(events) if e["claims"] and not e.get("amends") and not e.get("quotes")]
    if len(with_claims) > 3:
        j = rng.choice(with_claims[1:])
        target = events[j]
        early = {"id": f"e{n}", "source": target["source"], "amends": target["id"],
                 "claims": [target["claims"][0].model_copy(update={"value": rng.choice(VALUES)})]}
        events.insert(rng.randrange(0, j), early)
    out = []
    recorded = T0
    for e in events:
        recorded += timedelta(minutes=rng.randint(1, 60 * 30))
        out.append(ObservationIn(id=e["id"], source=e["source"], recorded_at=recorded, quotes=e.get("quotes"),
                                 amends=e.get("amends"), retracts=e.get("retracts"), claims=e["claims"]))
    return out


def stored_state(store: Store, tenant: str) -> dict[str, list]:
    def rows(sql: str) -> list:
        return [tuple(r.values()) for r in store.conn.execute(sql, (tenant,)).fetchall()]

    return {
        "claims": rows("SELECT id, status, status_reason, superseded_by, retracted_by FROM claim "
                       "WHERE tenant = %s ORDER BY id"),
        "beliefs": rows("SELECT entity_id, attribute, scope_key, member, status, value, alternatives, start_exact, "
                        "earliest_start, derived, justification, valid, known FROM belief WHERE tenant = %s "
                        "ORDER BY entity_id, attribute, scope_key, member, lower(known), lower(valid)"),
        "evidence": rows("SELECT claim_id, role, value, at, known FROM evidence WHERE tenant = %s "
                         "ORDER BY claim_id, lower(known)"),
        "decisions": rows("SELECT observation_id, claim_id, action, rule, reason, affected, effects FROM decision "
                          "WHERE tenant = %s ORDER BY seq"),
        "checkpoints": rows("SELECT entity_id, attribute, scope_key, member, group_at, state FROM checkpoint "
                            "WHERE tenant = %s ORDER BY entity_id, attribute, scope_key, member, group_at"),
    }


def assert_same(incremental: dict, full: dict, label: str) -> None:
    for table, b in full.items():
        a = incremental[table]
        if a != b:
            first = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
            raise AssertionError(
                f"{label}: {table} differ at row {first} ({len(a)} incremental vs {len(b)} full rows)\n"
                f"  incremental: {a[first] if first < len(a) else '-'}\n  full:        {b[first] if first < len(b) else '-'}"
            )


def run_both(dsn: str, packs, events: list[ObservationIn], label: str) -> None:
    with connect(dsn) as conn:
        store = Store(conn)
        engines = {"inc": Engine(store, packs, incremental=True), "full": Engine(store, packs, incremental=False)}
        for name, engine in engines.items():
            engine.create_tenant(f"{label}-{name}", "fleet-ops", SOURCES, replace=True)
        for event in events:
            for name, engine in engines.items():
                engine.ingest(f"{label}-{name}", event)
        assert_same(stored_state(store, f"{label}-inc"), stored_state(store, f"{label}-full"), label)
        assert_reads_agree(store, f"{label}-inc")
        for name in engines:
            store.drop_tenant(f"{label}-{name}")


def assert_reads_agree(store: Store, tenant: str) -> None:
    """Reads with the latest knowledge use current beliefs; they must equal the general 2-D lookup."""
    now = datetime(2030, 1, 1, tzinfo=UTC)
    keys = store.conn.execute("SELECT DISTINCT entity_id, attribute, scope_key, member FROM belief WHERE tenant = %s",
                              (tenant,)).fetchall()
    for k in keys:
        key = Key(k["entity_id"], k["attribute"], k["scope_key"], k["member"])
        bounds = store.conn.execute(
            "SELECT lower(valid) AS lo, upper(valid) AS hi FROM belief WHERE tenant = %s AND entity_id = %s "
            "AND attribute = %s AND scope_key = %s AND member = %s", (tenant, *k.values())).fetchall()
        points = {b["lo"] for b in bounds} | {b["hi"] for b in bounds if b["hi"]}
        points |= {t - timedelta(seconds=1) for t in points} | {T0 - timedelta(days=1)}
        for t in sorted(points):
            fast = store.belief_at(tenant, key, t, now, current=True)
            general = store.belief_at(tenant, key, t, now)
            assert (fast or {}).get("id") == (general or {}).get("id"), (tenant, key, t)


def test_incremental_writes_store_exactly_what_full_recomputation_stores(dsn, packs):
    for seed in range(int(os.environ.get("MEMORYMESH_DIFF_SEEDS", "12"))):
        run_both(dsn, packs, random_history(seed), f"diff{seed}")


def test_long_history_on_one_key_matches_full_recomputation(dsn, packs):
    """Hundreds of agreeing readings with changes and late corrections in between."""
    rng = random.Random(99)
    events, recorded = [], T0
    value = "3.10"
    for i in range(300):
        recorded += timedelta(minutes=5)
        if i % 60 == 59:
            value = rng.choice([v for v in VALUES if v != value])
            source, at = "deploy", recorded - timedelta(minutes=rng.choice([0, 3, 600]))  # some arrive late
        else:
            source, at = rng.choice(["probe1", "probe2"]), recorded - timedelta(seconds=30)
        events.append(ObservationIn(id=f"r{i}", source=source, recorded_at=recorded, claims=[ClaimIn(
            entity="server-z", attribute="runtime.default_python", scope={"env": "prod"}, value=value,
            modality=Modality.OBSERVED, valid_from=at, start_exact=source == "deploy")]))
    run_both(dsn, packs, events, "long")


def test_checkpoints_from_an_older_policy_are_never_resumed(dsn, packs):
    """Change thresholds mid-history: the next write of a key recomputes it under the new policy."""
    stricter = packs["fleet-ops"].model_copy(deep=True)
    stricter.version = f"{stricter.version}-stricter"
    spec = stricter.attributes["runtime.default_python"]
    spec.change_min, spec.conflict_window_seconds = 85, 3600
    events = random_history(7, n=40)
    with connect(dsn) as conn:
        store = Store(conn)
        for name, incremental in (("inc", True), ("full", False)):
            tenant = f"policy-{name}"
            Engine(store, packs, incremental=incremental).create_tenant(tenant, "fleet-ops", SOURCES, replace=True)
            for i, event in enumerate(events):
                pack = packs if i < 20 else {**packs, "fleet-ops": stricter}
                Engine(store, pack, incremental=incremental).ingest(tenant, event)
        assert_same(stored_state(store, "policy-inc"), stored_state(store, "policy-full"), "policy change")
        store.drop_tenant("policy-inc")
        store.drop_tenant("policy-full")
