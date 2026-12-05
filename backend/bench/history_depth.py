"""How does one key's write cost and storage grow with its history?

Two workloads on a single key (server, runtime.default_python, env=prod):
  repeat : one inventory record, then N runtime probes all reporting the same value
           (the normal case for monitoring: a probe every 5 minutes)
  change : N deploy receipts, each changing the value (one per day)

Prints per-write latency by bucket, belief rows, stored bytes and array sizes. Measured
results and their analysis: docs/research/efficiency-review.md.

    uv run python bench/history_depth.py --n 2000
"""

from __future__ import annotations

import argparse
import statistics
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from memorymesh.engine import Engine
from memorymesh.inputs import ClaimIn, ObservationIn
from memorymesh.model import Key, Modality
from memorymesh.policy import load_packs
from memorymesh.store import Store, connect
from memorymesh.timeline import compute

ROOT = Path(__file__).resolve().parents[2]
SOURCES = {
    "inventory": ("inventory_scan", "Fleet inventory"),
    "deploy": ("deploy_receipt", "Deploy system"),
    "probe": ("runtime_probe", "Runtime probe"),
}


def events(kind: str, n: int) -> list[ObservationIn]:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    out = [ObservationIn(source="inventory", recorded_at=t0, claims=[ClaimIn(
        entity="srv-1", attribute="runtime.default_python", scope={"env": "prod"}, value="3.10",
        modality=Modality.OBSERVED, valid_from=t0)])]
    values = ["3.11", "3.12", "3.10"]
    for i in range(1, n):
        if kind == "repeat":
            at = t0 + timedelta(minutes=5 * i)
            out.append(ObservationIn(source="probe", recorded_at=at + timedelta(seconds=30), claims=[ClaimIn(
                entity="srv-1", attribute="runtime.default_python", scope={"env": "prod"}, value="3.10",
                modality=Modality.OBSERVED, valid_from=at, start_exact=False)]))
        else:
            at = t0 + timedelta(days=i)
            out.append(ObservationIn(source="deploy", recorded_at=at + timedelta(hours=1), claims=[ClaimIn(
                entity="srv-1", attribute="runtime.default_python", scope={"env": "prod"},
                value=values[i % 3], modality=Modality.OBSERVED, valid_from=at)]))
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=2000)
    parser.add_argument("--bucket", type=int, default=250)
    args = parser.parse_args()

    store = Store(connect())
    packs = load_packs(ROOT / "scenarios" / "packs")
    engine = Engine(store, packs)
    key = Key.make("srv-1", "runtime.default_python", {"env": "prod"})

    for kind in ("repeat", "change"):
        tenant = f"bench-depth-{kind}"
        engine.create_tenant(tenant, "fleet-ops", SOURCES, replace=True)
        ms: list[float] = []
        for obs in events(kind, args.n):
            t = time.perf_counter()
            engine.ingest(tenant, obs)
            ms.append((time.perf_counter() - t) * 1000)

        print(f"\n== {kind}: {args.n} observations on one key")
        for b in range(0, args.n, args.bucket):
            chunk = ms[b:b + args.bucket]
            print(f"  writes {b + 1:>5}-{b + len(chunk):>5}: median {statistics.median(chunk):7.2f} ms")
        stats = store.conn.execute(
            """SELECT count(*) AS rows,
                      count(*) FILTER (WHERE upper_inf(known)) AS current_rows,
                      sum(pg_column_size(b.*)) AS bytes,
                      max(cardinality(support) + cardinality(corroboration)) AS max_ids_in_row,
                      sum(cardinality(support) + cardinality(corroboration)) AS total_ids_stored
               FROM belief b WHERE tenant = %s""", (tenant,)).fetchone()
        claim_bytes = store.conn.execute(
            "SELECT sum(pg_column_size(c.*)) AS b FROM claim c WHERE tenant = %s", (tenant,)).fetchone()["b"]
        obs_bytes = store.conn.execute(
            "SELECT sum(pg_column_size(o.*)) AS b FROM observation o WHERE tenant = %s", (tenant,)).fetchone()["b"]
        print(f"  belief rows {stats['rows']} ({stats['current_rows']} current), "
              f"{stats['bytes'] / 1e6:.2f} MB; largest row lists {stats['max_ids_in_row']} evidence ids; "
              f"{stats['total_ids_stored']} ids stored in total")
        print(f"  evidence itself: claims {claim_bytes / 1e6:.2f} MB, observations {obs_bytes / 1e6:.2f} MB")

        claims = store.claims_for_key(tenant, key)
        spec = packs["fleet-ops"].attribute("runtime.default_python")
        t = time.perf_counter()
        for _ in range(5):
            compute(key, claims, spec)
        print(f"  recomputing the timeline from {len(claims)} claims: {(time.perf_counter() - t) / 5 * 1000:.1f} ms")
        t = time.perf_counter()
        for _ in range(5):
            store.claims_for_key(tenant, key)
        print(f"  loading those claims from PostgreSQL: {(time.perf_counter() - t) / 5 * 1000:.1f} ms")
        last = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=1)
        t = time.perf_counter()
        for _ in range(200):
            store.belief_at(tenant, key, last, datetime(2030, 1, 1, tzinfo=UTC))
        print(f"  point read: {(time.perf_counter() - t) / 200 * 1e6:.0f} µs")
        store.drop_tenant(tenant)


if __name__ == "__main__":
    main()
