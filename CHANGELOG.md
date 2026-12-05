# Changelog

Each checkpoint is tagged in git (`checkpoint-X.Y`) so research and code can be navigated together.

## 0.6 · 5 December 2026 · interface

- One service behind three interfaces that share five verbs (remember, recall, why, history, which) plus catalog, graph, lineage and ledger: a REST API under `/v1/{memory}/…` with live decisions over server-sent events, an MCP server with six tools (`mm mcp`), and a web UI (`mm serve`). Errors carry a code, a message and a hint. `MEMORYMESH_TOKEN` turns on bearer authentication for everything but the health check. Evidence sent as text only goes to an inbox that the local model reads in the background; while the model is off, messages wait there.
- Flagship scenario `scenarios/fleet-week.yaml` (`mm demo`): a week on call for 10 servers, 22 pieces of evidence that exercise every decision type, and 15 questions with expected answers.
- The web UI was redesigned from scratch after review of the first version, then given its own look in a second round:
  - Colours follow the Z.ai code editor, sampled from a screenshot: frame #1A1A1A, main panel #171717, cards #1F1F1F and #262626 with #3B3B3B borders, text #E5E5E5 and grey, one blue (#00A6F4) for selection and #13668D for the primary action, and red, yellow and green used sparingly for status. Tertiary text is lifted to #8F8F8F (the editor's #606060 reads at 2.6:1) so every text colour measures at least 4.5:1 on its surface. Chart marks are blue for support, red for disputes and a darker green for confirmations, checked for colour-blind separation in both themes; green never sits next to red. Dark is the default, with a neutral light theme.
  - Corners measured on the same screenshot: 18px for the main panel (the editor's window), 14px for cards and floating panels, 12px for surfaces inside them, 8–12px for controls and rows, fully round chips and pills.
  - Type is Inter, with its display cut at large sizes, and JetBrains Mono for code. A new mark: an M whose legs are cut away from the V, light on a dark tile.
  - The sidebar is an icon rail that widens over the page on hover or keyboard focus. Scrollbars follow the theme. Hero surfaces carry a faint silver sheen. Statuses read as a word with a small dot; source icons are plain line icons, without coloured tiles.
  - Five views. Overview reads like a usage dashboard: headline numbers, decisions per day stacked by outcome (`GET /v1/{memory}/activity`), what needs attention, sources ranked by claims, subjects, and recent decisions. Facts shows one fact at a time. Graph shows the memory graph. Activity lists every decision by day, with filters. Connect has copyable setup for Claude Code, Claude Desktop, Cursor, VS Code, curl and Python.
  - The memory graph is a node board in the manner of Blender's node editor: a dotted canvas that pans and zooms, nodes with coloured headers that can be dragged, and wires between sockets. Headers are neutral with a small coloured dot per kind, the way the editor colours file-type icons. The whole memory links sources to subjects (`GET /v1/{memory}/graph`), a wire per source and subject, as thick as its claims and coloured by what became of them. A subject opens into its lineage: sources, evidence oldest first (copies, amendments and withdrawals one column to the right of what they refer to), facts and derived conclusions, with each claim an output socket coloured by its status. Hovering or focusing a node traces everything it feeds and everything it rests on; clicking it opens an inspector with the evidence text, claims and statuses.
  - Each fact is drawn on one time axis in two lanes: its value over time, and when each piece of evidence arrived. Dragging the playhead or pressing Replay shows what was known at any moment, with later evidence greyed out. Both handles work as keyboard sliders; the playhead steps from one piece of evidence to the next.
  - Search and commands with ⌘K or Ctrl K, N to remember, live updates, and every reading in the URL so it can be linked. A button copies the exact reading as a curl command.
- The catalog lists each attribute's authority thresholds: to count as evidence, to set a first value, to change a value.
- Times in decision reasons read "Wed 2 Dec 2026 09:00".
- 59 tests, 13 of them new for the API and the MCP server.

## 0.5 · 5 December 2026 · incremental writes

- Research first: the [efficiency review](docs/research/efficiency-review.md) found that every write reprocessed the whole history of its fact (2,000 writes to one fact: 15 → 134 ms per write for repeated readings, 24 → 331 ms for value changes) and that agreeing readings re-saved the belief with an ever longer evidence list (88.6 MB of beliefs for 1.3 MB of evidence). The [vector matching check](docs/research/vector-matching.md) tested finding facts by embedding similarity: the nearest stored fact was the right one for 13–17% of 400 updates, and "newest version wins" answered 15 of 24 scenario questions even with perfect matching (MemoryMesh: 24 of 24).
- The sweep records its state after each group of simultaneous claims (a checkpoint). A write resumes from the last checkpoint its evidence cannot reach and reprocesses only what comes after. Checkpoints carry the policy version, so a changed domain pack never resumes from stale state.
- Evidence links replace the evidence lists stored in beliefs: an agreeing reading adds one link, and a belief gets a new version only when what it asserts changes. Answers read the links as known at their known-by time.
- Beliefs and derived conclusions are compared and written only for the changed time range; a derived conclusion is recomputed only when its premise changed. A B-tree index over current beliefs, read in index order, serves "current beliefs from time X on" and questions asked with the latest knowledge, however long a fact's history.
- Measured back to back with 0.4 on the same machine (`backend/bench/history_depth.py`, 2,000 writes to one fact, a Blender render running for both). Repeated readings: 16 → 130 ms per write over the run in 0.4, 9.5 → 9.1 ms in 0.5; belief storage 88.7 MB → 2 rows plus 0.7 MB of links and checkpoints. Value changes: 30 → 375 ms in 0.4, 11 → 18 ms in 0.5 (one step near write 750, flat after). The cost: brand-new facts with a few writes each are slower, 9.2 against 6.6 ms per write at the median (`bench/smoke.py`), because of checkpoint and evidence bookkeeping.
- Correctness: `tests/test_incremental.py` writes random histories with an incremental and a full-recompute engine and requires identical stored state (beliefs with their known-time history, evidence, statuses, decisions, checkpoints), plus a 300-reading history and a mid-history policy change. During development 270 more random histories (30 to 80 observations each) were identical. 46 tests in total.
- Schema version 2: run `mm init --reset` once (stored memories are dropped and can be replayed; the extraction cache is kept).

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
