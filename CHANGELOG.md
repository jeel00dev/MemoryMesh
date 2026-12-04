# Changelog

Each checkpoint is tagged in git (`checkpoint-X.Y`) so research and code can be navigated together.

## 0.4 · 5 December 2026 · free text with a local 4B model

- Free-text evidence is read by Qwen3.5-4B (IQ4_XS) under llama.cpp, on the CPU only: every GPU is hidden from llama.cpp, verified by unchanged VRAM. No API key; no text leaves the machine (`scripts/llm-server.sh`).
- The model only reads: schema-constrained JSON built from the domain pack, quote first. Code grounds each quote in the message, resolves dates (`timeparse.py`), normalises values and resolves entity names (ids, aliases, slugs, fuzzy matching).
- Extraction cache in PostgreSQL: replays are free and identical.
- `mm extract`, `mm ingest-text`, `mm eval-extract`; evaluation against hand-written claims, decisions and answers, plus a held-out set of 12 messages written before the model was first run (`scenarios/heldout/`).
- Measured on the development set: 30/30 facts exact, 30/30 identical decisions, 24/24 answers. This is after correcting seven texts that omitted what their facts state.
- Held-out set, first and only clean run: 11/14 exact, 13/14 found, none invented, 11/12 identical decisions. After making the quote check punctuation-insensitive: 12/14, 14/14, none invented, 12/12.
- About 13–15 s per new message on a free CPU (about 23 s while Blender renders); cached messages are instant.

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
