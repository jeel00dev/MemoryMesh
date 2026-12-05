# Why not find and update facts by vector similarity?

[Research index](../../README.md) · Vector matching check · 5 December 2026 · code at checkpoint 0.4

**The proposal.** Store each fact as an embedding. When a new fact arrives, search the vector index for its nearest neighbours, decide which stored fact it updates, and save it as that fact's newest version, keeping the previous one as history. Mem0 works this way, with a language model choosing add, update, delete or no-op among the neighbours ([systems](systems.md#mem0)).

**The result.** MemoryMesh already does the versioning part: a belief is never overwritten; its `known` range is closed and a new version is added. The other two parts fail on our data:

- Similarity does not find the fact being updated.
- "Newest version wins" gives wrong answers even when the right fact is found.

Vectors are useful for proposing candidates. They should not decide which fact a statement is about, or what is true.

## 1. Does the nearest stored fact identify the fact being updated?

`backend/bench/vector_identity.py` sets up the following:

- **Stored memory:** 600 facts, one sentence each, for 60 servers × 2 environments × 5 attributes. Example: "Inventory: production on db-05 runs PostgreSQL version 15."
- **Updates:** 400 new statements about stored facts, with a new value and different wording (receipts, chat, probes, change records).
- **New servers:** 150 statements about 18 servers that are not in memory. The correct action is to store them as new facts.

Search is exact cosine over all stored facts. That is the best case for any approximate (ANN) index. Two widely used embedding models ran locally on the CPU.

| | all-MiniLM-L6-v2 (384 dims) | bge-base-en-v1.5 (768 dims) |
|---|---:|---:|
| **A1, whole sentence:** nearest stored fact is the right one | 53/400 | 68/400 |
| A1: right fact among the 5 nearest | 186/400 | 234/400 |
| A1: a wrong fact at least as similar as the right one | 347/400 | 332/400 |
| A1: median similarity of the right fact | 0.693 | 0.810 |
| A1: median similarity of the nearest fact to a server that is not in memory | 0.751 | 0.836 |
| A1: best threshold, cases handled correctly (updates applied to the right fact plus new facts kept new) | 157/550 at 0.83 | 162/550 at 0.88 |
| **A2, server already resolved:** search only its 10 facts | 282/400 | 270/400 |
| **A3, embed only server, environment and attribute (no value)** | 132/400 | 161/400 |
| A3: best threshold, cases handled correctly | 226/550 at 0.93 | 230/550 at 0.94 |
| Time to embed one text on this CPU | 3.6 ms | 20 ms |

Why it fails:

- **An update differs from its stored fact exactly in the value, and other servers often already have the new value.** "pay-api-04 production … 3.12" sits closer to "pay-api-05 production … 3.12" than to "pay-api-04 production … 3.10". The commonest wrong match was another server with the same environment and attribute: 317 of 347 misses with MiniLM and 288 of 332 with bge-base.
- **No threshold separates "same fact" from "different fact".** A statement about a server that is not in memory looked more similar to some stored fact than an update looked to its own fact. Any threshold loose enough to apply updates also merges new servers into old ones. The best threshold handled under 30% of cases correctly.
- **Resolving the server first does not fix it.** In A2, 30% of updates still landed on the wrong environment or attribute.
- **Dropping the value does not fix it.** In A3, 60–67% still matched the wrong fact, because what remains to compare is mostly host names that differ by a digit.
- **An approximate index can only do worse.** It can only lose candidates that this exact search finds.

## 2. With perfect matching, does "newest version wins" answer correctly?

`backend/bench/newest_wins.py` gives the baseline every advantage:

- hand-written claims, so extraction is perfect;
- exact keys, so matching is perfect;
- plans and hypotheticals recognised;
- versions carrying their effective dates;
- derived facts computed at read time from its own answers.

Both systems answered the 24 questions of the five scenarios.

| | Correct answers |
|---|---:|
| MemoryMesh | 24/24 |
| Newest version wins, with perfect matching | 15/24 |

The nine wrong answers:

| Cause | Questions |
|---|---|
| A correction (amendment) moved a date, but the older version stays in force for that date | Server A Q3, and the wheel tag derived from it (Q5-history) |
| A withdrawn receipt stays in force | Withdrawal `after-retraction`, and the wheel tag derived from it (`build-repaired`) |
| A correction arrived before the receipt it corrects, so the stale receipt is newest | Withdrawal `after-amendment` |
| Two equally trusted probes disagree, and the later one silently wins | Server A Q7, authority `dispute` |
| No environment was given; it answers anyway instead of asking which one | Server A Q8, context `no-env` |

The scored questions do not show source authority, so two further questions illustrate it. For server B production on 5 March 16:00 and on 6 March 09:30, MemoryMesh answers 3.12 both times, from the inventory scan and the probes. Newest-wins answers 3.11 the first time, taken from a chat message ("pretty sure server B prod went back to 3.11"). The second time it answers 3.10, taken from a wiki page last edited in 2025.

## 3. Cost

- **Embedding:** 3.6–20 ms of CPU per fact, plus 1.5–3 KB of vector per fact before index overhead.
- **Keyed lookup:** an index probe of 0.5–0.8 ms including the network round trip ([architecture §7](../architecture.md#7-scale)), with no model.
- **Mem0's design:** it adds a language-model call to choose among the neighbours, which takes 13–15 s per fact on this machine with the local 4B model.

## 4. What the research shows

- Zhou et al. compared 11 memory systems in June 2026 ([efficiency review](efficiency-review.md)). On LongMemEval knowledge updates, Mem0 scored 15.6, below plain long context (20.0) and below Zep (44.4), which keys facts in a temporal graph. The study recommends making revisability part of the representation, so that later facts bind to the same entity or event, and using timestamped validity. Both are keys, not similarity.
- Codex's checkpoint 0.2 study tested a small encoder on prose conversations. It ranked the earlier conflicting session among the top five for only 20 of 84 pairs ([dense retrieval](solutions/dense-retrieval.md)).

## 5. Where vectors help

Use vectors to propose candidates where an exact key is not available. Keys and rules still decide.

- Resolve unknown names ("the payments box" → pay-api-04), alongside aliases and fuzzy matching.
- Map unfamiliar wording to an attribute ("py runtime", "interpreter").
- Search the raw evidence and answer free-text questions ("what changed on the payments servers last week?").
- Find older prose that may conflict with a new message when no key can be extracted.

pgvector is already in the project's Docker image. Every candidate passes through key resolution and the decision rules. A wrong neighbour then costs a clarifying question or a missed candidate, never a silently overwritten fact.

## Limitations

- The statements are synthetic and templated: one random seed, two models, exact search only.
- Real messages are messier (abbreviations, pronouns, several facts per message), which makes matching harder for every method, including ours. MemoryMesh relies on its extractor for keys from free text. On the held-out set it found the key for 13 of 14 facts in the clean run ([architecture §8](../architecture.md#8-the-language-model-at-the-edges-checkpoint-04)).
- The two experiments are not a benchmark of Mem0 itself. They test the two mechanisms the proposal relies on.

## Reproduce

```sh
cd backend
uv run python bench/newest_wins.py
uv run --with fastembed python bench/vector_identity.py --cache /tmp/fastembed   # downloads two models, about 0.3 GB
```

[Research index](../../README.md)
