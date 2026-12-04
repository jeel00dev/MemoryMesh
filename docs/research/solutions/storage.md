# Storage for corrected facts and historical queries

[Solution studies](README.md) · Local storage experiment · 5 December 2026

**Start with an indexed store for accepted, scoped facts.** At 1,048,576 synthetic versions, an ordinary slot index already answered the historical point lookup in 23.2 microseconds median. Adding effective time, recorded time and the value to the index brought it to 13.7 microseconds, with 5.81 MiB of additional index space. These warm local measurements justify keeping an ordinary database in the comparison as the project grows.

## Storage choices to put behind the same interface

| Candidate | What it gives the team | Work that remains |
|---|---|---|
| Transactional SQL with an evidence log and indexed assertions | Record evidence and its decision in one transaction. Query typed keys and effective and recorded times. PostgreSQL range types and GiST indexes support interval overlap, which is useful for finding incompatible assertions. | Define identity, authority, ambiguity and interval semantics. Use overlap constraints on accepted, single-valued views only. Competing raw observations must remain representable. [PostgreSQL range types](https://www.postgresql.org/docs/18/rangetypes.html) |
| Native bitemporal database | XTDB exposes valid-time and system-time queries directly. This simplifies replay after backdated corrections and joins over historical state. | Represent two conflicting *claims* under distinct IDs. Revisions to one document cannot express two live, differently sourced assertions unless the model preserves both. Compare result sets and ingestion lag under actual late writes. [XTDB temporal semantics](https://docs.xtdb.com/about/time-in-xtdb.html) |
| Evidence graph with a transactional source of record | A claim, decision, source version and supporting premise set can each have an ID. A graph projection helps trace dependencies and explain why a decision changed. | Benchmark targeted traversals against indexed SQL edge tables and recursive queries over the same graph. Fence asynchronous reads at a committed revision and enforce visibility across every traversed edge. [Graphiti implementation](https://github.com/getzep/graphiti) · [Provenance vocabulary](https://www.w3.org/TR/prov-o/) |
| A purpose-built temporal index | Lomet et al. integrated a time-split B-tree and compression into a transaction-time database. It is precedent for separating old versions from hot pages. | Their index addresses transaction time. A custom index for MemoryMesh must also satisfy scope, valid time, independent evidence and concurrent corrections. First prototype a rebuildable secondary index. Compare it to tuned SQL and a native temporal store before taking on primary storage, crash recovery and backup. [VLDB paper](https://www.vldb.org/pvldb/vol1/1453951.pdf) |

### Minimum write and read contract for a later implementation

An observation needs a tenant, source ID, source revision, evidence location and recorded time. Give the extracted claim its own immutable identity. A decision references the candidate claims, its target, applicable policy version, evidence and outcome. An accepted interval is a view over those decisions. A read takes the entity, property, scope, effective time, knowledge cutoff and current principal. Return the value or alternatives, status, evidence IDs and the revision the reader observed. This contract allows the team to compare different backends on the same outputs.

When a late source moves an effective boundary, replay the affected accepted intervals and write the decision and invalidation event atomically. Deduplicate retries by producer and event ID. Use a durable change stream keyed by commit revision for optional graph and search projections. For a read requiring the last acknowledged write, either wait for the projection watermark or consult the canonical store. Apply the caller's current permission checks to both paths, including historical results. PostgreSQL's serializable isolation can require whole-transaction retries after a serialization failure. [PostgreSQL concurrency documentation](https://www.postgresql.org/docs/18/transaction-iso.html)

## Local result for historical point reads

| Stored versions | Layout | Extra index MiB | Index build seconds | Historical median µs | Current median µs |
|---:|---|---:|---:|---:|---:|
| 65,536 | Scan | 0 | 0 | 1,961.6 | 1,988.5 |
| 65,536 | Index on slot | 0.66 | 0.013 | 21.0 | 23.4 |
| 65,536 | Covering index | 1.03 | 0.030 | 13.2 | 12.9 |
| 1,048,576 | Scan | 0 | 0 | 32,396.0 | 32,209.5 |
| 1,048,576 | Index on slot | 11.02 | 0.248 | 23.2 | 26.3 |
| 1,048,576 | Covering index | 16.83 | 0.434 | 13.7 | 13.2 |

SQLite 3.53.4, Python 3.14.8, AMD Ryzen 5 4600H, Linux x86-64, database files on tmpfs. The median uses the same 12 queries of each kind, repeated three times per layout after four warm-up queries. All three layouts agreed with the Python reference on the matched 24 queries at each size. Both indexed layouts also agreed on all 600 probes per size. A preceding run on the same machine measured 13.6 µs for the million-row historical covering-index read and 21.7 µs for its slot-index counterpart. Machine load and cache state affect the precise timings. [How SQLite covering indexes work](https://sqlite.org/queryplanner.html)

The two data sizes increase the number of subjects. Each subject keeps exactly 32 versions, which favors an index on subject alone. The experiment measures warm reads from a constructed view. Building the index after bulk loading excludes per-event write amplification. Long histories for hot subjects, range joins, competing writers, source permissions, durable I/O, recovery and multi-node throughput all warrant separate tests. It would be premature to translate the microseconds into a service-level promise.

## Reproduction

This experiment compares three physical layouts of the **same** SQLite fact table. The unit is a version of a single-valued property with reliable integer identifiers. The accepted value is the latest effective entry visible at the requested recorded time, including subsequent amendments to that entry. Intervals are implicit and persist until a successor. The test covers late arrivals and unknown values before the first visible record. A source-extracted claim with unresolved authority would need adjudication before writing this view.

```python
import collections
from pathlib import Path
import random
import sqlite3
import statistics
import tempfile
import time

def events(slot):
    # 24 distinct effective instants and eight late source amendments.
    for t in range(24):
        seen = t + ((7 * t + slot) % 5)
        value = (slot + t) % 19
        yield slot, t, seen, value
        if t % 3 == 0:
            yield slot, t, seen + 7, (value + 1) % 19

select = """SELECT val FROM fact WHERE slot=? AND effective<=? AND recorded<=?
            ORDER BY effective DESC, recorded DESC LIMIT 1"""
layouts = {"scan": None, "slot": "slot", "covering": "slot,effective DESC,recorded DESC,val"}

def queries(n):
    rng = random.Random(113)
    out = []
    for i in range(600):
        slot = rng.randrange(n)
        effective, known = (40, 40) if i % 2 else (rng.randrange(24), rng.randrange(35))
        eligible = [row for row in events(slot) if row[1] <= effective and row[2] <= known]
        out.append(((slot,effective,known), max(eligible)[3] if eligible else None))
    return out

print("sqlite", sqlite3.sqlite_version)
for n in (2048, 32768):
    probes = queries(n)
    for name, index in layouts.items():
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "history.sqlite"
            db = sqlite3.connect(f)
            db.execute("CREATE TABLE fact(slot INTEGER,effective INTEGER,recorded INTEGER,val INTEGER)")
            db.executemany("INSERT INTO fact VALUES(?,?,?,?)",
                           (row for slot in range(n) for row in events(slot)))
            db.commit()
            before = f.stat().st_size
            begin = time.perf_counter()
            if index:
                db.execute(f"CREATE INDEX ix ON fact({index})")
                db.commit()
            build_seconds = time.perf_counter() - begin
            extra = f.stat().st_size - before
            # Compare the identical 24 queries across layouts. Indexed variants also check all 600.
            workload = probes[:24] if name == "scan" else probes
            for inputs, _ in workload[:4]:
                db.execute(select, inputs).fetchone()
            latencies = collections.defaultdict(list)
            for repeat in range(3):
                for i, (inputs, expected) in enumerate(workload):
                    begin = time.perf_counter_ns()
                    result = db.execute(select, inputs).fetchone()
                    elapsed_us = (time.perf_counter_ns() - begin) / 1000
                    assert (result[0] if result else None) == expected
                    if i < 24:
                        latencies["current" if i % 2 else "historical"].append(elapsed_us)
            print(n * 32, name, len(workload), "build_s", round(build_seconds,3),
                  "extra_MiB", round(extra / 2**20,2),
                  "paired_p50_us", {k: round(statistics.median(v),1) for k,v in latencies.items()})
            db.close()
```
