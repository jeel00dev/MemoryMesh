# Is MemoryMesh efficient? A measurement and what the research says

[Research index](../../README.md) · Efficiency review · 5 December 2026 · code at checkpoint 0.4

**The design is on the cheap side of the field; the current implementation is not.** MemoryMesh makes no language-model call to decide a conflict or to answer a structured question, which is where most published memory systems spend their compute. But every write re-reads, re-computes and re-saves the whole history of the fact it touches. Write time therefore grows linearly with a fact's history, and storage grows quadratically when a source keeps confirming the same value. Both problems have established fixes: incremental maintenance with early cutoff, and keeping evidence lists out of versioned rows.

The earlier smoke run missed this because it wrote only four observations per server.

## 1. Measurement

`backend/bench/history_depth.py` writes 2,000 observations to one fact (one server's production default Python) and reports the write time as the history grows. Setup: local Docker PostgreSQL 18, Ryzen 5 4600H, one connection, code at checkpoint 0.4 (`a827aba`).

- **Repeated readings:** one inventory record, then a runtime probe every 5 minutes reporting the same value. This is the normal case for monitoring.
- **Value changes:** a deploy receipt every day, each changing the value.

Median write time by how much history the fact already had:

| Writes so far | Repeated readings | Value changes |
|---|---:|---:|
| 1–250 | 14.9 ms | 24.4 ms |
| 501–750 | 37.8 ms | 105.1 ms |
| 1,001–1,250 | 68.2 ms | 191.8 ms |
| 1,751–2,000 | 134.1 ms | 331.0 ms |

State after 2,000 writes:

| | Repeated readings | Value changes |
|---|---:|---:|
| Belief rows (current) | 4,000 (2) | 5,333 (2,667) |
| Belief storage | 88.6 MB | 3.2 MB |
| Evidence ids copied into belief rows | 4,002,000 | 5,333 |
| The evidence itself (claims and observations) | 1.3 MB | 1.3 MB |
| Point read for that fact | 1.6 ms | 0.29 ms |

At 2,000 claims, loading the fact's claims took 38–45 ms and recomputing its timeline 12–28 ms, on every write.

If the trends hold, one probe every 5 minutes for a year (105,120 readings) would make each write take about 7 s and the belief rows of that one fact about 245 GB. These are extrapolations of the measured slope, not measurements.

## 2. Where the cost comes from

1. **Every write reprocesses the fact's whole history.** The engine loads all claims of the key (`store.claims_for_key`) and recomputes the timeline from scratch (`timeline.compute`). This made order-independence easy to guarantee, because the result is a pure function of all claims, but it costs O(history) per write.
2. **Evidence lists live inside versioned rows.** `materialize` diffs the key's current belief rows by signature, and `Interval.signature` includes the support and corroboration lists. An agreeing reading appends its id to the interval's support, so the row is closed and re-inserted with the whole list. Every version copies the list, which is quadratic in total.
3. **Derived facts are re-versioned when nothing changed.** The derived wheel tag copies its premise's support, so each agreeing reading re-versions it too, although its value never changes (`engine._rederive`).
4. **Round trips.** About 15 SQL statements per write regardless of history, which is about 80% of the 12 ms smoke-run write ([architecture §7](../architecture.md#7-scale)).
5. **The language model.** A free-text message costs one model call of 13–15 s on a free CPU (about 23 s during a render), holding about 2.7 GB of RAM while the model is loaded. Typed evidence (receipts, probes, inventory) makes no model call.

## 3. What other memory systems spend

| System | Model calls when writing | How a changed fact is handled | Reported cost |
|---|---|---|---|
| Mem0 (2025) | Extract facts, then decide add, update, delete or no-op against similar memories | Overwrite or delete (graph variant marks relations invalid) | Building LoCoMo memory took 49,765 s in MemFit's metered rerun with GPT-4.1-mini. Knowledge-update score 15.6, below plain long context (20.0), in the SJTU study |
| Zep / Graphiti (2025) | Several per episode: entities, resolution, facts, dates, invalidation | Bi-temporal edges, invalidated by model judgement, history kept | Best knowledge-update score in the SJTU study (44.4), but 155 s per query when construction is amortised over queries |
| A-MEM | Notes, links and memory evolution by the model | Rewrites notes | 9,240 s to build LoCoMo memory (MemFit) |
| LightMem (ICLR 2026) | Batched offline ("sleep-time") consolidation after input compression | Offline update | Up to 38× fewer tokens and 30× fewer calls than its baselines with GPT. In the SJTU study its compression lowered the exact-match score (10.7 vs 26.0 raw) |
| MemFit (Oct 2026 preprint) | None per turn; one summary call per conversation segment | None at write: the store is append-only and the reader sees old and new statements in date order at question time | 946 s to build, 3.9–52.6× faster and 81–87% fewer model calls than systems that call a model on write; 1.23 s per question |
| LEDGER (Nov 2026 preprint) | The model proposes facts | Rules handle validity and authority | Same accuracy as full replay (74.8%) on a LongMemEval subset with about 1% of the injected context |
| Memvara (open source, v0.11) | None for typed facts; one batched extraction call for prose | Deterministic single-valued resolution, two clocks, SQLite | Self-reported sub-millisecond writes without a model; 1 star and only self-authored benchmarks |
| **MemoryMesh 0.4** | **None for typed evidence; one per free-text message** | **Rules, authority policy, bitemporal history** | **12 ms writes on a fresh fact, growing with its history (§1); 0.3–0.8 ms reads with no model** |

LEDGER is the closest published design: a model proposes, rules decide. Memvara is the closest open-source project, but it is very early and unvalidated. Both should be cited as related work in the submission.

## 4. What the research says about cost

- **How far each write propagates sets the cost.** Zhou et al. compared 11 memory systems (SJTU, Tsinghua and MemTensor, June 2026). They found that "localized" updates give the best cost–utility balance and that whole-memory rewriting is the most expensive pattern. They also recommend timestamped validity with logical invalidation instead of deletion, keeping raw evidence, and using strong models to express answers rather than to resolve stale or conflicting memories. MemoryMesh follows the last three. Its write path breaks the first: each write propagates through the fact's whole history and into derived facts.
- **Model calls at write time dominate build cost.** MemFit removed them and built memory 3.9–52.6× faster than its baselines. It pays at read time instead: 2,210 input tokens per question, and the reader must resolve conflicts itself on every question.
- **Incremental validation is the standard remedy, and it can be checked exactly.** Governed Persistent Memory (Xu, August 2026) keeps a bitemporal agent-memory ledger. Its incremental engine validates only new events against the verified head instead of re-verifying the full history. That raised throughput from 12,295 to 44,156 events per second (3.6×) with byte-identical ledgers, confirmed by a 100,000-trace differential test against the full engine.
- **Memory pays only with enough reads per write.** The controlled study in [systems](systems.md#when-repair-costs-more-than-reading-again) found that rereading the source can be cheaper when reads are rare. Agents read memory at nearly every step, which favours paying once at write time. On this CPU, a model call at read time would cost 13–15 s per question; a structured MemoryMesh read costs under a millisecond.

**Conclusion:** keep decisions at write time and the model out of the read path, but make each write touch only what it changes.

## 5. Proven techniques to adopt

| Problem | Technique and evidence | Change in MemoryMesh | Expected effect, to be measured |
|---|---|---|---|
| Write time grows with history | Incremental view maintenance (Gupta and Mumick 1995; [DBSP](https://www.vldb.org/pvldb/vol16/p1601-budiu.pdf), VLDB 2023 best paper). Change propagation with early cutoff (Acar, Blelloch and Harper, POPL 2002; Mokhov, Mitchell and Peyton Jones, ICFP 2018). The same move in an agent-memory ledger: [GPM](https://arxiv.org/abs/2608.12476) | Resume the sweep from the interval in force just before the new evidence (less the conflict window), loading claims by time from an index. Stop as soon as the recomputed intervals match the stored ones. Keep the full recompute as the reference implementation | New evidence at the end of a history touches a constant number of claims, so write time stays flat. Backdated evidence costs in proportion to how far it reaches |
| Storage quadratic under repeated readings | Normalisation. Bitemporal stores derive history from immutable facts instead of copying it ([XTDB](https://docs.xtdb.com/about/time-in-xtdb.html)) | A belief row keeps only what it asserts: value, bounds, status, the claims that established it and the strength label. Agreeing evidence is linked from an append-only table, and who confirmed what, when, follows from the claims' `recorded_at`. Re-version a belief only when value, bounds, status or strength label change | One reading adds one claim, one observation, one decision and one link row, so storage grows with the evidence |
| Derived facts re-versioned when nothing changed | Early cutoff, as in build systems | Re-derive only when the premise's value or bounds change | Removes the second row written for each reading |
| About 15 round trips per write | Batching and group commit | A server-side write function or batched statements; multi-observation batches for bulk loads | Fewer round trips per write (already planned in [architecture §7](../architecture.md#7-scale)) |
| 13–15 s model call on the write path | LightMem's offline consolidation; MemFit's model-free insert; schema-driven small extractors such as [GLiNER2](https://arxiv.org/abs/2507.18546) (EMNLP 2025 demo, a few hundred million parameters, runs on CPU) | Store a free-text message at once and extract in background batches. Skip the model when no entity or attribute word from the domain pack occurs. Trial GLiNER2 against the 4B model on a fresh labelled set | Writes stop waiting for the model and the model runs less often. A small extractor could also cut RAM and time, unverified on our task |
| Identical readings fill the evidence log at scale | Report-by-exception, as used by industrial process historians | Optional for scale runs: fold identical consecutive readings from one source into one run (first seen, last seen, count) | Evidence grows with changes rather than with polling rate |

## 6. What not to do

- **Rebase on Graphiti or Mem0.** They call a model on every write and resolve conflicts by model judgement. On a CPU-only 4B model, several calls per message would take over a minute, and the SJTU study measured this as the expensive pattern.
- **Resolve conflicts at read time with the model.** This is MemFit's choice. It gives the cheapest build, but every question then costs a model call, answers stop being reproducible, and source authority and "known as of" are lost.
- **Find and update facts by vector similarity.** With exact search and two common embedding models, the nearest stored fact was the one being updated for only 13–17% of 400 updates, and "newest version wins" answered 15 of 24 scenario questions correctly even with perfect matching ([vector matching check](vector-matching.md)).
- **Compress the evidence.** Compression lowered exact recall in the SJTU study, and provenance needs the verbatim message.

## 7. How a fix would be verified

- Rerun `bench/history_depth.py` before and after: write time at 2,000 versus the first writes, belief storage, point reads.
- Run a randomized differential test where incremental equals full recompute on random histories, including backdated evidence, amendments, retractions, copies and disputes. Run the existing 42 tests, including the arrival-order property, unchanged.
- Rerun `bench/smoke.py` at 1,000 servers to check that writes to fresh facts did not get slower.

## 8. Result in checkpoint 0.5

Fixes 1–3 of §5 were implemented: resumable sweeps with checkpoints, evidence links instead of evidence lists in beliefs, and range-limited beliefs and derived conclusions with early cutoff. An engine that recomputes everything is kept as the reference, and random histories must give identical stored state in both modes ([architecture §6](../architecture.md#6-guarantees-and-how-they-are-checked)).

Same benchmark, 0.4 and 0.5 back to back on the same machine and load:

| Per write, first 250 → last 250 of 2,000 writes to one fact | 0.4 | 0.5 |
|---|---|---|
| Repeated identical readings | 16 → 130 ms | 9.5 → 9.1 ms |
| A value change every day | 30 → 375 ms | 11 → 18 ms |
| Belief storage, repeated readings | 4,000 rows, 88.7 MB | 2 rows; links and checkpoints 0.7 MB |
| Brand-new facts (`bench/smoke.py` median) | 6.6 ms | 9.2 ms |

What it cost and what remains:

- **Short histories pay more.** A write to a fact with a few observations is about 2.5 ms slower because of the checkpoint and link bookkeeping. On a single fact, 0.5 is already faster within its first 250 writes. Fix 4 (fewer round trips) is the remedy and moves to checkpoint 0.7.
- **The planner needed help.** PostgreSQL's estimates for range conditions made it read every current belief of a long-history fact instead of using an index. Reading in index order fixed writes and latest-knowledge reads. A question at an earlier known-by time still falls back to a table scan on a database dominated by one long history; it needs a check at scale.
- **Fix 5 (the model off the write path) is not done** and belongs with the API in checkpoint 0.6.

## Sources

- Zhou et al., [Are We Ready For An Agent-Native Memory System?](https://arxiv.org/abs/2606.24775), June 2026 preprint: §4.3 Table 2, §4.5 Figure 11, Findings 3, 5 and 6.
- Piehl and Ye, [MemFit: Efficient Long-Term Agentic Memory](https://arxiv.org/abs/2610.00872), October 2026 preprint: §4.3 resource consumption and latency.
- Xu, [Governed Persistent Memory](https://arxiv.org/abs/2608.12476), August 2026 preprint: §4.2 and Table 7.
- [LightMem: Lightweight and Efficient Memory-Augmented Generation](https://arxiv.org/abs/2510.18866), ICLR 2026.
- Abtahi et al., [Memanto](https://arxiv.org/abs/2604.22085), April 2026 vendor preprint. It claims no model call at write and lists Zep and the Mem0 graph variant at two or more calls per write; the latter figures are given without a measurement method.
- [Memvara](https://github.com/memvara/memvara), open-source repository, README, BENCHMARKS and LIMITATIONS, as read on 5 December 2026.
- [LEDGER](https://arxiv.org/html/2611.20927v1), [Zep](https://arxiv.org/abs/2501.13956) and [Mem0](https://arxiv.org/abs/2504.19413), as summarised in [systems](systems.md) and [research directions](research-directions.md).
- Budiu et al., [DBSP: Automatic Incremental View Maintenance for Rich Query Languages](https://www.vldb.org/pvldb/vol16/p1601-budiu.pdf), PVLDB 16(7), 2023.
- Zaratiana et al., [GLiNER2](https://arxiv.org/abs/2507.18546), EMNLP 2025 system demonstrations.
- Gupta and Mumick, "Maintenance of Materialized Views: Problems, Techniques, and Applications", IEEE Data Engineering Bulletin, 1995. Acar, Blelloch and Harper, "Adaptive Functional Programming", POPL 2002. Mokhov, Mitchell and Peyton Jones, "Build Systems à la Carte", ICFP 2018.

[Research index](../../README.md)
