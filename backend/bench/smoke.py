"""Smoke measurement of the write and read paths on a synthetic fleet.

Not a benchmark: one process, one connection, local Docker Postgres, no
concurrency. It exists to catch pathological costs early and to give the
architecture notes a measured order of magnitude. The proper protocol is in
docs/research/solutions/scale-protocol.md (checkpoint 0.6).

    uv run python bench/smoke.py --servers 1000
"""

from __future__ import annotations

import argparse
import random
import statistics
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from memorymesh.engine import Engine
from memorymesh.inputs import ClaimIn, ObservationIn
from memorymesh.model import Modality
from memorymesh.policy import load_packs
from memorymesh.query import Memory
from memorymesh.store import Store, connect

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--servers", type=int, default=1000)
    parser.add_argument("--queries", type=int, default=2000)
    args = parser.parse_args()

    store = Store(connect())
    packs = load_packs(ROOT / "scenarios" / "packs")
    engine, memory = Engine(store, packs), Memory(store, packs)
    tenant = "bench-smoke"
    engine.create_tenant(tenant, "fleet-ops", {
        "inventory": ("inventory_scan", "Fleet inventory"), "deploy": ("deploy_receipt", "Deploy system"),
        "jira": ("ticket", "Change tickets"), "probe": ("runtime_probe", "Runtime probe"),
        "wiki": ("wiki", "Team wiki"),
    }, replace=True)

    rng = random.Random(42)
    day0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    events: list[ObservationIn] = []
    for s in range(args.servers):
        server = f"srv-{s:05d}"
        start = day0 + timedelta(minutes=s)
        migrate = start + timedelta(days=rng.randint(5, 40))
        events += [
            ObservationIn(source="inventory", recorded_at=start, claims=[ClaimIn(
                entity=server, attribute="runtime.default_python", scope={"env": "prod"}, value="3.10",
                modality=Modality.OBSERVED, valid_from=start)]),
            ObservationIn(source="jira", recorded_at=start + timedelta(days=1), claims=[ClaimIn(
                entity=server, attribute="runtime.default_python", scope={"env": "prod"}, value="3.12",
                modality=Modality.PLANNED, valid_from=migrate)]),
            ObservationIn(source="deploy", recorded_at=migrate + timedelta(days=2), claims=[ClaimIn(
                entity=server, attribute="runtime.default_python", scope={"env": "prod"}, value="3.12",
                modality=Modality.OBSERVED, valid_from=migrate)]),
            ObservationIn(source="wiki", recorded_at=migrate + timedelta(days=3), claims=[ClaimIn(
                entity=server, attribute="runtime.default_python", scope={"env": "prod"}, value="3.10",
                valid_from=migrate + timedelta(days=3), start_exact=False)]),
        ]
    events.sort(key=lambda e: e.recorded_at)

    write_ms = []
    began = time.perf_counter()
    for obs in events:
        t0 = time.perf_counter()
        engine.ingest(tenant, obs)
        write_ms.append((time.perf_counter() - t0) * 1000)
    total = time.perf_counter() - began

    beliefs = store.conn.execute("SELECT count(*) AS n FROM belief WHERE tenant = %s", (tenant,)).fetchone()["n"]
    read_us, sql_us = [], []
    for _ in range(args.queries):
        server = f"srv-{rng.randrange(args.servers):05d}"
        valid_at = day0 + timedelta(days=rng.randint(0, 60))
        known_by = valid_at + timedelta(days=rng.randint(0, 10))
        t0 = time.perf_counter()
        memory.ask(tenant, server, "runtime.default_python", {"env": "prod"}, valid_at=valid_at, known_by=known_by)
        read_us.append((time.perf_counter() - t0) * 1e6)
        from memorymesh.model import Key
        t0 = time.perf_counter()
        store.belief_at(tenant, Key.make(server, "runtime.default_python", {"env": "prod"}), valid_at, known_by)
        sql_us.append((time.perf_counter() - t0) * 1e6)

    def p(values, q):
        return sorted(values)[int(q * (len(values) - 1))]

    t0 = time.perf_counter()
    fleet = memory.find(tenant, "runtime.default_python", "3.10", {"env": "prod"},
                        valid_at=day0 + timedelta(days=20), known_by=day0 + timedelta(days=25))
    fleet_ms = (time.perf_counter() - t0) * 1000

    print(f"observations ingested : {len(events)} in {total:.1f} s ({len(events) / total:.0f}/s, single connection)")
    print(f"write latency (ms)    : p50 {statistics.median(write_ms):.2f}  p95 {p(write_ms, .95):.2f}  "
          f"p99 {p(write_ms, .99):.2f}")
    print(f"belief rows           : {beliefs}")
    print(f"point lookup SQL (µs) : p50 {statistics.median(sql_us):.0f}  p95 {p(sql_us, .95):.0f}")
    print(f"full answer (µs)      : p50 {statistics.median(read_us):.0f}  p95 {p(read_us, .95):.0f}  "
          f"(evidence join, plans, explanation)")
    print(f"fleet query           : {len(fleet)} servers on 3.10 in one query, {fleet_ms:.1f} ms")
    store.drop_tenant(tenant)


if __name__ == "__main__":
    main()
