# Dense retrieval on a matched evidence budget

[Solution research index](README.md) · [Public retrieval task and full protocol](retrieval.md)

**Local result.** On the first four evaluation personas from the public write-time retrieval trial, a small sentence encoder retrieved the designated earlier session on **20 of 84** pairs among its first five candidates. BM25 found **17 of 84** with exactly the same source text, while combining the two retrieved **18 of 84**. With ten candidates the lexical method recovered more earlier sessions. These counts support keeping both methods as candidates for a broader trial. With five candidates the dense method beat bounded BM25 on two personas, tied on one and lost on one. Several candidate generators missed most earlier sessions even with ten places available.

## Comparison

The subset and 378-WordPiece cap were chosen before measuring these methods. Positions 7–10 in the pinned MemConflict release yielded 208 sessions, 67 eligible arrivals, 48 static pairs and 36 conditional pairs. Each method searched the full prefix of its own persona. We used only the user text for representations. Gold links and event types belong to the scorer. This is a secondary diagnostic of the public benchmark, with four independent user histories and multiple correlated targets per history. [MemConflict release](https://github.com/TaoZhen1110/MemConflict/tree/ec51d5d36e87f7665d1337f3a88cbde95fc2a964)

Each session contributes up to three windows of 126 content WordPieces from the beginning, middle and end. Both the incoming session and all candidate sessions use the same selection rule. Across these four personas, this retained 78,624 of 261,618 WordPieces (30.1%). The dense method uses the pinned quantized ONNX conversion of all-MiniLM-L6-v2 to embed each window, mean-pools token outputs, normalizes, averages the three vectors and normalizes again. Exact cosine ranking then compares each query to all earlier sessions for the same persona. This isolates encoder behavior from approximate-index recall. A quantized runtime and multi-window pooling are choices specific to this run. [Original encoder and pooling guidance](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) · [Quantized conversion](https://huggingface.co/Xenova/all-MiniLM-L6-v2/tree/751bff37182d3f1213fa05d7196b954e230abad9)

The lexical method decodes the exact same windows and ranks earlier sessions with the positive-IDF BM25 variant from the larger trial. Hybrid retrieval combines bounded lexical and dense ranks by reciprocal rank fusion with constant 60. The last row gives a separate input-budget control with BM25 over all user text. This control shows what the shared truncation policy costs on these histories. [BM25 and fusion implementation](retrieval.md#reproduce-the-experiment)

| Method | Static @1 / @5 / @10, of 48 | Conditional @1 / @5 / @10, of 36 | Combined @5 / @10, of 84 |
|---|---:|---:|---:|
| Bounded lexical | 2 / 8 / 19 | 1 / 9 / 19 | 17 / 38 |
| Exact dense cosine | 3 / 9 / 16 | 3 / 11 / 18 | 20 / 34 |
| Lexical and dense fusion | 2 / 6 / 17 | 2 / 12 / 17 | 18 / 34 |
| Full-text lexical control | 1 / 11 / 21 | 3 / 12 / 25 | 23 / 46 |

The dense path stores one 384-dimensional float32 vector per session (1,536 bytes of vector payload before metadata and index overhead). Across two single-process CPU runs, building both bounded representations took **91.88–92.15 ms median and 94.54–94.93 ms p95** over 208 sessions on an AMD Ryzen 5 4600H. Timing includes tokenizing user text, three CPU encoder calls, pooling, decoding sampled words and building the sparse bag. It excludes model loading, candidate scoring, persistence and service concurrency. A cached vector saves its encoding cost on later reads if its source and model revision still match.

## Decision for the next experiment

A bounded single-vector summary offers a small candidate generator. Here 64 of the 84 target pairs still fell outside its top five. Narrowing the input to the actual incoming assertion, indexing historical passages individually, and retaining more than one vector per session target different possible causes. Compare those changes one at a time. Include a span-level oracle to determine whether the key passage was inside the sampled windows. Run exact vector ranking on the larger split before comparing approximate indexes against it at fixed candidate recall and end-to-end cost. Evidence here covers one small model, four generated personas, one window selection policy and session-level matches.

## Reproduce the dense comparison

Use the dataset and extracted `/tmp/memconflict-rank.py` from the [public retrieval experiment](retrieval.md#reproduce-the-experiment). The commands assume Linux and a compatible Python installation. Model loading uses the ONNX CPU execution provider. The script checks the SHA-256 digests of both model artifacts and the data.

```sh
python3 -m venv /tmp/mesh-dense-env
/tmp/mesh-dense-env/bin/python -m pip install numpy==2.4.4 onnxruntime==1.32.0 tokenizers==0.22.2
curl -fL --retry 2 https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9/onnx/model_quantized.onnx -o /tmp/mesh-mini-model.onnx
curl -fL --retry 2 https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9/tokenizer.json -o /tmp/mesh-mini-tokenizer.json
sed -n '/^```python$/,/^```$/p' docs/research/solutions/dense-retrieval.md | sed '1d;$d' > /tmp/mesh-dense-trial.py
OPENBLAS_NUM_THREADS=1 /tmp/mesh-dense-env/bin/python /tmp/mesh-dense-trial.py /tmp/memconflict-release.jsonl /tmp/mesh-mini-model.onnx /tmp/mesh-mini-tokenizer.json /tmp/memconflict-rank.py
```

```python
import collections
import hashlib
import math
import json
import runpy
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

data, model, vocabulary, lexical = map(Path, sys.argv[1:])
base = runpy.run_path(str(lexical))
for path, expected in [(data, base["HASH"]),
                       (model, "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"),
                       (vocabulary, "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0")]:
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
opt = ort.SessionOptions()
opt.intra_op_num_threads = 1
opt.inter_op_num_threads = 1
encoder = ort.InferenceSession(str(model), opt, providers=["CPUExecutionProvider"])
tokenizer = Tokenizer.from_file(str(vocabulary))
tokenizer.no_padding()
tokenizer.no_truncation()
cls = tokenizer.token_to_id("[CLS]")
sep = tokenizer.token_to_id("[SEP]")


def represent(text):
    ids = tokenizer.encode(text, add_special_tokens=False).ids
    n, width = len(ids), 126
    if n <= width*3:
        spans = [ids[i:i+width] for i in range(0,n,width)]
    else:
        mid = (n-width)//2
        spans = [ids[:width], ids[mid:mid+width], ids[-width:]]
    vectors, bag = [], collections.Counter()
    for span in spans:
        tokens = np.array([[cls,*span,sep]], dtype=np.int64)
        feed = {"input_ids":tokens, "attention_mask":np.ones_like(tokens),
                "token_type_ids":np.zeros_like(tokens)}
        hidden = encoder.run(None,feed)[0]
        v = hidden[0].mean(axis=0)
        vectors.append(v/np.linalg.norm(v))
        words = base["TOKEN"].findall(tokenizer.decode(span).lower())
        bag.update(w for w in words if w not in base["STOP"])
    vector = np.stack(vectors).mean(axis=0)
    return vector/np.linalg.norm(vector), bag, n, sum(map(len, spans))


def rrf(first, second):
    ranks = collections.Counter()
    for order in (first,second):
        for pos,i in enumerate(order,1):
            ranks[i] += 1/(60+pos)
    return sorted(ranks,key=lambda i:(ranks[i],i),reverse=True)


hits, counts = collections.Counter(), collections.Counter()
timings, tokens = [], [0,0]
reader = [json.loads(line) for line in data.read_bytes().splitlines()[6:10]]
for record in reader:
    dense, sparse, full_sparse, earlier = [], [], [], {}
    person_at5 = collections.Counter()
    for now,s in enumerate(record["Full_Session_Chain"]):
        text = " ".join(m["content"] for pair in s["Session_Dialogue"].values()
                        for m in pair if m.get("role") == "user")
        start = time.perf_counter()
        v, bag, total, retained = represent(text)
        timings.append(1000*(time.perf_counter()-start))
        tokens[0] += retained
        tokens[1] += total
        full_bag = collections.Counter(w for w in base["TOKEN"].findall(text.lower()) if w not in base["STOP"])
        targets = []
        for kind, field in base["KINDS"].items():
            for p in s.get(field,[]):
                key = kind,p["Conflict_ID"]
                if p["Role"] == "Point_B":
                    targets.append((kind,earlier[key]))
                if p["Role"] == "Point_A":
                    earlier[key] = now
        if targets:
            lexical_rank = base["rank_views"](sparse,[bag])[0]
            similarities = np.stack(dense) @ v
            dense_rank = sorted(range(now), key=lambda i:(similarities[i],i),reverse=True)
            ranks = {"lexical":lexical_rank, "dense":dense_rank, "hybrid":rrf(lexical_rank,dense_rank),
                     "full lexical":base["rank_views"](full_sparse,[full_bag])[0]}
            for kind,target in targets:
                assert target < now
                counts[kind] += 1
                for name,order in ranks.items():
                    for k in (1,5,10):
                        hits[kind,name,k] += target in order[:k]
                    person_at5[name] += target in order[:5]
        dense.append(v)
        sparse.append(bag)
        full_sparse.append(full_bag)
    print("persona @5", dict(person_at5))
for kind in base["KINDS"]:
    print(kind,counts[kind],{n:[hits[kind,n,k] for k in (1,5,10)] for n in ("lexical","dense","hybrid","full lexical")})
print("sessions, retained/total wordpieces",len(timings),*tokens)
print("paired-representation ms p50/p95",round(statistics.median(timings),2),
      round(sorted(timings)[math.ceil(.95*len(timings))-1],2))
```
