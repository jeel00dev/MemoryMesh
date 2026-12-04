# Changelog

Each checkpoint is tagged in git (`checkpoint-X.Y`) so research and code can be navigated together.

## 0.3 · 5 December 2026 · core engine

- Engine with no language model: typed evidence in, explained decisions out ([architecture](docs/architecture.md)).
- Seven actions and 19 decision rules driven by per-domain authority policy (`scenarios/packs/*.yaml`).
- Bitemporal belief store in PostgreSQL 18, with a GiST exclusion constraint against two beliefs for one key and time.
- Copies, amendments and retractions, including out-of-order arrival; context dimensions with questions for missing context; multi-valued attributes.
- Derived conclusions recomputed by construction, with certain answers across disputes.
- Five scenarios with 71 expected outcomes, including the research's Server A trace; 22 tests covering every decision rule and the order-independence, idempotency and immutable-history properties.
- `mm` CLI (replay, ask, timeline, evolution, log) and a smoke measurement (`backend/bench/smoke.py`).
- The hackathon brief saved as `docs/problem-statement.md`.

## 0.2 · 5 December 2026 · solution studies (research)

Six reproducible experiments: source adjudication, contradiction classifier, lexical and dense retrieval, storage layouts, cache repair; plus a scale protocol. Produced with Codex. The repair, adjudication and storage experiments were re-run on 5 December 2026 and reproduced.

## 0.1 · 4 December 2026 · research foundations

Problem definition, failure modes, the six expected outputs with acceptance tests, prior systems, benchmarks and research directions.
