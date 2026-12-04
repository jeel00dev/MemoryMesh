# MemoryMesh architecture

[Project README](../README.md) · [Problem statement](problem-statement.md) · [Research](research/problem-and-outcomes.md) · [Solution studies](research/solutions/README.md)

**Checkpoint 0.3 · 5 December 2026.** The core engine is implemented and tested without any language model: typed evidence in, explained decisions out, bitemporal answers with provenance. Claude-based extraction, the API and MCP server, and the web UI are the next checkpoints.

## 1. What MemoryMesh does

An agent sends evidence: a deploy receipt, a chat message, a wiki page, a probe reading. MemoryMesh turns it into typed claims, decides what each claim does to what it already holds (**record, corroborate, replace, modify, coexist, reject, defer**), and keeps the full history. Later the agent asks **what holds here, as of when, and why**. It gets back a value, a dispute with both sides, or "unknown", plus the evidence chain and an explanation. Conclusions derived from facts (for example which build to ship) are recomputed when the facts change.

The design principle is **language model at the edges, deterministic core**. A model is only needed to turn free text into typed claims and free-text questions into typed queries. Every decision about what is true is made by explicit rules over a bitemporal ledger: replayable, explainable, and independent of arrival order.

## 2. Design rules taken from the evidence

| Evidence (checkpoint 0.2, re-run on 5 Dec 2026) | Rule in MemoryMesh |
|---|---|
| Looking up earlier evidence by the same field found all 478 conflicting predecessors in the top 5; whole-session text search found 115. ([retrieval](research/solutions/retrieval.md)) | Every input becomes a **typed key** (entity, attribute, context). Conflicts are found by key lookup, not similarity search. Extraction quality is therefore the main risk, measured from checkpoint 0.4. |
| A classifier flagged 415 pairs at contradiction score ≥ 0.99; 51 were real contradictions. ([classifier](research/solutions/conflict-classifier.md)) | A model may **propose**; rules and a validator **commit**. No memory is overwritten on a score. |
| Picking the historically most reliable source per field beat majority vote, 2,444 vs 2,221 correct. ([adjudication](research/solutions/adjudication.md)) | **Source authority per attribute**, declared in a domain pack. Copies count once. Equal authority never resolves to "newest wins"; it becomes a dispute. |
| An indexed SQL lookup took about 14 µs at 1M stored versions. ([storage](research/solutions/storage.md)) | No custom storage engine. **PostgreSQL** with range types and a GiST exclusion constraint. |
| Lazy cache repair saved 3.4× source reads but returned 501 wrong decisions with 20% of dependency links missing. ([repair](research/solutions/repair.md)) | Dependencies are **captured by construction**: derivation rules declare what they read, so recomputation never depends on links inferred from text. |

## 3. System overview

```
WRITE  (one transaction per observation; serialised per key, parallel across keys)
  observation (receipt · chat · ticket · wiki · probe · API event)
   → observation log     immutable, idempotent (id, producer event id, content hash)
   → typed claims        structured sources: as sent       | free text: Claude extraction (0.4)
   → resolve entity      alias table                       | fuzzy match + Claude tie-break (0.4)
   → recompute key       timeline = f(all claims for the key, domain policy)   [timeline.py]
   → decide              classify the change, rule id + reason                  [adjudicate.py]
   → persist             claim statuses, bitemporal beliefs, decisions, derived conclusions

READ   (index lookups; no language model on the structured path)
  (entity, attribute, context, valid_at, known_by)
   → belief row → value | dispute | unknown, with interval, evidence chain, strength, plans
  free-text question → typed query (Claude, 0.4) · REST + MCP (0.5) · UI: graph, two time sliders (0.5)
```

