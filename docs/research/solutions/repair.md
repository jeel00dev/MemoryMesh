# When to repair a cached decision

[Solution studies](README.md)

Seven cache policies were compared on the same stream of source changes and queries. Lazy invalidation used the fewest source reads when its recorded dependencies were complete. Hiding some dependencies made it look cheaper while silently returning stale decisions. Tracking version counters for groups of sources was useful when the application could bound which groups a decision might depend on.

## Evidence for the comparisons

TxCache uses tags derived from database reads to invalidate application caches. These tags can refer to index keys or more broadly to tables. Noria tracks partial state and supports reconstructing evicted results on demand. Both systems deal with structured data. A writer extracting a dependency from text also has to discover the right source. [TxCache, OSDI 2010](https://www.usenix.org/event/osdi10/tech/full_papers/Ports.pdf) · [Noria, OSDI 2018](https://www.usenix.org/conference/osdi18/presentation/gjengset)

Two preprints motivate stress conditions. Tether reports that its rate of acting on failed upstream support rose as high as 22.1% in simulated cases where the dependency and the verdict appeared in different sessions. Chu found on short records that maintaining memory could cost more than rereading, even where local repair consumed fewer revision tokens than rebuilding. The experiment below uses an independently generated workload to study those mechanisms. [Tether](https://arxiv.org/abs/2610.25123v2) · [When Evidence Changes](https://arxiv.org/html/2610.03902v1)

## Workload and reference answer

Sixteen groups contain twelve versioned records each. Each derived decision reads three distinct records. An update increments a record's version and toggles its binary state. A decision is true when at least two of its three inputs are true. A reference evaluator calculates both the expected decision and its three source versions before any policy runs. A wrong decision changes behavior. A stale proof cites one or more outdated source versions even if the decision happens to match. Every policy answers every query.

Five fixed seeds define five worlds. Each has 100 uniformly random source updates and either one or 32 reads after each update. Groups are equally likely to be queried. Within a group, 80% of draws use a hot subset containing one eighth of its views, and the rest sample the whole group. Using 16 or 96 views per group produces 256 or 1,536 views, with four or 24 dependents per source on average. Each policy in a condition receives identical inputs and requests. The independent replications are the five worlds. Queries within a world share state.

| Policy | How it serves current state |
|---|---|
| Reread | Read three source records for every decision. |
| Rebuild | Compute all derived decisions initially and again after each update. |
| Eager edges | Compute all decisions initially. On a write, recompute each view registered as depending on the changed source. |
| Lazy edges | On first use, compute and register a view. Mark affected cached views dirty on writes and recompute only at their next read. |
| Group epoch | Store a change counter for each source group and expire a cached decision when its group's counter changes. |
| Two-group epochs | Store counters for both a view's group and its designated neighboring group. A change to either expires the view. |
| Global epoch | Increment one counter per write. A cached decision can be reused within the same global version. |

The missing-lineage condition independently omits each reverse dependency with probability 0.20. The cross-group condition moves one input of every tenth view to a neighboring group. The two-group policy always includes both groups, even when all three inputs are local. Applying this approach to real data requires an independently established bound on which groups a calculation may read. Cross-group reads here are authorized. A source group labels data locality rather than access rights.

## Source reads with complete dependency records

Counts include initial construction, maintenance and queries, pooled across five worlds. All seven policies answered every query correctly with fresh proofs in these local-only conditions.

| Views per world | Reads per write | Queries | Reread | Rebuild | Eager edges | Lazy edges | Group epoch | Two groups | Global epoch |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 | 1 | 500 | 1,500 | 387,840 | 9,735 | 915 | 1,188 | 1,332 | 1,500 |
| 256 | 32 | 16,000 | 48,000 | 387,840 | 9,978 | 5,844 | 9,645 | 13,119 | 35,637 |
| 1,536 | 1 | 500 | 1,500 | 2,327,040 | 58,827 | 1,362 | 1,437 | 1,458 | 1,500 |
| 1,536 | 32 | 16,000 | 48,000 | 2,327,040 | 58,863 | 13,992 | 22,116 | 28,350 | 45,510 |

At 1,536 views and one read per write, lazy edges saved **138 source reads** while spending **1,275 edge registrations and 361 edge visits**, plus cache accesses. Even before charging cache lookups and storage, the average cost of those 1,636 metadata operations must stay below 8.44% of one source read to beat direct rereading. At 32 reads per write, lazy edges saved 34,008 source reads, with 9,852 registrations and 3,321 edge visits. These counts measure work under different conditions. Their financial or latency value depends on how the sources, cache and indexes are deployed.

## Failures when dependencies are missing or cross groups

Each condition below has 1,536 views per world and 16,000 queries across the five worlds. Entries show **wrong decisions / stale proofs**. A query can count in both. The embedded harness also emits counts for the smaller conditions.

| Policy | Local inputs, 20% omission probability | Neighboring inputs, complete edges | Neighboring inputs, 20% omission probability |
|---|---:|---:|---:|
| Reread or rebuild | 0 / 0 | 0 / 0 | 0 / 0 |
| Eager edges | 737 / 1,547 | 0 / 0 | 750 / 1,556 |
| Lazy edges | 501 / 1,038 | 0 / 0 | 513 / 1,044 |
| Group epoch | 0 / 0 | 25 / 65 | 25 / 65 |
| Two-group epochs or global epoch | 0 / 0 | 0 / 0 | 0 / 0 |

With local inputs and the 20% omission probability, lazy edges consumed 13,302 source reads compared with 13,992 for complete edges. Its wrong-decision rate reached 3.13% and its stale-proof rate reached 6.49%. Per-seed wrong-decision counts were 97, 90, 35, 149 and 130 out of 3,200 queries per seed. In the neighboring-input run, checking both groups spent 28,350 source reads and returned current proofs throughout. Checking a single group spent 22,116 reads but lost track of changes outside it. Invalidating globally spent 45,510 reads.

## Implications for an implementation

Cache demand-driven results with exact source-version dependencies where source reads can be instrumented. Compare that strategy with counters for the smallest verified superset of sources where individual edges can be missing. Keep direct authorized rereading in the comparison, particularly for infrequently reused results. Compare at equal correctness, freshness and answer coverage. Vary update fan-out, hot-key skew, cache capacity, write bursts and the cost of accessing the underlying source. Include dependencies that change after caching and revisions to a permission, source or rule itself.

This serial experiment uses fixed, shallow dependencies, free exact source lookup, atomic writes and no eviction. Its audit evaluator can see the true source tuple even when an invalidation edge is deliberately hidden. The experiment isolates consequences of incomplete tracking. Operational trials still need measurements of relationship extraction, alternative sufficient proofs, cross-shard invalidation delays, crash recovery, snapshot consistency and actual source, model and network costs.

## Reproduce the measurements

Save the Python block as `repair.py` and run `python3 repair.py > repair.csv`. It needs only the standard library and prints one header and 70 rows. Runtime is around 10 seconds on the test machine, including evaluation and data generation. The measured counts are independent of clock speed. The test environment used CPython 3.14.8, Linux x86-64, AMD Ryzen 5 4600H. With default CSV line endings the output SHA-256 was `ef912a09567a319d0ec8f60558ef2aa9f8335f12c2b4bede560d54521672b452`.

```python
"""Compare seven cache policies on identical deterministic update/read streams."""
import csv
import random
import sys
from collections import Counter

SCOPES, SOURCES, STEPS = 16, 12, 100
SEEDS = (17, 29, 43, 67, 89)
MODES = ("reread", "rebuild", "eager_edges", "lazy_edges", "scope_epoch",
         "pair_epoch", "global_epoch")


def workload(width, reads, seed, cross_group):
    rng = random.Random(seed)
    roots = [rng.randrange(1, 3) for _ in range(SCOPES * SOURCES)]
    specs = []
    for group in range(SCOPES):
        for _ in range(width):
            specs.append(tuple(group * SOURCES + lane * 4 + rng.randrange(4)
                               for lane in range(3)))
    if cross_group:
        for view in range(0, len(specs), 10):
            a, b, c = specs[view]
            specs[view] = (a, b, (c + SOURCES) % len(roots))
    truth = roots.copy()
    events = []
    for _ in range(STEPS):
        changed = rng.randrange(len(roots))
        truth[changed] += 1
        queries = []
        for _ in range(reads):
            group = rng.randrange(SCOPES)
            pool = max(1, width // 8) if rng.random() < .8 else width
            view = group * width + rng.randrange(pool)
            versions = tuple(truth[i] for i in specs[view])
            decision = sum(v % 2 for v in versions) >= 2
            queries.append((view, versions, decision))
        events.append((changed, queries))
    return roots, specs, events


def run(fixture, width, missing, mode, seed, cross_group):
    start, specs, events = fixture
    roots = start.copy()
    rng = random.Random(1000 + seed)
    captured = [[i for i in deps if rng.random() >= missing] for deps in specs]
    watchers = [[] for _ in roots]
    cache = {}
    epochs = [0] * SCOPES
    metrics = Counter()
    edges = mode in ("eager_edges", "lazy_edges")

    def epoch(view):
        group = view // width
        if mode == "global_epoch":
            return epochs[0]
        if mode == "scope_epoch":
            return epochs[group]
        if mode == "pair_epoch":
            return epochs[group], epochs[(group + 1) % SCOPES]
        return None

    def evaluate(view):
        metrics["source_reads"] += len(specs[view])
        versions = tuple(roots[src] for src in specs[view])
        return versions, sum(v & 1 for v in versions) > 1

    def materialize(view):
        if edges and view not in cache:
            for src in captured[view]:
                watchers[src].append(view)
                metrics["registrations"] += 1
        cache[view] = (epoch(view), evaluate(view))

    if mode in ("rebuild", "eager_edges"):
        for view in range(len(specs)):
            materialize(view)
    for source, queries in events:
        roots[source] += 1
        if mode == "rebuild":
            for view in range(len(specs)):
                materialize(view)
        elif edges:
            for view in watchers[source]:
                metrics["edge_visits"] += 1
                if mode == "eager_edges":
                    materialize(view)
                else:
                    cache[view] = None
        elif mode in ("scope_epoch", "pair_epoch"):
            epochs[source // SOURCES] += 1
        elif mode == "global_epoch":
            epochs[0] += 1
        for view, golden_versions, golden_decision in queries:
            if mode == "reread":
                versions, decision = evaluate(view)
            else:
                entry = cache.get(view)
                if entry is None or entry[0] != epoch(view):
                    materialize(view)
                versions, decision = cache[view][1]
            metrics["queries"] += 1
            metrics["wrong"] += decision != golden_decision
            metrics["stale_proof"] += versions != golden_versions
    if (not cross_group or mode != "scope_epoch") and (missing == 0 or not edges):
        assert metrics["wrong"] == metrics["stale_proof"] == 0
    assert metrics["wrong"] <= metrics["stale_proof"]
    return metrics


if __name__ == "__main__":
    fields = ("queries", "source_reads", "registrations", "edge_visits",
              "wrong", "stale_proof")
    writer = csv.writer(sys.stdout)
    writer.writerow(("views_per_scope", "reads_per_write", "cross_group",
                     "missing", "mode", *fields))
    cases = [(w, r, False) for w in (16, 96) for r in (1, 32)]
    cases.append((96, 32, True))
    for width, reads, cross_group in cases:
        fixtures = [(s, workload(width, reads, s, cross_group)) for s in SEEDS]
        for missing in (0, .2):
            for mode in MODES:
                pooled = Counter()
                for seed, fixture in fixtures:
                    pooled.update(run(fixture, width, missing, mode, seed, cross_group))
                writer.writerow((width, reads, cross_group, missing, mode,
                                 *(pooled[f] for f in fields)))

```
