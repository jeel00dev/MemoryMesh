"""How does one key's write cost and storage grow with its history?

Two workloads on a single key (server, runtime.default_python, env=prod):
  repeat : one inventory record, then N runtime probes all reporting the same value
           (the normal case for monitoring: a probe every 5 minutes)
  change : N deploy receipts, each changing the value (one per day)

Prints per-write latency by bucket and the rows and bytes stored. Measured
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
        def size(table: str, tenant: str = tenant) -> tuple[int, float]:
            row = store.conn.execute(f"SELECT count(*) AS n, coalesce(sum(pg_column_size(x.*)), 0) AS b "
                                     f"FROM {table} x WHERE tenant = %s", (tenant,)).fetchone()
            return row["n"], row["b"] / 1e6

        (beliefs, belief_mb), (links, link_mb) = size("belief"), size("evidence")
        (checkpoints, checkpoint_mb), (_, claim_mb) = size("checkpoint"), size("claim")
        _, obs_mb = size("observation")
        current = store.conn.execute("SELECT count(*) AS n FROM belief WHERE tenant = %s AND upper_inf(known)",
                                     (tenant,)).fetchone()["n"]
        print(f"  belief rows {beliefs} ({current} current), {belief_mb:.2f} MB")
        print(f"  evidence links {links}, {link_mb:.2f} MB; checkpoints {checkpoints}, {checkpoint_mb:.2f} MB")
        print(f"  the evidence itself: claims {claim_mb:.2f} MB, observations {obs_mb:.2f} MB")

        all_claims = store.claims_for_key(tenant, key)
        spec = packs["fleet-ops"].attribute("runtime.default_python")
        t = time.perf_counter()
        for _ in range(5):
            compute(key, all_claims, spec)
        print(f"  a full recomputation from all {len(all_claims)} claims (what 0.4 did on every write): "
              f"{(time.perf_counter() - t) / 5 * 1000:.1f} ms")
        last = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=1)
        t = time.perf_counter()
        for _ in range(200):
            store.belief_at(tenant, key, last, datetime(2030, 1, 1, tzinfo=UTC))
        print(f"  point read: {(time.perf_counter() - t) / 200 * 1e6:.0f} µs")
        store.drop_tenant(tenant)


if __name__ == "__main__":
    main()
