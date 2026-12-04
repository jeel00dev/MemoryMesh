# Finding the earlier evidence for an incoming update

[Solution research index](README.md)

**Question.** An incoming conversation contains an incompatible statement or a new context-specific preference. Can a retrieval method find the *earlier* session that the memory writer needs to examine? Missing that evidence can make a correct contradiction classifier ineffective. The comparison below starts from raw released conversations. It also measures how much prior evidence is recoverable if a source already supplies the relevant structured field.

## Public evidence and controls

MemConflict provides generated multi-session histories with deliberately conflicting facts, conditional preferences and distractors. The expanded public release at commit `ec51d5d36e87f7665d1337f3a88cbde95fc2a964` contains 30 personas. We scored the last 24 in file order, reserving the first six outside the score. This is a local write-time retrieval task derived from the release. The original paper evaluates additional tasks, memory systems and answer quality using a different protocol. [Pinned authors' release](https://github.com/TaoZhen1110/MemConflict/tree/ec51d5d36e87f7665d1337f3a88cbde95fc2a964) · [MemConflict, benchmark construction and official metrics](https://arxiv.org/html/2605.20926v1)

For each persona, sessions arrive in the published order. When a labeled second event (Point B) arrives, search earlier sessions for the matching first event (Point A). A static pair contains a disagreement about one stable property. A conditional pair contains different conditions or values for a preference, which may legitimately coexist. The returned unit is a complete session. Finding both sessions is a prerequisite for downstream inspection. The hit metric measures whether the designated earlier session appears among the first *k* candidates. Each labeled pair contributes once, even when a single incoming session carries several pairs.

| Candidate method | Information available at retrieval time |
|---|---|
| Recent sessions | Return the latest *k* sessions for that persona. |
| Whole-session BM25 | Use only the incoming user's utterances. Pick up to 20 overlapping words weighted by query frequency and inverse document frequency, then rank historical user text with BM25. The Python implementation uses positive IDF and the documented Lucene default parameters. It rebuilds statistics over the eligible prefix. [Lucene BM25](https://lucene.apache.org/core/9_12_1/core/org/apache/lucene/search/similarities/BM25Similarity.html) |
| Fused BM25 views | Also query each consecutive block of five user utterances and combine its ranks with the whole-session ranks using reciprocal rank fusion with constant 60. This tests whether breaking a long, multi-topic update into smaller queries improves recall enough to justify its cost. [Cormack, Clarke and Büttcher, SIGIR 2009](https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf) |
| Annotated-field diagnostic | For the incoming event, use the dataset-supplied field path or preference type and look up earlier sessions carrying the same field. Order matches by recency. This comparator receives privileged structured annotations, as a source integration might supply from a typed change log. It quantifies the value of reliable metadata under the benchmark's labeling scheme. Deploying it on prose requires extracting or resolving the field and measuring the errors introduced. |

The three text/recency methods receive no profile, session outline, questions, answers, attributes, event labels or conflict IDs. The field diagnostic receives field annotations for lookup. Every method is scoped to the known persona. Conflict IDs match first and second events only in the scorer. Labels select the evaluation arrivals. A running service would also need to detect relevant events and reject unrelated sessions itself. Every lookup uses only the earlier prefix. No index includes future dialogue.

## Measured retrieval results

The 24 evaluated personas contributed 1,265 sessions, 408 scored arrivals and 478 labeled pairs. Each arrival had 6–52 earlier same-persona sessions. The table shows the number of labeled earlier sessions retrieved from the full eligible history. A returned session may mention many unrelated facts.

| Full-history strategy | Static @1 / @5 / @10, of 288 | Conditional @1 / @5 / @10, of 190 | Both types @5 |
|---|---:|---:|---:|
| Most recent | 0 / 0 / 11 | 0 / 2 / 20 | 2 / 478 (0.4%) |
| Whole-session BM25 | 9 / 60 / 109 | 13 / 55 / 97 | 115 / 478 (24.1%) |
| BM25 with rank fusion | 12 / 55 / 116 | 8 / 56 / 94 | 111 / 478 (23.2%) |
| Annotated field, newest first | 87 / 288 / 288 | 189 / 190 / 190 | 478 / 478 (100%) |

At five candidates, fusion changed the aggregate hit rate by **−0.84 percentage points** relative to whole-session BM25. A paired percentile bootstrap resampling 24 entire personas 2,000 times gives an interval of −3.17 to +1.48 points. More query views did extra work without a clear gain here. The privileged-field result comes partly from the construction of the data. A shared field defines the annotated pair and only a few competing sessions carry that field. Even with privileged fields, choosing only the newest match missed **201 of 288** earlier static sources.

| History searched | Earlier targets still in range | BM25 @5 | Fusion @5 | Annotated field @5 |
|---|---:|---:|---:|---:|
| Last 8 sessions | 16 / 478 | 11 | 11 | 16 |
| Last 24 sessions | 206 / 478 | 67 | 60 | 206 |
| All earlier sessions | 478 / 478 | 115 | 111 | 478 |

At an eight-session retention horizon, **all 288 static targets were already outside the window**. Re-ranking those eight sessions cannot recover them. Treat this as evidence about deliberately separated conflicts in this benchmark. Product retention horizons need empirical gap distributions and an explicit policy for evidence that may no longer be retained.

Three sequential runs on Linux x86-64, Python 3.14.8, AMD Ryzen 5 4600H reproduced all hit counts. Across the three runs, median full-history rank time was 2.18–2.25 ms for single-view BM25 and 3.61–3.66 ms for fusion. The corresponding p95 ranges were 3.14–3.25 and 5.04–5.17 ms across 408 distinct arrivals per run. These are timings of single-process scoring on pre-tokenized sessions, including local IDF calculation. Tokenization, durable storage, model inference and concurrent requests fall outside the timing.

## What to implement and test next

1. **Give authoritative structured feeds a field-based search path.** Store tenant, subject ID, property, qualifiers, source ID and both clocks. Fetch several historical matches and applicable exceptions before comparing an update with existing state. The diagnostic demonstrates what known property tags buy on this dataset. Test the same algorithm with missing, wrong and ambiguous field tags, especially when several entities share a property.
2. **For free text, rank individual claims and evidence spans as well as sessions.** A whole session can contain 40 or more user utterances about different subjects. Pooling all of them can bury a short correction. Compare a typed claim extractor plus index against lexical, dense and combined retrieval at equal candidate and token budgets. Score both the earlier session and the specific supporting span, alongside false conflict alarms on ordinary arrivals.
3. **Keep long-range evidence discoverable when policy allows.** A compact property-and-time index can refer back to older permitted source records. Measure its retrieval coverage, rebuild time after deletion, and maintenance cost. Compare this route with re-reading the authoritative source, where available.
4. **Repeat under increasing history and tenant load.** This experiment exercises a maximum of 52 candidate sessions per arrival and uses exhaustive BM25 scoring. A production choice requires testing an inverted index, an exact vector baseline and approximate index variants at matched recall with realistic entity skew and filter selectivity. Report ingest, repair, query and storage cost separately. Generated personas, labeled arrivals and session-level evidence leave enterprise performance and correctness open.

A smaller matched-input experiment tests whether a learned sentence embedding improves these ranks. [Dense retrieval comparison](dense-retrieval.md)

## Reproduce the experiment

Run with Python 3.10 or later. The commands fetch the pinned public benchmark artifact and extract the following Python block directly from this Markdown file, starting in the repository root. The program checks the downloaded file's SHA-256 digest. All scoring runs locally without a model service.

```sh
curl -fL --retry 2 https://raw.githubusercontent.com/TaoZhen1110/MemConflict/ec51d5d36e87f7665d1337f3a88cbde95fc2a964/Data/Step4_4.jsonl -o /tmp/memconflict-release.jsonl
sed -n '/^```python$/,/^```$/p' docs/research/solutions/retrieval.md | sed '1d;$d' > /tmp/memconflict-rank.py
python3 /tmp/memconflict-rank.py /tmp/memconflict-release.jsonl
```

```python
import collections
import hashlib
import heapq
import json
import math
import platform
import random
import re
import statistics
import sys
import time
from pathlib import Path

HASH = "8ef9ec8589eccb86f63ab3a819a9180217405351a8d5846866721ea74babe092"
KINDS = {"static": "Static_Conflict_Information",
         "conditional": "Conditional_Conflict_Information"}
TOKEN = re.compile(r"[a-z]+")
STOP = set("a an and are as at be but by for from i in is it my of on or that the to was with you".split())


def utterances(session):
    return [collections.Counter(w for w in TOKEN.findall(m["content"].lower()) if w not in STOP)
            for pair in session["Session_Dialogue"].values()
            for m in pair if m.get("role") == "user"]


def topic(kind, point):
    if kind == "static":
        return kind, point.get("Target_Field_Path")
    return kind, point.get("Preference_Type", point.get("Preference_Key"))


def rank_views(docs, utter):
    """BM25 with positive IDF, k1=1.2 and b=.75. Ties favor recency."""
    start = time.perf_counter()
    df = collections.Counter(w for doc in docs for w in doc)
    size = len(docs)
    idf = {w: math.log1p((size - n + .5) / (n + .5)) for w, n in df.items()}
    lengths = [doc.total() for doc in docs]
    avg = sum(lengths) / size
    norms = [1.2 * (.25 + .75 * n / avg) for n in lengths]

    def rank(parts):
        q = collections.Counter()
        for part in parts:
            q.update(part)
        terms = heapq.nlargest(20, (w for w in q if w in idf), key=lambda w: q[w]*idf[w])
        scores = [sum(idf[w]*2.2*doc[w]/(doc[w]+norm) for w in terms if w in doc)
                  for doc, norm in zip(docs, norms)]
        return sorted((i for i in range(size) if scores[i]), key=lambda i: (scores[i], i), reverse=True)

    whole = rank(utter)
    single_time = time.perf_counter()-start
    fused = collections.Counter()
    views = [whole] + [rank(utter[j:j+5]) for j in range(0, len(utter), 5)]
    for view in views:
        for pos, idx in enumerate(view, 1):
            fused[idx] += 1 / (60 + pos)
    pooled = sorted(fused, key=lambda i: (fused[i], i), reverse=True)
    return whole, pooled, single_time, time.perf_counter()-start


def evaluate(personas):
    hits, counts = collections.Counter(), collections.Counter()
    paired = collections.defaultdict(list)
    times = collections.defaultdict(list)
    prior_counts = []
    for person, record in enumerate(personas):
        history, tags, evidence = [], [], {}
        for now, session in enumerate(record["Full_Session_Chain"]):
            texts = utterances(session)
            gold, fields = [], set()
            for kind, field in KINDS.items():
                for point in session.get(field, []):
                    lookup = topic(kind, point)
                    fields.add(lookup)
                    key = kind, point["Conflict_ID"]
                    if point["Role"] == "Point_B":
                        assert evidence[key] < now
                        gold.append((kind, evidence[key], lookup))
                    if point["Role"] == "Point_A":
                        assert key not in evidence
                        evidence[key] = now
            if gold:
                prior_counts.append(now)
                for cap in (8, 24, 1000):
                    docs = history[-cap:]
                    first = now-len(docs)
                    whole, fused, t1, t2 = rank_views(docs, texts)
                    times[cap, "whole"].append(1000*t1)
                    times[cap, "fused"].append(1000*t2)
                    recent = list(reversed(range(len(docs))))
                    for kind, target, lookup in gold:
                        counts[kind, cap] += 1
                        keyed = [i for i in recent if lookup in tags[first+i]]
                        for strategy, order in (("recent", recent), ("whole", whole),
                                                ("fused", fused), ("tagged", keyed)):
                            for k in (1, 5, 10):
                                hit = (target-first) in order[:k]
                                hits[kind, cap, strategy, k] += hit
                                if cap == 1000 and k == 5 and strategy in ("fused","whole"):
                                    paired[person, strategy].append(hit)
            full = collections.Counter()
            for t in texts:
                full.update(t)
            history.append(full)
            tags.append(fields)
    print("eligible arrivals and prior-history range", len(prior_counts), min(prior_counts), max(prior_counts))
    for cap in (8, 24, 1000):
        for kind in KINDS:
            print("cap,type,n",cap,kind,counts[kind,cap],
                  {s:[hits[kind,cap,s,k] for k in (1,5,10)] for s in ("recent","whole","fused","tagged")})
        for s in ("whole","fused"):
            ordered = sorted(times[cap,s])
            print("query ms: cap,strategy,n,p50,p95",cap,s,len(ordered),
                  round(statistics.median(ordered),2),round(ordered[math.ceil(.95*len(ordered))-1],2))
    rng = random.Random(513)
    diffs = [sum(paired[i,"fused"])-sum(paired[i,"whole"]) for i in range(len(personas))]
    sizes = [len(paired[i,"whole"]) for i in range(len(personas))]
    draws = []
    for _ in range(2000):
        sample = rng.choices(range(len(sizes)), k=len(sizes))
        draws.append(100 * sum(diffs[i] for i in sample) / sum(sizes[i] for i in sample))
    print("fused minus whole @5, points and percentile interval",
          round(100*sum(diffs)/sum(sizes),2), [round(sorted(draws)[i],2) for i in (49,1949)])


if __name__ == "__main__":
    data = Path(sys.argv[1]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == HASH
    rows = [json.loads(line) for line in data.splitlines()]
    print("python",platform.python_version(),"system",platform.system(),"machine",platform.machine())
    evaluate(rows[6:])
```
