# Can a small language model decide that two statements conflict?

[Solution studies](README.md) · Local public-data experiment · 5 December 2026

**Use this classifier as a candidate for triage. Giving it authority to overwrite a memory on score alone would be a poor choice on this benchmark.** Even at a reported contradiction score of 0.99, only 51 of its 415 flags matched a human-labeled contradiction. Many pairs discussed different subjects or settings.

## Local results on independently annotated text

RefNLI contains pairs of a retrieved passage and a claim. Human annotators distinguish contradiction, entailment, neutral and ambiguous reference. We ran the published quantized DistilBERT MNLI classifier on all 1,143 released pairs in the original order. Its task here was binary: flag pairs with an explicit gold contradiction. We counted all 135 ambiguous pairs as ineligible for an automatic contradiction decision and also broke out how frequently the model flagged them. This is a different model and scoring population from the RefNLI paper's three-class table. [RefNLI paper](https://aclanthology.org/2025.findings-naacl.450/) · [Authors' dataset and label definitions](https://github.com/refnli-authors/refnli/blob/11df7d1779175dc67b2f1eca6e34d7b9a1dd041b/README.md) · [Original checkpoint](https://huggingface.co/typeform/distilbert-base-uncased-mnli) · [ONNX export](https://huggingface.co/Xenova/distilbert-base-uncased-mnli/tree/fddd480db7392a87114a6813c6acb5ede13ff4ee)

| Rule for sending a pair to review | Flagged | Gold contradictions caught (of 66) | Other pairs flagged | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Review everything | 1,143 | 66 | 1,077 | 5.8% | 100% |
| Contradiction is the highest-scoring class | 587 | 57 | 530 | 9.7% | 86.4% |
| Contradiction score ≥0.90 | 515 | 54 | 461 | 10.5% | 81.8% |
| Contradiction score ≥0.99 | 415 | 51 | 364 | 12.3% | 77.3% |

At 0.99 the other flags comprised **315 neutral, 48 ambiguous and one entailed pair**. Treating model scores as calibrated probabilities of a justified overwrite would therefore misrepresent this evidence. The estimated 95% intervals at this threshold were 8.8–15.9% for precision and 64.2–89.6% for recall, resampling the 155 distinct hypotheses with replacement 2,000 times. A single CPU run took 38.23 seconds for tokenization and inference after session loading. This measures a batch job on one machine, not an API latency distribution.

**What to test next.** Place the model behind an identity, scope and time check. Compare classifier-only, rules-only, rules plus classifier, and an LLM asked to select an action and cite a span. Include true changes and same-time disputes as separate classes. Measure false supersessions, required-review volume and missed conflicts per 1,000 writes. The RefNLI labels tell us whether text contradicts text. They cannot determine which source has authority, when a fact took effect, or whether an agent should accept it. The local result concerns this checkpoint, release and class mix. We did not fit thresholds on these examples.

## Reproduction

The script uses the authors' pinned data and a pinned quantized ONNX model. It downloads four public files into the working directory. Run it in a fresh directory. The run used Python 3.14.8, NumPy 2.4.4, ONNX Runtime 1.32.0 and tokenizers 0.22.2, CPU only. Install those package versions in an isolated environment. Dataset SHA-256 was `1132f9923f0199baccc0ccd4dd4d1ad702c40de650cee96d4f83d07ed6e678a1`, model SHA-256 was `5b7e374d8d1e44149fafa498efe80166f740914b3e53bcfa6115fb3ecaca0945`. The tokenizer reads sentence pairs in premise–hypothesis order. The decision threshold is fixed, and every published pair is evaluated.

```python
import collections
import hashlib
import json
import os
from pathlib import Path
import random
import time
import urllib.request

os.environ["TOKENIZERS_PARALLELISM"] = "false"
import numpy as np
import onnxruntime as ort
import tokenizers

model = "https://huggingface.co/Xenova/distilbert-base-uncased-mnli/resolve/fddd480db7392a87114a6813c6acb5ede13ff4ee/"
data = "https://raw.githubusercontent.com/refnli-authors/refnli/11df7d1779175dc67b2f1eca6e34d7b9a1dd041b/refnli.jsonl"
files = {"model.onnx": model + "onnx/model_quantized.onnx", "config.json": model + "config.json",
         "tokenizer.json": model + "tokenizer.json", "refnli.jsonl": data}
for name, url in files.items():
    if not Path(name).exists():
        urllib.request.urlretrieve(url, name)
    print(name, hashlib.sha256(Path(name).read_bytes()).hexdigest())

rows = [json.loads(line) for line in Path("refnli.jsonl").read_text().splitlines()]
print("versions", np.__version__, ort.__version__, tokenizers.__version__)
print("labels", collections.Counter(r["label"] for r in rows))
tok = tokenizers.Tokenizer.from_file("tokenizer.json")
tok.enable_truncation(max_length=512)
tok.enable_padding(pad_id=0, pad_token="[PAD]")
cfg = ort.SessionOptions()
cfg.intra_op_num_threads = 2
cfg.inter_op_num_threads = 1
session = ort.InferenceSession("model.onnx", sess_options=cfg, providers=["CPUExecutionProvider"])
contradiction = json.loads(Path("config.json").read_text())["label2id"]["CONTRADICTION"]
prob, predicted = [], []
start = time.perf_counter()
for offset in range(0, len(rows), 8):
    pairs = [(r["premise"], r["hypothesis"]) for r in rows[offset:offset+8]]
    tokens = tok.encode_batch(pairs)
    inputs = {"input_ids": np.array([t.ids for t in tokens], dtype=np.int64),
              "attention_mask": np.array([t.attention_mask for t in tokens], dtype=np.int64)}
    logits = session.run(None, inputs)[0]
    weights = np.exp(logits - logits.max(axis=1, keepdims=True))
    prob.extend((weights[:, contradiction] / weights.sum(axis=1)).tolist())
    predicted.extend((logits.argmax(axis=1) == contradiction).tolist())
print("inference seconds", round(time.perf_counter()-start, 2))
truth = np.array([r["label"].lower() == "contradiction" for r in rows])
groups = collections.defaultdict(list)
for i, row in enumerate(rows):
    groups[row["hypothesis"]].append(i)
print("distinct hypotheses", len(groups))
for name, flags in {"review all": np.ones(len(rows), dtype=bool),
                    "highest class": np.array(predicted), "score >= .90": np.array(prob) >= .90,
                    "score >= .99": np.array(prob) >= .99}.items():
    per_group = np.array([(int(flags[ix].sum()), int(truth[ix].sum()),
                           int((flags[ix] & truth[ix]).sum())) for ix in groups.values()])
    flagged, gold, hits = per_group.sum(axis=0)
    breakdown = collections.Counter(row["label"] for row, flag in zip(rows,flags) if flag)
    rng = random.Random(31)
    estimates = []
    for _ in range(2000):
        f, g, h = per_group[rng.choices(range(len(groups)), k=len(groups))].sum(axis=0)
        if f and g:
            estimates.append((h / f, h / g))
    ci = np.quantile(estimates, [.025,.975],axis=0) if estimates else []
    print(name, "flag/gold/hits", flagged, gold, hits, breakdown,
          "group bootstrap precision,recall bounds", np.round(ci,3))
```