| Module | Responsibility |
|---|---|
| `policy.py` | Domain packs: attributes, context dimensions, cardinality, source authority and thresholds, derivation rules |
| `timeline.py` | Pure function from a claim set to the accepted history of one key, plus a status and reason per claim |
| `adjudicate.py` | Names what one claim changed, as one of seven actions with a stable rule id |
| `derive.py` | Derived conclusions from premise timelines; certain answers across disputes |
| `engine.py` | Write path and transaction boundaries |
| `query.py` | Read path: answers, timelines, belief evolution, fleet queries, explanations |
| `store.py`, `schema.sql` | All SQL; bitemporal belief table |
| `scenario.py`, `cli.py` | Replayable scenarios with expected outcomes; the `mm` command |

## 4. Data model

| Record | Meaning | Mutability |
|---|---|---|
| **Observation** | One piece of evidence: source, text or payload, `recorded_at` (when MemoryMesh received it), optional `reported_at`, and links: `quotes`, `amends`, `retracts` | Immutable |
| **Claim** | One typed assertion: entity, attribute, context (scope), value, modality (observed, reported, planned, hypothetical), effective time (`valid_from`, optional `valid_to`), whether the start is exact, authority, evidence text | Only its status changes |
| **Key** | (entity, attribute, context[, member]). Claims compete only within one key | n/a |
| **Decision** | The outcome of one claim: action, rule id, reason, affected claims, derived effects, policy version | Append-only |
| **Belief** | One interval of accepted state or dispute, with `valid` (when it held in the world) and `known` (when MemoryMesh held that belief) ranges, support and corroboration | Only `known` is closed when the belief is revised |

A database constraint (`belief_no_overlap`, GiST exclusion) guarantees that a key never holds two beliefs for the same valid time and the same known time.

## 5. Semantics

### 5.1 Two clocks

Every question has a **valid time** (the moment in the world being asked about) and a **known-by time** (the knowledge used to answer). Asking about 5 March with what was known on 7 March can legitimately differ from asking with what is known today, and both answers stay reproducible. `recorded_at` never moves backwards for a tenant: late evidence is expressed by backdating `valid_from`, never by rewriting what was known.

### 5.2 Persistence and boundaries

A state claim asserts its value from its effective time (its anchor). The value persists until the next supported change or the claim's explicit end. Before the first anchor the value is unknown. A change can be **exact** (a receipt says "effective 6 March") or **observed** (a probe saw 3.11 at 12:00). For an observed change MemoryMesh reports the window: "changed after 6 March, seen at 10 March 12:00". Claims anchored within an attribute's conflict window count as simultaneous.

### 5.3 Authority policy

Each source kind has an authority from 0 to 100, overridable per attribute. Each attribute declares three thresholds:

| Threshold | Effect |
|---|---|
| `min_authority` | Below it a claim never counts as support. It corroborates when it agrees, is rejected when it contradicts, and is unverified when nothing is known. |
| `establish_min` | Authority needed to establish a first value for a key |
| `change_min` | Authority needed to change or override an accepted value |

Among simultaneous claims the highest authority wins, and the losers are kept as *overruled*. Equal authority with different values is a **dispute**. In the `fleet-ops` pack a person's chat message can establish a first value, but only a receipt, a scan or a probe can change it, and a wiki page never counts.

### 5.4 Decisions

| Action | Rule ids | When |
|---|---|---|
| record | `D-RECORD`, `D-RECORD-HISTORY` | First accepted value for a key, or for a period with none |
| corroborate | `D-CORROBORATE-INDEPENDENT`, `-COPY`, `-WEAK` | Agrees with accepted state. Copies and low-authority sources add no weight |
| replace | `D-REPLACE-CHANGE`, `-SETTLES-DISPUTE`, `-REMOVAL` | The world changed. The old value becomes historical from the effective time |
| modify | `D-MODIFY-AMENDMENT`, `-OVERRIDE`, `-RETRACTION` | Belief revision: an amendment, stronger simultaneous evidence, or a withdrawal corrects what was held |
| coexist | `D-COEXIST-SCOPE`, `-PLAN`, `-MULTIVALUE` | Not a conflict: a different context, a plan, or a multi-valued attribute |
| reject | `D-REJECT-OVERRULED`, `-AUTHORITY`, `-SUPERSEDED`, `-RETRACTED` | Kept for audit but excluded from state |
| defer | `D-DEFER-DISPUTE`, `-UNVERIFIED`, `-SCOPE` | Unresolved: equal-authority dispute, too little authority, or missing context. The reason states what would settle it |

