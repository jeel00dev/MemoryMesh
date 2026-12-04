# How to adjudicate a memory update

[Solution studies](README.md)

When sources disagree, ask whether they describe the same entity, property, context and time. Then ask what the evidence permits the agent to conclude. A pair of records can establish two coexisting facts, a correction, a change, or an unresolved dispute. This chapter compares four ways to make that decision. A local experiment using public flight records demonstrates when a simple choice of source beats counting votes.

## Four write-side approaches worth testing

| Approach | Why it might work | How to build and falsify it |
|---|---|---|
| **Versioned rules on typed observations** | SQL or Datalog can express the effective interval, predicate cardinality, precedence of a specific exception and provenance of an inference. Soufflé can return a minimum-height proof tree for a derived tuple. [Soufflé provenance](https://souffle-lang.github.io/provenance) | Start with domain-owned rules and store the rule version and evidence IDs per decision. Test unknown dates, missing scope, two simultaneous valid values, and a conclusion with two independent proofs. A single displayed proof may omit support that still applies after a correction. |
| **Consistent answers across unresolved alternatives** | Two manifests disagree on a parcel's distribution center. If both centers serve the same zone, the agent can still answer the zone question. CAvSAT computes which answers survive every admissible minimal repair under explicit constraints. Some combinations of constraints and queries are computationally intractable. [Dixit and Kolaitis, SAT 2019](https://arxiv.org/abs/1905.02828) · [SIGMOD system demonstration](https://research.ibm.com/publications/cavsat-answering-aggregation-queries-over-inconsistent-databases-via-sat-solving) | First apply the requested historical cutoff and current access policy. Use exhaustive enumeration as an oracle on tiny key-conflict components. Compare a bounded solver with always-deferring and forced winner selection. Count certain answers recovered, false commitments, timeouts and p95 latency as components grow. A timeout needs its own outcome. |
| **Source selection and probabilistic fusion** | DART estimates domain-specific source expertise and allows several correct values. Its domain-filtered variant obtained F1 of 0.9041 for book authors and 0.9518 for movie directors under the paper's category/genre settings. HoloClean integrates constraints and statistical signals. Its Flights cell-repair precision and recall were 0.887 and 0.669. [DART, PVLDB 2018, Table 6](https://www.vldb.org/pvldb/vol11/p635-lin.pdf) · [HoloClean, PVLDB 2017, Table 2](https://www.vldb.org/pvldb/vol10/p1190-rekatsinas.pdf) | Compare direct authority, plurality, source-by-field reliability and duplicate-origin handling before fitting a richer model. Test missing authority, a source that changes quality, rare exceptions and known copies. A score trained on agreement with an authority measures that agreement. |
| **Rule and model cascade** | LatticeMind used symbolic checks and an LLM for flagged cases, scoring 96.5% on 200 sampled ConflictBank credibility cases against a strongest baseline of 52.5%. The study assumes a winning claim and uses a single backbone. RefNLI shows that retrieved passages about different situations can trigger false contradiction predictions. [LatticeMind, EMNLP 2026](https://aclanthology.org/2026.emnlp-main.1564/) · [RefNLI, Findings of NAACL 2025](https://aclanthology.org/2025.findings-naacl.450/) | Use a small pair classifier or an LLM to propose a typed action, target and evidence span. Check authority, applicability and the current source version before committing. Compare rules only, classifier only, always-LLM and escalating cases selected on a separate calibration split. Count missed conflicts at the gate, false overwrites after escalation, model tokens and clarification requests. |

For each candidate, first give every resolver the same relevant evidence. Then re-enable candidate retrieval and score the entire pipeline. Label the incoming claim, its relationship to existing evidence, the write decision, the expected state after the write and the eventual answer. A system can select the right action while editing the wrong record. Routing by cost has precedent in general classification and question answering, but a wrong durable update imposes a downstream cost on later reads. [MemTact, next-state evaluation](https://arxiv.org/html/2608.03699v6) · [FrugalGPT, TMLR 2024](https://lchen001.github.io/papers/2024_FrugalGPT_TMLR.pdf)

## Local experiment on public flight reports

**Question.** When several publishers report different gates for the same flight, can historical publisher reliability beat a vote? This tests how to choose a supported value after the flight and the property are already identified. A wrong gate measures disagreement with the published label. The release has no timestamp for when an individual gate report was observed, so the trial cannot distinguish disagreement from a genuine gate change during the day.

**Data.** The pinned HoloClean release contains 57,246 report rows. Each row identifies a flight occurrence and publisher. We extracted departure and arrival gates, pooled duplicate reports by publisher, and scored against the released cleaned cells. The original collectors used the corresponding airline websites to establish the reference. This makes carrier lookup an important control and a potential source of overly optimistic claims. Run every learned policy a second time after removing both carrier publishers from training and testing. [Pinned input and labels](https://github.com/HoloClean/holoclean/tree/d4f5929a8e4d92d4f41eb058c04c96cdcb0af767/testdata) · [Original data collectors' description](https://www.lunadong.com/fusionDataSets.htm)

**Protocol.** Accept standalone gate codes matching the regular expression in the script after trimming whitespace and converting case. This excludes blanks, placeholders and many compound terminal descriptions. Discard a publisher's vote if it gives different parseable gates for one flight and field. Use the early dates through December 15, 2011 to estimate weights on 1,915 labeled flight-field cases. Freeze the rule and evaluate the 2,560 later labeled cases across 81 recurring service identifiers. An eligible labeled case stays in the denominator even if no publisher supplies a usable value. The route identifiers can recur across dates. This is a future-date test within the same collection.

| Policy | Computation |
|---|---|
| Direct carrier | Return the carrier's reported gate, or defer if unavailable. |
| Plurality | Each reporting publisher has one vote. Defer on tied highest values. |
| Weighted vote | Weight a publisher's vote by its earlier exact-label agreement for this gate field, with a Beta(1,1) prior. |
| Best source | Use the gate from the available publisher with the highest historical agreement for this field. Equal top weights for different gates yield deferral. |
| One vote per matching history | Group publishers with identical complete observed gate histories on the training dates. Each group shares one vote across the different values its members currently report. A matching history is evidence of redundancy and does not establish copying. |

### Results from the local run

All entries show counts. **Correct** means exact normalized agreement with the released gate. Every column uses the same 2,560 eligible cases. The two rightmost columns use only the 549 held-out cases with more than one distinct usable gate after carrier removal.

| Policy | With carriers answered | With carriers correct | Carriers removed answered | Carriers removed correct | Disputed answered | Disputed correct |
|---|---:|---:|---:|---:|---:|---:|
| Direct carrier | 2,551 | 2,551 | 0 | 0 | 0 | 0 |
| Plurality | 2,479 | 2,335 | 2,436 | 2,221 | 432 | 294 |
| Weighted vote | 2,559 | 2,412 | 2,553 | 2,330 | 549 | 403 |
| Best source | 2,559 | 2,554 | 2,553 | 2,444 | 549 | 517 |
| One vote per matching history | 2,505 | 2,458 | 2,450 | 2,351 | 446 | 424 |

**The strongest comparison changes when the official source is available.** Direct carrier lookup reproduced all 2,551 labels it could answer. The best-source policy found three additional correct answers but made five mistakes. With the two carrier feeds withheld, best-source selection returned 223 more correct answers than plurality, an 8.71 percentage-point gain over all eligible cases. The paired percentile interval from 2,000 bootstrap resamples by flight-service identifier was +4.88 to +13.43 points. On the 2,436 cases where both methods answered, best source got 2,329 right and plurality got 2,221 right.

**Weighting every vote had a different effect.** With carriers withheld, the weighted rule returned 109 more correct answers overall. On the subset where plurality and the weighted rule both answered, each had 2,221 correct. Net gains therefore came from resolving ties. Grouping matching histories also helped, although it can suppress genuinely independent agreeing reports. Unknown publishers and changing upstream feeds remain significant transfer risks.

**Implementation choice.** For a structured predicate with an identifiable governing source, benchmark direct lookup first. If that source becomes unavailable, compare source-by-field selection with a deferral threshold fitted separately from the test set. Test on unseen providers, different time periods and independently adjudicated labels before adopting the result. The remaining publishers might themselves repeat carrier information. This run measures released-label agreement on gates, with a simple parser, repeated routes and correlated calendar days. The bootstrap interval conditions on this collection. It does not estimate an industry-wide effect, temporal validity, calibrated confidence, network latency or compute savings.

## Reproduce the experiment

Use Python 3.10 or later with the standard library. The reference run used Python 3.14.8. Save the following block as `fusion.py` in a scratch directory and run `python fusion.py`. It retrieves two CSVs from one immutable Git revision and validates their SHA-256 digests. For offline replay, pass a directory containing the same named CSVs. Output includes per-field counts, disputed-case counts, joint-answer comparisons and paired intervals. No model or API key is required.

```python
"""Evaluate gate fusion on HoloClean Flights."""
import csv
import hashlib
import io
import random
import re
import sys
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

COMMIT = "d4f5929a8e4d92d4f41eb058c04c96cdcb0af767"
SHA = {"flight.csv": "f563725092c1b964b8429419ab2f84f1d355af2e09b4aab2d985888176020456",
       "flight_clean.csv": "cef9ac09799913e39ffe513691e85d018634b9ea1e53c30882d9df22af95be87"}
FIELDS = ("dept_gate", "arrival_gate")
SPLIT = "2011-12-16"
METHODS = ("plurality", "weighted", "best_source", "family_vote")
GATE = re.compile(r"[A-Z]|[A-Z]*-?[0-9]{1,3}[A-Z]*")


def rows(name):
    if len(sys.argv) > 1:
        data = (Path(sys.argv[1]) / name).read_bytes()
    else:
        url = f"https://raw.githubusercontent.com/HoloClean/holoclean/{COMMIT}/testdata/{name}"
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA[name]:
        raise ValueError(f"Hash differs for {name}")
    return csv.DictReader(io.StringIO(data.decode("utf-8-sig")))


def gate(value):
    value = value.strip().upper()
    return value if GATE.fullmatch(value) else None


def winner(scores):
    if not scores:
        return None
    ranked = scores.most_common(2)
    if len(ranked) == 1 or ranked[0][1] - ranked[1][1] > 1e-10:
        return ranked[0][0]
    return None


def evaluate(claims, gold, omit_airlines):
    counts = defaultdict(Counter)
    histories = defaultdict(list)
    variants = {}
    for key, values in claims.items():
        pairs = {s: next(iter(v)) for s, v in values.items() if len(v) == 1
                 and (not omit_airlines or s not in {"aa", "ua"})}
        variants[key] = pairs
        if key[0][:10] < SPLIT:
            for src, value in sorted(pairs.items()):
                histories[src].append((key, value))
                if key in gold:
                    counts[src, key[1]][value == gold[key]] += 1
    signatures = {s: tuple(sorted(profile)) for s, profile in histories.items()}
    families = {src: min(s for s in signatures if signatures[s] == sig)
                for src, sig in signatures.items()}
    outcomes = defaultdict(list)
    direct = []
    for key, target in sorted(gold.items()):
        flight, field = key
        if flight[:10] < SPLIT:
            continue
        pairs = variants.get(key, {})
        carrier = flight[11:].split("-")[0].lower()
        reported = pairs.get(carrier)
        direct.append((reported is not None, reported == target))
        scores = {m: Counter() for m in METHODS}
        by_family = defaultdict(set)
        for src, value in pairs.items():
            history = counts[src, field]
            weight = (1 + history[True]) / (2 + history.total())
            scores["plurality"][value] += 1
            scores["weighted"][value] += weight
            scores["best_source"][value] = max(scores["best_source"][value], weight)
            by_family[families.get(src, src)].add(value)
        for values in by_family.values():
            for value in values:
                scores["family_vote"][value] += 1 / len(values)
        disputed = len(set(pairs.values())) > 1
        for m in METHODS:
            guess = winner(scores[m])
            outcomes[m].append((flight[11:], field, disputed, guess is not None, guess == target))
    print("without_carriers", omit_airlines, "training publishers/groups", len(histories), len(set(families.values())))
    print("direct carrier eligible/answered/correct", len(direct), sum(r[0] for r in direct), sum(r[1] for r in direct))
    for m in METHODS:
        slices = {"all": outcomes[m], "conflict": [r for r in outcomes[m] if r[2]]}
        for f in FIELDS:
            slices[f] = [r for r in outcomes[m] if r[1] == f]
        for label, subset in slices.items():
            print(m, label, "eligible/answered/correct", len(subset),
                  sum(r[3] for r in subset), sum(r[4] for r in subset))
    for m in METHODS[1:]:
        paired = [(a, b) for a, b in zip(outcomes[m], outcomes["plurality"]) if a[3] and b[3]]
        print(m, "joint answers / ours correct / plurality correct", len(paired),
              sum(a[4] for a, _ in paired), sum(b[4] for _, b in paired))
        groups = defaultdict(list)
        for ours, base in zip(outcomes[m], outcomes["plurality"]):
            groups[ours[0]].append(int(ours[4]) - int(base[4]))
        units = [(sum(diff), len(diff)) for diff in groups.values()]
        rng = random.Random(1234)
        diffs = []
        for _ in range(2000):
            sample = rng.choices(units, k=len(units))
            diffs.append(100 * sum(d for d, _ in sample) / sum(n for _, n in sample))
        diffs.sort()
        print(m, "minus plurality, percentage-point CI", len(units), round(diffs[49], 2), round(diffs[1949], 2))


if __name__ == "__main__":
    claims = defaultdict(lambda: defaultdict(set))
    for row in rows("flight.csv"):
        for field in FIELDS:
            value = gate(row[field])
            if value is not None:
                claims[row["flight"], field][row["src"]].add(value)
    gold = {(r["tid"], r["attribute"]): gate(r["correct_val"]) for r in rows("flight_clean.csv")
            if r["attribute"] in FIELDS and gate(r["correct_val"]) is not None}
    print("labelled train/test", sum(k[0][:10] < SPLIT for k in gold),
          sum(k[0][:10] >= SPLIT for k in gold))
    evaluate(claims, gold, False)
    evaluate(claims, gold, True)
```
