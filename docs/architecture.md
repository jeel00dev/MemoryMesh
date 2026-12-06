# MemoryMesh architecture

[Project README](../README.md) · [Problem statement](problem-statement.md) · [Research](research/problem-and-outcomes.md) · [Solution studies](research/solutions/README.md)

**Checkpoint 0.6 · 5 December 2026.** The core engine (0.3) turns typed evidence into explained decisions and bitemporal answers with provenance, with no language model involved. Checkpoint 0.4 adds free-text input. A local 4B model runs on the CPU only, so no API key is needed and no text leaves the machine. Checkpoint 0.5 makes writes incremental: a write costs what it changes rather than the length of a fact's history, and storage grows with the evidence ([efficiency review](research/efficiency-review.md)). Checkpoint 0.6 puts the engine behind a REST API, an MCP server and a web UI, with a flagship fleet-operations scenario. Baselines and measurements at scale are next.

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
WRITE  (one transaction per observation; serialised per tenant, whose recorded time only moves forward)
  observation (receipt · chat · ticket · wiki · probe · API event)
   → observation log     immutable, idempotent (id, producer event id, content hash)
   → typed claims        structured sources: as sent       | free text: local 4B model + guards (0.4)
   → resolve entity      id, alias, slug and fuzzy match against known entities
   → recompute key       timeline = f(claims, policy), resumed from the last    [timeline.py]
                         checkpoint the new evidence cannot reach (0.5)
   → decide              classify the change, rule id + reason                  [adjudicate.py]
   → persist             claim statuses, evidence links, bitemporal beliefs, checkpoints,
                         decisions, derived conclusions (each only for the changed time range)

READ   (index lookups; no language model on the structured path)
  (entity, attribute, context, valid_at, known_by)
   → belief row → value | dispute | unknown, with interval, evidence chain, strength, plans
  REST + live events · MCP · web UI (0.6) · free-text questions → typed query (planned)