*Replace* and *modify* follow the distinction between updating and revising a belief (Katsuno and Mendelzon; see [foundations](research/foundations.md)). "Migrated on 6 March" is a change in the world. "The receipt had the wrong date" is a correction of what we believed.

### 5.5 Copies, amendments and retractions

- **Copy** (`quotes`): a claim that repeats a claim of the quoted observation shares its origin's fate. It never counts as independent confirmation.
- **Amendment** (`amends`, same source): supersedes the amended observation's claims, and copies of them, in every context they touched.
- **Retraction** (`retracts`, same source): withdraws the observation's claims, and dependent state and conclusions are recomputed.

All three work when evidence arrives out of order. An original that arrives after its amendment is recognised as already superseded.

### 5.6 Context and multi-valued attributes

An attribute declares its context dimensions (for example `env`) and which are required. A claim missing a required dimension is set aside with a question ("which environment?") instead of being guessed. A question that leaves context out gets one qualified answer per matching context. Multi-valued attributes such as installed versions track each member separately, so 3.10 and 3.12 coexist until one is removed.

### 5.7 Derived conclusions

A derivation rule maps a premise attribute to a target attribute on the same entity and context. Derived timelines are materialised and recomputed whenever a premise timeline changes, following chains, so they carry the same two clocks. When a premise is disputed, a conclusion is accepted only if it holds under every alternative (a certain answer). Otherwise there is no conclusion, and the explanation names the disputed premise. Several rules may justify one target, which provides alternative support.

### 5.8 Confidence

MemoryMesh reports **evidence strength**, not an uncalibrated probability:

- **authoritative**: supported by a source at or above the change threshold
- **corroborated**: also confirmed by an independent source
- **provisional**: only low-authority support
- **disputed**: equal-authority evidence conflicts

Copies are listed but never counted as independent. A calibrated probability needs labelled outcomes and is deferred until real workloads exist ([foundations §4](research/foundations.md)).

## 6. Guarantees and how they are checked

| Guarantee | Check |
|---|---|
| Current state does not depend on arrival order | `test_arrival_order_does_not_change_what_is_believed_now`: Server A replayed in six random orders gives identical timelines, derived conclusions and claim statuses. Pure-engine permutation test in `test_timeline.py` |
| Retries and duplicates are no-ops | `test_duplicate_evidence_is_a_no_op` (same id; same content from the same source) |
| What was known is never rewritten | Monotonic `recorded_at` (`test_recorded_time_never_moves_backwards`). Beliefs are closed, never edited (`test_belief_about_one_day_evolves_and_stays_reproducible`) |
| One belief per key and time | GiST exclusion constraint `belief_no_overlap` |
| Every decision is explained | Each decision stores a rule id, a reason and its policy version. `test_every_decision_rule_is_exercised` covers all 19 rule ids |
| Expected answers on the research fixture | `scenarios/server-a.yaml`: the six questions of the research trace plus three more, 22 checks |

## 7. Scale

**Why it partitions.** Direct conflicts exist only within one key, so data can be sharded by tenant and entity with no cross-shard transaction on the write path. Writers lock per key, so two writes to the same fact never race and writes to different facts proceed in parallel. Derived effects stay on the same entity and context.

**Why it stays cheap.** Language-model cost (from 0.4) grows with *new observations*, not with *questions × history*. Duplicates and copies are detected by hash and origin, and structured sources and rule-decided conflicts use no model at all. Questions are index lookups. Graph views, search indexes and caches are projections that can be rebuilt from the observation log.

