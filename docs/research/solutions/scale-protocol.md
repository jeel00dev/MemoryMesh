# How to compare MemoryMesh solutions at scale

[Solution studies](README.md) · Proposed evaluation protocol · 5 December 2026

The next decision is whether a complete system can preserve the right answer, its evidence and its history for less total work. The local experiments isolate individual mechanisms. Use the following protocol to see whether their advantages survive integration. The volumes and budgets below are proposed test settings.

## Compare whole systems on identical inputs

| Variant | Implementation to compare | Which claim it tests |
|---|---|---|
| Authoritative reread | Read the current eligible source, with its permission check. Use a versioned source for historical queries when available. Report unsupported questions and source unavailability. | The service adds value over consulting the underlying system. |
| Retrieve and answer | Full history where feasible, lexical retrieval, exact dense retrieval, and hybrid retrieval using the same reader and evidence budget. | Retrieved evidence improves decisions at a manageable cost. |
| Keyed temporal ledger | A versioned observation log, typed entity/property keys, scoped authority rules and SQL projections. Use exact source spans, two time axes and an explicit disputed state. | A small inspectable system solves a useful fraction of the workload. |
| Ledger plus learned resolution | Keep the same ledger. Add an entity linker, classifier or generative adjudicator only where the key or action is unresolved. Freeze the schema of its proposed operation. Validate target ID, interval, permission and evidence span before committing. | The learned component adds coverage or quality after accounting for extra calls and review. |
| Ledger plus dependency repair | Recompute from source as a control. Compare lazy exact invalidation, conservative group counters and rereading the affected scope. Include graph traversal or incremental relational views as interchangeable implementations. | Reuse reduces full-lifecycle cost while the answers **and their cited premises** stay current. |
| Existing integrated system | Pin a published release or artifact such as Graphiti, plus its model, prompts, database and indexes. Map its observable outputs to the same tasks. | The gain survives comparison to an existing memory system. Document capabilities for which a comparable observable cannot be obtained. [Graphiti](https://github.com/getzep/graphiti) · [LEDGER research baseline](https://arxiv.org/html/2611.20927v1) |

For a managed service, report cost and observable behavior through its normal API. For research methods, use the authors' released configuration where possible and identify reimplementations. Never supply ground-truth field names, causal edges or trusted source labels to only one ordinary competitor. A separate run with gold information measures headroom.

## Workload ladder

1. **Replay the local fixtures.** Start with the public flight evidence, RefNLI, MemConflict and the deterministic storage and dependency streams. Keep their labels separate. A contradicted sentence, a changed property and a stale derived action ask different questions.
2. **Collect independent domain histories.** Use permissioned, de-identified event sequences from at least two domains with different authority policies, for example fulfillment and organizational policy. Retain original arrival order, source lineage, scopes, effective dates and genuine unresolved cases. Have two domain reviewers label decisions independently before reconciling disagreements. Hold out entire tenants, sources and time periods. Test source-rank drift on new publishers.
3. **Increase volume and diversity independently.** Proposed sizes are 100k, 1M and 10M versions. At each size vary history depth per key (8, 128, 2,048 versions), tenant skew, read/write ratios (1, 10, 100), and late/correction traffic (1%, 10%, 30%). Keep totals fixed when testing history depth. Run an initial sparse grid, then repeat around observed crossovers. Avoid interpreting duplicate copies of a small corpus as new language examples.
4. **Stress retrieval and repair.** Vary permitted candidate fraction (100%, 10%, 1%, 0.1%), the number of irrelevant candidates, paraphrases, and distance to the previous conflicting session. Vary dependency fan-out, chain depth, alternative support, and missed-edge rate. Include a correction recorded after an answer was cached, a revocation during search-index lag and a case in which a second lineage still supports the answer.
5. **Exercise the full service.** Start with one durable node, then multiple readers and writers, index rebuilds and replica lag. Use bursts and sustained writes to a few hot subjects. Run cold and warm cache phases. Compare closed-loop latency with an arrival-rate-driven load test and record queue growth or dropped requests. Increasing offered load past saturation must be visible in the report.

## Evaluate new search and storage algorithms fairly

The first dense baseline is an **exact nearest-neighbor scan within the authorized, time-eligible set**. It quantifies how much signal the embeddings carry before approximation loses any neighbors. Compare it with keyed lookup, BM25, rank fusion, and a learned reranker receiving the same candidate budget. Measure both retrieval of the original conflicting evidence and agreement with exact vector neighbors. These are different gold standards. Compare chunking by turn, claim and session and count encoding cost when documents change. [BEIR retrieval study](https://arxiv.org/abs/2104.08663)

Then compare exact search with HNSW and predicate-aware graph traversal. pgvector documents that approximate scans can return few remaining rows after filtering and provides iterative scans to extend a search. ACORN studies traversing eligible subgraphs under structured predicates. Test at matched recall of actual conflicting evidence, with a final authorization check on every candidate exposed outside the trusted service. Include the case where exact scanning is cheapest because the eligible set is small. [pgvector filtering and iterative scans](https://github.com/pgvector/pgvector#filtering) · [ACORN](https://arxiv.org/abs/2403.04871)

For a custom storage candidate, start with a **rebuildable per-scope temporal index** beside the canonical ordered log. Compare lookup at increasing effective-history depth against a covering B-tree and a native temporal engine. Also measure bytes per assertion, write amplification, ingest-to-visible lag, rebuild time and equality with canonical replay after a crash. If secondary indexing solves the measured bottleneck, there is little evidence for replacing the underlying transactional store. Distributed writers add a distinct issue: persist concurrent evidence branches and adjudicate them with domain authority and effective time. Logical write causality alone cannot decide which conflicting claim applies. [Temporal indexing with version compression](https://www.vldb.org/pvldb/vol1/1453951.pdf) · [Dynamo and reconciliation](https://www.amazon.science/publications/dynamo-amazons-highly-available-key-value-store)

## Record correctness, cost and uncertainty together

| Layer | What to collect for each variant |
|---|---|
| Evidence search | Both-side recall at a fixed candidate budget, precision, eligible candidate count, search p50/p95/p99 and time from ingestion until discoverable. |
| Write decision | Confusion matrix for replace, modify, coexist, reject, corroborate and defer. Score target record, resulting state and evidence span. Record false overwrites even when a later question happens to be answered correctly. |
| Read and action | Current accuracy, valid-time accuracy, knowledge-cutoff accuracy, disputed-case handling, wrong actions per 1,000 and answered fraction. Use matched coverage or show the risk–coverage curve. |
| Dependent decisions | Missed and unnecessary invalidations, affected decisions per correction, stale citation rate, time to repair and accuracy on cases with surviving independent support. |
| Confidence and scope | Reliability by source, domain and risk band. Test two principals before and after a role change, including graph citations and text fallback. Record unauthorized disclosures and over-withholding separately. |
| Whole-lifecycle cost | Build and reindex costs, input/cached/output tokens by model, embedding work, CPU/GPU time, memory, storage, I/O and read-side costs including retries. Record third-party prices with dates, human review and source calls separately. |

Use the same host class, resource limits, encoder, reader, data ordering and source freshness for paired comparisons. Report at least one strong non-model baseline. Reserve development data for thresholds, freeze choices before opening the final set, and rerun with multiple seeds. Bootstrap differences over independent histories or tenants. Repeated queries against one history do not create independent histories. Include raw numerators, denominators and the cost of unanswered cases.

**Example release decision.** A team could agree that an optimization must lower cost at the baseline's answered fraction while meeting a predeclared maximum stale-action rate. The domain owner sets the acceptable risk and noninferiority margin before testing. Require exact deterministic agreement for maintained invariants such as scope isolation, acknowledged writes, idempotent retries and authorized historical replay. Report the finite number of cases tested for each invariant. A release with faster reads and more stale answers earns a measured trade-off, not an unconditional improvement.

## Version each comparison

Keep the experiment ID, corpus commit and checksum, generator seed, labels and authority policy version, model and index settings, code revision, hardware, warm-up, concurrency and per-history results. Associate an architecture change with its matched control, operating range, confidence interval and known regressions. Promote the component only in the workload range supported by evidence. This makes it possible for a future contributor to reproduce the checkpoint and discover when its original recommendation stops holding.