```

| Module | Responsibility |
|---|---|
| `policy.py` | Domain packs: attributes, context dimensions, cardinality, source authority and thresholds, derivation rules |
| `timeline.py` | Pure function from a claim set to the accepted history of one key, plus a status and reason per claim; resumable from a checkpoint |
| `adjudicate.py` | Names what one claim changed, as one of seven actions with a stable rule id |
| `derive.py` | Derived conclusions from premise timelines; certain answers across disputes |
| `engine.py` | Write path and transaction boundaries |
| `query.py` | Read path: answers, timelines, belief evolution, fleet queries, explanations |
| `store.py`, `schema.sql` | All SQL; bitemporal belief and evidence tables, checkpoints |
| `extract.py`, `llm.py`, `timeparse.py` | Free text → typed claims: prompt and schema from the domain pack, local model client, deterministic guards, date resolution |
| `evaluate.py` | Extraction measured against hand-written claims, decisions and answers |
| `scenario.py`, `cli.py` | Replayable scenarios with expected outcomes; the `mm` command |
| `service.py` | The verbs every interface shares (remember, recall, why, history, which, catalog, lineage, ledger), errors with hints, and the inbox reader for text-only evidence |
| `api.py`, `mcp_server.py` | REST API with server-sent events and the bundled UI; MCP server over stdio |
| `frontend/` | Web UI (React, TypeScript): overview, facts with a history timeline and the two-lane time chart, the memory map (canvas, every subject and link), provenance boards and per-subject lineage, activity log, connection snippets |

## 4. Data model

| Record | Meaning | Mutability |
|---|---|---|
| **Observation** | One piece of evidence: source, text or payload, `recorded_at` (when MemoryMesh received it), optional `reported_at`, and links: `quotes`, `amends`, `retracts` | Immutable |
| **Claim** | One typed assertion: entity, attribute, context (scope), value, modality (observed, reported, planned, hypothetical), effective time (`valid_from`, optional `valid_to`), whether the start is exact, authority, evidence text | Only its status changes |
| **Key** | (entity, attribute, context[, member]). Claims compete only within one key | n/a |
| **Decision** | The outcome of one claim: action, rule id, reason, affected claims, derived effects, policy version | Append-only |
| **Belief** | One interval of accepted state or dispute, with `valid` (when it held in the world) and `known` (when MemoryMesh held that belief) ranges | Only `known` is closed when what the belief asserts changes |
| **Evidence link** | A claim that supports or corroborates a key, the point in valid time it counts for (a copy counts at its origin), and a `known` range. Answers read the links that fall inside a belief's interval, as known at the question's known-by time | Only `known` is closed when the claim's role changes |
| **Checkpoint** | The sweep state of a key after each group of simultaneous claims. A write resumes from the last checkpoint its evidence cannot reach | A cache, rebuilt from claims |

A database constraint (`belief_no_overlap`, GiST exclusion) guarantees that a key never holds two beliefs for the same valid time and the same known time.

Until 0.4 each belief stored its evidence lists, so every agreeing reading wrote a new version of the belief with a longer list: storage grew with the square of the readings. Since 0.5 a reading adds one evidence link, and a belief gets a new version only when what it asserts changes ([efficiency review](research/efficiency-review.md)).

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

Every pack also has a `curator` kind (authority 100 unless the pack sets its own): a person settling a conflict from the interface (5.9). Among simultaneous claims the highest authority wins, and the losers are kept as *overruled*. Equal authority with different values is a **dispute**. In the `fleet-ops` pack a person's chat message can establish a first value, but only a receipt, a scan or a probe can change it, and a wiki page never counts.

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

### 5.6a Relations between subjects

Facts can point at other subjects. An attribute with `ref` holds the id of another subject (an owner team, the cluster
a service runs on); for a multi-valued attribute each member is one (the APIs a service calls, the advisories it is
vulnerable to). `scope_refs` marks context dimensions whose values are subjects: `service.library` keyed by
`library: requests` holds the version of that library in the build, and links the service to the library. Relations
are not stored separately: `GET /v1/{memory}/graph` reads them from the current beliefs, so they follow every decision,
correction and removal like any other fact, and the dependency structure the brief asks for is the memory itself. A
pack's `map` section says how the UI lays the graph out (frames by owning team or by namespace, column order,
headline facts per kind, and whether the map's nodes are subjects or memories); the engine never reads it.

`GET /v1/{memory}/map` lists every memory once: each fact held now (accepted or disputed) with the sources that back
it, and every other claim with the state it ended in: planned, pending (too weak alone), needs context, hypothetical,
rejected, overruled, corrected (amended by its source), withdrawn (retracted), a side of a dispute, or a past value that
held before the current one. A claim points at the fact of its key, and a corrected claim also at the fact its
correction is about. The claims that back a fact as it stands are counted in it, not listed, so every claim appears
exactly once.

### 5.7 Derived conclusions

A derivation rule maps a premise attribute to a target attribute on the same entity and context. Derived timelines are materialised and recomputed whenever a premise timeline changes, following chains, so they carry the same two clocks. When a premise is disputed, a conclusion is accepted only if it holds under every alternative (a certain answer). Otherwise there is no conclusion, and the explanation names the disputed premise. Several rules may justify one target, which provides alternative support.

### 5.8 Confidence

MemoryMesh reports **evidence strength**, not an uncalibrated probability:

- **authoritative**: supported by a source at or above the change threshold
- **corroborated**: also confirmed by an independent source
- **provisional**: only low-authority support
- **disputed**: equal-authority evidence conflicts

Copies are listed but never counted as independent. A calibrated probability needs labelled outcomes and is deferred until real workloads exist ([foundations §4](research/foundations.md)).

### 5.9 Questions, settling, and a memory as a file (checkpoint 0.7)

**Questions in plain words.** `ask` reads a question in code against the memory's own vocabulary: the names and aliases of its subjects, the words of each attribute (label, name, description), the context values it has seen with the pack's synonyms, the values it holds now, and time phrases (a day is read as it ended, "in August" as the month ended, "what did we think on…" as what was known then). It scores (subject, attribute) pairs, preferring a subject the attribute applies to and holds, and runs `recall`, `why`, `history` or `which`. A question that names no subject becomes a fleet-wide `which` when it names a held value, and goes to the only subject holding the attribute otherwise. Only when the words are not enough does the local model fill in the same form, and its form is kept only if every name in it exists. Nothing in `ask` decides anything; it chooses which verb answers.

**Settling.** `settle` records what a person checked as evidence from `you`, a source of the built-in `curator` kind. A value for a disputed or unverified fact is dated from the start of the open conflict, so it joins the claims of that moment: the highest authority wins (5.3), agreeing evidence becomes support, and the other side is overruled with its reason. Nothing is overwritten, and later evidence still changes the fact by the usual rules. Context for an open question is an amendment of the original report (5.5): the same source restates it with the missing context, so it keeps its own weight. Answering a question does not make the report true. Derived facts are settled through their premises.

**A memory as a file.** An export holds the sources, the subjects with their aliases, and every observation in recorded order with the typed facts it carried (as read, for messages the local model read, so an import needs no model). Import replays them. Decisions are a pure function of the evidence and the policy, so the rebuilt memory has the same facts and the same decisions, which a test checks.

## 6. Guarantees and how they are checked

| Guarantee | Check |
|---|---|
| Current state does not depend on arrival order | `test_arrival_order_does_not_change_what_is_believed_now`: Server A replayed in six random orders gives identical timelines, derived conclusions and claim statuses. Pure-engine permutation test in `test_timeline.py` |
| Retries and duplicates are no-ops | `test_duplicate_evidence_is_a_no_op` (same id; same content from the same source) |
| What was known is never rewritten | Monotonic `recorded_at` (`test_recorded_time_never_moves_backwards`). Beliefs are closed, never edited (`test_belief_about_one_day_evolves_and_stays_reproducible`) |
| One belief per key and time | GiST exclusion constraint `belief_no_overlap` |
| Every decision is explained | Each decision stores a rule id, a reason and its policy version. `test_every_decision_rule_is_exercised` covers all 19 rule ids |
| Expected answers on the research fixture | `scenarios/server-a.yaml`: the six questions of the research trace plus three more, 22 checks |
| Incremental writes store what full recomputation stores | `test_incremental.py`: random histories (backdated, simultaneous and copied evidence, disputes, amendments before and after what they amend, retractions, plans, explicit ends, multi-valued attributes, missing context) are written by an incremental and by a full-recompute engine. Beliefs with their known-time history, evidence links, claim statuses, decisions and checkpoints must be identical: 12 histories per test run, plus a 300-reading history. During development, 270 more random histories of 30 to 80 observations were also identical |

## 7. Scale

**Why it partitions.** Direct conflicts exist only within one key, so data can be sharded by tenant and entity with no cross-shard transaction on the write path. A write locks its tenant, because a tenant's recorded time only moves forward, and the keys it touches. Different tenants are written in parallel; within one tenant, writes run one at a time for now (§10). Derived effects stay on the same entity and context.

**Why it stays cheap.** Language-model cost (from 0.4) grows with *new observations*, not with *questions × history*. Duplicates and copies are detected by hash and origin, and structured sources and rule-decided conflicts use no model at all. Questions are index lookups. Graph views, search indexes and caches are projections that can be rebuilt from the observation log.

**First measurement (smoke run, not a benchmark).** `backend/bench/smoke.py` on a laptop (Ryzen 5 4600H), local Docker PostgreSQL 18, one connection, 1,000 synthetic servers, 4,000 observations:

| Measure | Result |
|---|---|
| Write | p50 ≈ 12 ms, p95 ≈ 27–35 ms per observation (≈ 65 observations/s on one connection) |
| Where write time goes | ≈ 80% waiting on about 15 SQL round trips per observation (each ≈ 0.3 ms plus commit ≈ 1.5 ms). MemoryMesh's own logic (timelines, decisions) is a few percent of runtime |
| Point question (SQL only) | p50 ≈ 0.5–0.8 ms, including the network round trip |
| Fleet question ("which servers ran 3.10 in prod on day 20, as known on day 25?") | One query over 5,000 belief rows, 30–100 ms across runs on a busy laptop |

**History depth (checkpoint 0.5).** `backend/bench/history_depth.py` writes 2,000 observations to one fact. 0.4 and 0.5 ran back to back on the same machine, each on a fresh database, with a Blender render taking much of the CPU during both (load average 5–10):

| Per write, first 250 → last 250 writes | 0.4 | 0.5 |
|---|---|---|
| Repeated identical readings | 16 → 130 ms | 9.5 → 9.1 ms |
| A value change every day | 30 → 375 ms | 11 → 18 ms (a step near write 750, flat after) |
| Belief storage, repeated readings | 4,000 rows, 88.7 MB | 2 rows; links and checkpoints 0.7 MB |
| Fresh facts, `bench/smoke.py` median | 6.6 ms | 9.2 ms |

A load-independent check counted the database pages each per-write query reads at 300 and at 2,000 changes: checkpoint lookup 3 and 3, claims to reprocess 5 and 5, and the overlap check the exclusion constraint runs on every insert 15 and 12. Reading current beliefs in index order matters: left to its row estimates, PostgreSQL read every current belief of the fact (387 pages at 2,000 changes) instead of 3.

The engine logic is cheap; the cost is I/O orchestration. The levers, in order, for checkpoint 0.7:

1. Batch ingestion: many observations per transaction, with set-based loads and writes.
2. A server-side write function: one round trip per observation.
3. Parallel writers partitioned by key, with a pooled connection per writer.
4. Incremental recomputation from the affected time (done in 0.5).
5. A fleet-query index on (tenant, attribute, value).

The [scale protocol](research/solutions/scale-protocol.md) defines the 100k / 1M / 10M-version runs and the baselines.

## 8. The language model at the edges (checkpoint 0.4)

**Local and CPU-only, with no API key.** [Qwen3.5-4B](https://huggingface.co/bartowski/Qwen_Qwen3.5-4B-GGUF) (IQ4_XS quantization, 2.67 GB, Apache-2.0) runs under llama.cpp's `llama-server` (`scripts/llm-server.sh`). Every GPU device is hidden from llama.cpp and no layer is offloaded, so the model never competes with rendering; `MEMORYMESH_LLM_GPU=1` offloads it later. This was verified on 5 December 2026: llama.cpp reported *"no usable GPU found"*, and the RX 5600's VRAM stayed at 1,784–1,785 MiB while the model loaded. No text leaves the machine.

A 4B model is enough because it only reads. Everything with consequences is done by code:

| Step | Done by | Guard |
|---|---|---|
| Read the message | Model: a quote, the entity as written, the attribute (from the pack's closed list), the value, the context, the modality, the date phrase, and whether that date is an effective start | The pack's JSON schema is compiled into a grammar, so malformed output and undeclared attributes cannot be produced. The quote comes first, so the model copies its evidence before filling in fields |
| Ground | Code | The quote must occur in the message, or the fact is dropped |
| Dates | Code (`timeparse.py`) | The model copies "5 March"; code resolves it against the message time. Small models are unreliable at calendar arithmetic |
| Values and names | Code | Version numbers are normalised. Names resolve through ids, aliases and fuzzy matching, otherwise they get a new id |
| Decide | Engine | Unchanged: the model never decides what is true |
| Repeat | Cache | Outputs are keyed by model, prompt version, policy, source kind and text, so replays are free and identical |

The fixed instructions and examples (about 1,000 tokens) stay in llama.cpp's prefix cache, so each new message costs only its own tokens. The prompt, schema and examples all come from the domain pack: a new domain needs a new pack, not new code. The client speaks the OpenAI-compatible JSON API, so a hosted model could replace the local one behind the same interface.

**Measured on 5 December 2026** with `mm eval-extract` (Qwen3.5-4B IQ4_XS, CPU only; summaries in [`bench/results/`](../bench/results/README.md)):

| Set | Facts exactly right | Facts found | Facts invented | Same decisions as hand-written | Answers correct |
|---|---|---|---|---|---|
| Development: 5 scenarios, 30 facts | 30/30 | 30/30 | 0 | 30/30 | 24/24 |
| Held-out: 12 messages, 14 facts, first and only clean run | 11/14 | 13/14 | 0 | 11/12 | n/a |
| Held-out after one fix prompted by its errors (quote check made punctuation-insensitive) | 12/14 | 14/14 | 0 | 12/12 | n/a |

How to read this table:

- On the first run, seven development texts left out something their hand-written facts state: six omitted dates, and one amendment named neither the server nor the version. The texts were corrected. On the amendment, the model left the server blank and the guard dropped the fact instead of guessing.
- The held-out messages were written before the model first ran and are now used up. The next measurement needs fresh messages.
- Two kinds of error remain on held-out text: a date applied to a neighbouring clause, and "might" read as planned instead of hypothetical. Neither changed a decision. Both plans and hypotheticals leave the accepted value unchanged.

**Speed.** A new message takes about 13–15 s on a free CPU: about 60 new prompt tokens and about 83 output tokens at 7–9 tokens/s. Output is bound by memory bandwidth, so shorter field names in the schema are the cheapest speed-up. While Blender rendered on 10 of 12 threads, a message took about 23 s. Cached messages are instant.

**Not yet extracted from text:** links between observations (quotes, amendments, retractions), which still come from structured metadata; fuzzy periods such as "last week"; and free-text questions.

## 9. Checkpoints

| Checkpoint | Content | Status |
|---|---|---|
| 0.1 | Problem, failure modes, outputs, prior art | Done (research) |
| 0.2 | Six reproducible solution experiments, scale protocol | Done (research) |
| 0.3 | Core engine, bitemporal store, decisions, derived conclusions, scenarios, CLI | Done |
| 0.4 | Free-text extraction with a local 4B model on the CPU, deterministic guards, date resolution, entity matching, extraction cache, measured evaluation with a held-out set | Done |
| 0.5 | Incremental write path: checkpoints, evidence links, range-limited beliefs and derived conclusions, differential test against full recomputation. Research: [efficiency review](research/efficiency-review.md), [vector matching check](research/vector-matching.md) | Done |
| 0.6 | REST API with live events, MCP server, web UI (overview, facts with a history timeline and a two-lane time chart with replay, a memory map of every subject and link, provenance boards and per-subject lineage, activity log, connection snippets); relations between subjects; three demos: fleet operations (tutorial), a real PyTorch bug hunt (4,715 claims), and a year of llama.cpp development from its git history (1,076 claims, 1,098 memories on the map) | Done |
| **0.7** | Use it end to end: questions in plain words (`ask`: read in code, the local model only fills the same form), settling disputes, unverified reports and open questions from the interface (`settle`, a built-in curator source), live toasts for evidence from agents, a memory as a file (export, import by replay, delete), a local-model agent example | **Done** |
| 0.8 | Premium finish: one palette everywhere, time travel for the whole app, a guided tour, a one-paragraph story per fact, laptop layouts and keyboard paths | Next |
| 0.9 | Baselines (naive retrieval, newest-wins, vector matching with an LLM update), accuracy, cost and latency at scale | Planned |
| 1.0 | Hackathon submission: one-command setup, demo video, CI | Planned |

## 10. Known limitations

- The web UI draws every belief and piece of evidence of the fact it shows. A fact with thousands of readings needs aggregation in the chart; the API already returns ranges.
- Free text is extracted from one message at a time. Links between messages (quotes, amendments, retractions) and free-text questions still need structured input.
- Contradictions are detected between simultaneous claims. Two claims whose *explicit* intervals overlap at different anchors are treated as a change, not a dispute.
- Effective times are instants. A fuzzy period ("last week", "next sprint") currently falls back to the time of the report; it should become a window with uncertain bounds.
- Extraction speed depends on free CPU. With a Blender render using about 10 of 12 threads, a message took about 24 s; cached messages are instant.
- Derivation rules are value maps over one premise. Rules over several premises, and agent-recorded decisions with premises checked at read time, are planned. A derived attribute with several rules is recomputed over its whole timeline when a premise changes; with one rule, only from the changed range.
- A write costs what it changes. Evidence backdated far into a long history therefore costs in proportion to the history after its effective time.
- The bookkeeping that keeps long histories cheap (checkpoints and evidence links) makes a write to a brand-new fact about 2.5 ms slower than in 0.4. Fewer round trips per write (§7) is the remedy.
- A question asked with an earlier known-by time uses the GiST index on (valid, known). On a database dominated by one long-history fact, PostgreSQL's estimates for range conditions led it to scan the table instead (about 0.4–1.3 ms at 5,000 rows). With many facts the index is selective; this needs a check at the 0.7 scale runs.
- Writes take a per-tenant lock to keep `recorded_at` monotonic. Scale-out moves this to per-key ordering with a hybrid logical clock.
- Access control is not yet enforced at read time. The schema keeps provenance per claim so permissions can be applied through derived answers ([research](research/foundations.md#7-historical-facts-and-current-permissions)).