**First measurement (smoke run, not a benchmark).** `backend/bench/smoke.py` on a laptop (Ryzen 5 4600H), local Docker PostgreSQL 18, one connection, 1,000 synthetic servers, 4,000 observations:

| Measure | Result |
|---|---|
| Write | p50 ≈ 12 ms, p95 ≈ 27–35 ms per observation (≈ 65 observations/s on one connection) |
| Where write time goes | ≈ 80% waiting on about 15 SQL round trips per observation (each ≈ 0.3 ms plus commit ≈ 1.5 ms). MemoryMesh's own logic (timelines, decisions) is a few percent of runtime |
| Point question (SQL only) | p50 ≈ 0.5–0.8 ms, including the network round trip |
| Fleet question ("which servers ran 3.10 in prod on day 20, as known on day 25?") | One query over 5,000 belief rows, 30–100 ms across runs on a busy laptop |

The engine logic is cheap; the cost is I/O orchestration. The levers, in order, for checkpoint 0.6:

1. Batch ingestion: many observations per transaction, with set-based loads and writes.
2. A server-side write function: one round trip per observation.
3. Parallel writers partitioned by key, with a pooled connection per writer.
4. Incremental recomputation from the affected time, for keys with very long histories.
5. A fleet-query index on (tenant, attribute, value).

The [scale protocol](research/solutions/scale-protocol.md) defines the 100k / 1M / 10M-version runs and the baselines.

## 8. Where Claude fits (checkpoint 0.4)

| Step | Model role | Guard |
|---|---|---|
| Extraction | Free text → `ClaimIn` list with structured outputs, using a closed list of the pack's attributes and contexts, modality, normalised time, and the evidence span | Schema validation; the span must occur in the text; unknown attributes are refused; results cached by content hash and prompt version |
| Entity resolution | Tie-break between fuzzy candidates | Exact alias first; ambiguous cases are deferred, not guessed |
| Adjudication fallback | Only for cases the rules cannot name, for example update versus correction in prose | Proposal in a frozen schema; target, interval and evidence are validated before commit |
| Questions | Free text → typed query; answer phrasing with citations | The answer comes from the typed query result, not from the model's memory |

The test for 0.4: the same scenarios fed as raw text should reach the same decisions as the structured versions. We report the agreement rate rather than assume it.

## 9. Checkpoints

| Checkpoint | Content | Status |
|---|---|---|
| 0.1 | Problem, failure modes, outputs, prior art | Done (research) |
| 0.2 | Six reproducible solution experiments, scale protocol | Done (research) |
| **0.3** | Core engine, bitemporal store, decisions, derived conclusions, scenarios, CLI | **Done** |
| 0.4 | Claude extraction, entity resolution, fallback adjudication, free-text questions, response cache | Next |
| 0.5 | REST + MCP server, web UI (memory graph, two time sliders, decision log, evidence panel), flagship demo scenario | Planned |
| 0.6 | Baselines (naive retrieval, newest-wins, full context), accuracy, cost and latency at scale | Planned |
| 1.0 | Hackathon submission | Planned |

## 10. Known limitations of 0.3

- Input is structured. Free text needs checkpoint 0.4.
- Contradictions are detected between simultaneous claims. Two claims whose *explicit* intervals overlap at different anchors are treated as a change, not a dispute.
- Effective times are instants. Fuzzy times ("last week") will be represented as windows when extraction arrives.
- Derivation rules are value maps over one premise. Rules over several premises, and agent-recorded decisions with premises checked at read time, are planned for 0.5.
- Writes take a per-tenant lock to keep `recorded_at` monotonic. Scale-out moves this to per-key ordering with a hybrid logical clock.
- Access control is not yet enforced at read time. The schema keeps provenance per claim so permissions can be applied through derived answers ([research](research/foundations.md#7-historical-facts-and-current-permissions)).
