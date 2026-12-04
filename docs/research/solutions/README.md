# MemoryMesh solution studies

[Project research guide](../../../README.md) · Research checkpoint 0.2 · 5 December 2026

**The first implementation worth comparing is a transactional, time-aware evidence ledger with two input paths.** When a source supplies a stable subject and property, use those keys and the source's authority to find the applicable history. When an update arrives as prose, retrieve several earlier evidence spans, propose an interpretation and leave the decision open if identity, scope or authority is unclear. Link each accepted decision to its evidence so subsequent corrections can trigger selective repair.

This is a candidate architecture for an end-to-end trial. Six local experiments below tested specific choices inside it. Together they show why the preferred method depends on what the source provides, how often observations change and how reliably we can recover their dependencies.

## What we actually tried

| Decision | Result from this checkpoint | Implication |
|---|---|---|
| **Which source wins when reports disagree?** | On 2,560 held-out flight-gate questions with the two carrier feeds removed, choosing the historically most reliable available publisher per field gave 2,444 correct answers. Plurality gave 2,221. On the 2,436 both answered, the counts were 2,329 and 2,221. [Flight adjudication](adjudication.md) | Include direct authority lookup and a simple field-specific reliability policy before fitting a complex fusion model. Airline sources also supplied the reference labels, which limits the conclusion. |
| **Can a classifier authorize an overwrite?** | On 1,143 RefNLI pairs, a quantized classifier flagged 415 at a contradiction score of at least 0.99. Only 51 were labeled contradictions. [Classifier experiment](conflict-classifier.md) | Test the model for proposing cases to inspect. A high score alone gives poor evidence for retiring a fact on this distribution. |
| **Can the writer even find the earlier conflicting evidence?** | Across 478 labeled pairs in MemConflict, whole-session lexical retrieval found 115 earlier sessions in its top five. Only 16 targets were still available inside an eight-session window. [Retrieval experiment](retrieval.md) | Long-range lookup and reliable subject/property mapping deserve as much attention as the conflict classifier. Gold field annotations are an upper-bound diagnostic, unavailable to a generic prose writer. |
| **Does adding embeddings improve that search?** | On four evaluation personas and 84 links, equal-budget dense retrieval found 20 targets in the top five, against 17 for lexical search and 18 for fusion. At ten candidates lexical search found 38, against 34 for dense search. [Matched dense retrieval experiment](dense-retrieval.md) | The ranking changes with candidate budget. Compare representations, chunking and retrieval quality before buying infrastructure for approximate vector search. |
| **How should version history be stored?** | At 1,048,576 synthetic versions, warm historical point reads took 23.2 µs median with a slot index and 13.7 µs with a covering index. [Storage experiment](storage.md) | An existing indexed database is a credible first implementation. Measure long histories per subject, durable writes and concurrent load before designing a custom engine. |
| **When is it safe to reuse a previous decision?** | With complete dependency records, lazy repair consumed 13,992 source reads for 16,000 queries, compared with 48,000 for rereading. At 20% missing dependencies, it returned 501 incorrect decisions and 1,038 answers with stale evidence. These categories can overlap. [Cache experiment](repair.md) | Use exact invalidation when the application captures the reads. Where dependency discovery is uncertain, compare broader version checks with direct rereading. |

## Solution families and when to try them

| Family | Suitable condition | Deciding test |
|---|---|---|
| Direct reread or full-context reader | A short authoritative source is accessible, or reuse is low. | Compare authorized accuracy, read latency and total cost, including the cost of obtaining or rereading the source. |
| Typed ledger in SQL or a bitemporal database | Keys, context and effective dates are known or can be validated. | Require identical current and historical decisions after retries, late evidence and backdated corrections. [Storage choices](storage.md) |
| Graph or incremental relational views | Repeated questions depend on several claims, some with alternative proofs. | Remove one source, retain independent support, and measure missed and unnecessary invalidations. [Repair alternatives](repair.md) |
| Rules, consistent-query answering or source fusion | The domain supplies observable authority, allowable exceptions or single-value constraints. | Evaluate both resolved disputes and conclusions that remain true across all admissible alternatives. [Write-side alternatives](adjudication.md) |
| Text retrieval, learned reranking and a selective LLM | Reports are unstructured, use different terminology, or contain incomplete identity information. | Compare candidate recall first. With the same evidence, compare the resulting action, target, evidence span and state. Count inference and human review. [Classifier test](conflict-classifier.md) · [Text retrieval test](retrieval.md) |
| Native vector search or a specialized temporal index | Profiling shows eligible-set search or deep history lookup dominates cost after ordinary indexes have been tuned. | Compare exact search over the eligible subset, filtered approximate search and a rebuildable custom index at the same evidence recall, visibility lag and durability. [Scale protocol](scale-protocol.md) |

A logical memory graph can be stored using relational tables for claims, support sets and typed edges. A physical graph database, vector index or cache can be added independently if it wins its own workload comparison. Store source access rules and decision versions at the canonical layer. This lets a reader inspect history and permits a failed search or cache projection to be rebuilt.

## What to build and measure later

1. **Establish a reference outcome.** Replay real, labeled histories through direct source reads and a keyed temporal ledger. Include ambiguous updates, valid coexistence, unsupported conclusions and evidence a given user cannot access. Check which of the six original requirements each fixture exercises. [Original acceptance criteria](../problem-and-outcomes.md)
2. **Add one mechanism at a time.** Measure the gain from entity resolution, source selection, learned adjudication and cache repair individually. Preserve the same source stream, model budget and decision policy whenever they are outside the change under test.
3. **Test an entire agent task at matched quality.** Vary reads per write, history depth, tenant skew and evidence retention. Publish the ranges in which memory saves total cost or helps a decision, including ranges where consulting the source still wins. [Scale protocol and release criteria](scale-protocol.md)

## Reproducing the checkpoint

Each of the six experimental chapters embeds its executable Python and identifies inputs, model or dataset revisions where applicable, and what was measured. The storage and repair experiments generate their own workloads and use the Python standard library. Flight adjudication and lexical retrieval use public files. The classifier and dense experiments additionally use local CPU inference. For a chapter with one Python fence, the following command extracts it from the repository root. The retrieval chapters give the extra arguments and model-download commands they require.

```sh
sed -n '/^```python$/,/^```$/p' docs/research/solutions/storage.md | sed '1d;$d' > /tmp/memorymesh-storage.py
python3 /tmp/memorymesh-storage.py
```

The evidence includes historical public records, human-annotated text, generated public conversations and controlled synthetic state changes. Each answers a different question. The million-row result is a local storage measurement. The compute comparison for caching counts source reads. Production GPU savings, cross-tenant safety, concurrent service latency and end-to-end accuracy need the integrated tests described in the scale protocol.
