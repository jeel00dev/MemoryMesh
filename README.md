# MemoryMesh

Conflict-aware, time-aware long-term memory for AI agents. When new information arrives, MemoryMesh decides whether it should **replace, modify, coexist with or reject** what it already holds, and it keeps temporal validity, provenance, evidence strength, disputes, context and dependent conclusions. [Problem statement](docs/problem-statement.md)

**Latest checkpoint 0.8 · 8 December 2026 · complete** · [Architecture](docs/architecture.md) · [Changelog](CHANGELOG.md)

![One fact replayed: what was known at noon on Wednesday, before the deploy receipt was amended](docs/images/fact-replay.png)

## Quick start

Requires Docker, [uv](https://docs.astral.sh/uv/) and Node.js 20.19 or 22.12+ (to build the UI once).

```sh
docker compose up -d                       # PostgreSQL 18 on 127.0.0.1:5433
(cd frontend && npm install && npm run build)
cd backend && uv sync
uv run mm init                             # create the schema (after upgrading from 0.4: mm init --reset)
uv run mm demo --memory llamacpp           # a year of llama.cpp development: 1,087 pieces of evidence, 1,076 claims, 109 subjects (about 15 s)
uv run mm demo --memory pytorch            # a real bug hunt in PyTorch: 180 pieces of evidence, 4,715 claims, 795 subjects (about 40 s)
uv run mm demo --memory fleet              # one week of fleet operations: 22 pieces of evidence, 10 servers
uv run mm serve                            # UI, API and live events on http://localhost:8700
```

Give an agent the same memory over MCP, or call the API from anything:

```sh
claude mcp add memorymesh -- uv --directory "$(pwd)" run mm mcp --memory fleet    # run in backend/
curl -G localhost:8700/v1/fleet/recall -d entity=pay-api-01 \
  -d attribute=runtime.default_python -d context=env:prod
```

The UI's Connect page has the same snippets for Claude Desktop, Cursor and VS Code, and `/docs` serves the OpenAPI reference. `uv run pytest` runs 76 tests, including every decision rule, incremental = full recomputation, the API and MCP tools, plain-language questions and rankings, settling and undoing it, stale facts, changes between two moments, and export → import round trips; `MM_DEMOS=1 uv run pytest tests/test_demos.py` replays the PyTorch and llama.cpp demos with their expected answers (about two minutes).

### Command line

Replay a scenario and ask questions of it:

```sh
uv run mm replay ../scenarios/server-a.yaml   # decisions, answers and checks
uv run mm ask --tenant server-a server-a runtime.default_python --scope env=prod \
    --at 2026-03-05T12:00Z --known-by 2026-03-07T23:59Z      # what we believed then: 3.12
uv run mm ask --tenant server-a server-a runtime.default_python --scope env=prod \
    --at 2026-03-05T12:00Z                                   # what we know now: 3.10
uv run mm evolution --tenant server-a server-a runtime.default_python --scope env=prod --at 2026-03-05T12:00Z
uv run mm log --tenant server-a
```

Ask in plain words, and keep a memory as a file:

```sh
uv run mm question "When did the server's default port change?" --memory llamacpp
uv run mm export llamacpp -o llamacpp.memorymesh.json        # sources, subjects and every piece of evidence
uv run mm import llamacpp.memorymesh.json --memory llamacpp-copy   # rebuilt by replaying its evidence
uv run mm delete llamacpp-copy
```

### Free text with a local model (CPU only)

MemoryMesh reads plain-English evidence with a local [Qwen3.5-4B](https://huggingface.co/bartowski/Qwen_Qwen3.5-4B-GGUF) served by [llama.cpp](https://github.com/ggml-org/llama.cpp). The script hides every GPU from llama.cpp, so the model runs in system RAM and never competes with rendering.

```sh
mkdir -p models && curl -fL -o models/Qwen_Qwen3.5-4B-IQ4_XS.gguf \
  https://huggingface.co/bartowski/Qwen_Qwen3.5-4B-GGUF/resolve/main/Qwen_Qwen3.5-4B-IQ4_XS.gguf
scripts/llm-server.sh &                    # LLAMA_SERVER=/path/to/llama-server if not in ~/Projects/llama.cpp
cd backend
uv run mm extract "Probe eu-1, 12:00: server A production reports Python 3.11." --source-kind runtime_probe
uv run mm ingest-text --tenant server-a --source probe-eu1 "server A prod default is Python 3.12 again"
uv run mm eval-extract --details           # measured agreement with the hand-written scenarios
```

## A five-minute tour

With the llama.cpp memory loaded and `mm serve` running, open http://localhost:8700. The compass in the rail starts a six-step guided tour of the same ground.

1. **Ask.** Press Ctrl K and ask in plain words: *What port does the server use?*, *When did the server's default port change?*, *Why is the CPU benchmark for Qwen3-30B disputed?* The answer comes first, then how the question was read. *Context-aware retrieval.*
2. **Overview.** The month's evidence stacked by source (switch to *Outcome* for changed, confirmed, and rejected or paused), the year by day, and *Needs attention*: 36 disputes, 17 open questions and 49 unverified reports, each with its quote. *Contradiction engine.*
3. **One fact through time.** Search "port" and open *Server · Default port*, then press **Replay**: 8080, a notice in August (planned, not yet true), then 9931 from the October release. The history shows each decision with its rule, with stale docs and chat rejected. *Temporal reasoning, provenance.*
4. **A dispute.** Open *llama.cpp · Tokens per second* for CPU · Qwen3-30B-A3B Q8_0: two sources of equal weight disagree, both sides are cited, and nothing is overwritten. Press **Settle** to record what you checked; the other side stays on record, overruled. An open question (*Which backend does this apply to?*) gets **Answer** in the overview. *Contradictions, context, confidence.*
5. **Time travel.** Press **Now** in the header and pick a day, or press play: the whole app shows what was known then, with a strip that leads back to now. *What changed* on the overview lists what moved since your last visit or across the span you travelled, and facts nobody has confirmed in time are flagged stale.
6. **Graph.** The *Memories* view draws every fact with the claims wired into it; pick a source to see everything it said. The *Subjects* view shows the links between subjects. *Memory graph, dependencies.*
7. **Activity.** Every decision with its rule and reason, filtered by changes, confirmations or what needs attention.
8. **Connect.** Give an agent the same memory over MCP (or run `examples/local_agent.py` with the local model); what it writes appears live, with what was decided.

## What works now

- Seven explained decisions (record, corroborate, replace, modify, coexist, reject, defer) with 19 named rules, driven by a per-domain authority policy.
- Fast and small, measured on a laptop CPU with PostgreSQL (medians): storing one fact, decision included, 4.7 ms; recall 8 ms; a question in plain words 44 ms. The llama.cpp year (1,087 pieces of evidence) loads in 12 s and exports to 557 KB.
- Time travel across the whole app, what changed between two moments (`changes`, REST and MCP), stale facts by a per-attribute confirmation window, and the story of every fact in a few sentences written by rules.
- Bitemporal answers: what held at a time, and what MemoryMesh knew at a time. Every earlier answer stays reproducible.
- Provenance: copies never count as independent confirmation, and amendments and retractions work even when they arrive before the original.
- Context: environment-scoped facts, multi-valued facts, and questions about ambiguous context instead of guesses.
- Derived conclusions recomputed when their premises change, including certain answers across unresolved disputes.
- Order-independent, idempotent writes; a database constraint against two beliefs for one fact and time.
- Incremental writes: each write resumes from a stored checkpoint, so its cost does not grow with a fact's history, and an agreeing reading adds one evidence link instead of a new belief version. Random histories written incrementally and by full recomputation give identical stored state.

- Free-text evidence read by a local 4B model on the CPU. Output is constrained to the domain's schema; any fact whose quote isn't in the message is dropped; dates are resolved in code; results are cached. The model reads, and only the engine decides.
- One service, three interfaces with the same verbs (remember, recall, why, history, which): a REST API with live decisions over server-sent events, an MCP server for any agent, and a web UI. Errors carry a code and a hint; an optional bearer token protects everything but the health check.
- Questions in plain words: `ask` (REST, MCP, `mm question` and the search box) reads a question against the memory's own names, attributes, context values and time phrases ("in August" is how the month ended, "what did we think on 1 October" is what was known then), picks recall, why, history or which, and answers in milliseconds. The local model fills in the same form only when the words are not enough, and only names that exist are kept. The answer says how the question was read; without a match it offers the closest facts.
- Settling by hand: a dispute, an unverified report or an open question can be settled from the interface (or `POST /settle`). What you checked is saved as evidence from you, a built-in curator source at full weight, dated from the start of the conflict, so the dispute is decided at the moment it arose; the other side stays on record, overruled, with its reason. Answering a question files the report under the context you give, as an amendment that keeps its own source and weight: answering does not make it true.
- Live: evidence an agent writes over MCP appears as it arrives, in a toast that says what was decided and opens the fact. Your own changes and bulk loads stay quiet.
- A memory is a file: export it, import it anywhere (its evidence is replayed in order, so it decides exactly the same way: a tested property), or delete it after typing its name.
- The web UI is laid out for scanning. The overview reads top-left to bottom-right: four tiles with one anatomy (number, note, sparkline); a month of days, one bar each, close together and stacked by source, by outcome or by kind of subject (hover a segment for that day's whole stack, step through the months); the year as one square per day under five lifetime numbers (evidence, busiest day, most discussed subject, current and longest streak), where a click shows that day's month; then what needs attention beside what changed last, and sources beside subjects. Facts works like an issue page: a navigator grouped by kind of subject, the answer with both clocks on one time axis (drag the playhead or press Replay to see what was known at any moment), a connected history of every decision with the evidence behind it, and the attribute's properties and rules. Activity pages through every decision on the server, with filters and search. Search with ⌘K or Ctrl K. A dark theme modelled on the Z.ai code editor is the default, with a light one. Green is the accent; states and badges use five colour families (yellow, red, orange, purple and green), and charts use GitHub's own palette (green, purple, orange, blue, yellow and pink, from Primer's dark dimmed and light themes, checked for colour-blind readers). Cards float over a charcoal canvas with long, neutral shadows (no coloured light). Floating controls (tooltips, menus, dialogs, the map's panels) are glass after Apple's Liquid Glass and appear by materialising; things move on quick springs (0.3 to 0.4 s) in the manner of SwiftUI's presets. Any note opens in full: a one-liner shows whole, a long paragraph folds after six lines with "Show all".
- Relations between subjects are facts like any other: an attribute can point at another subject (an owner team, an API called, a library in the build, an advisory the build is affected by), so the memory holds its own dependency graph and every link follows the same decisions, corrections and removals.
- A memory map draws the memory as one node scene, in the manner of a large Blender node tree, on one canvas so thousands of nodes stay smooth: far out, named and tinted frames with tiles; closer in, nodes with text. The Memories view has a node for every memory: each fact held now, with the claims about it wired in from its left (planned, pending, needs context, hypothetical, rejected, overruled, corrected, withdrawn, disputed, past values), framed by area and by model family, with the sources in a column of their own; hover or pick a source to see everything it said fan out across the scene. The Subjects view draws every subject and every link between subjects (owner, API called, library in the build). Hover traces, a click opens an inspector, search flies to any node, chips filter states or kinds of link, a minimap shows where you are. A Sources view shows provenance, and each subject opens into its lineage: sources, evidence, facts and the conclusions derived from them.
- A flagship scenario, `scenarios/fleet-week.yaml`: a week on call for 10 servers, 22 pieces of evidence that exercise every decision type, and 15 questions with expected answers.
- A year of an open-source project, `scenarios/llamacpp-year.yaml` (`scripts/build_llamacpp_demo.py`, pack [`oss`](scenarios/packs/oss.yaml)): what an agent following llama.cpp's development would remember from 24 November 2025 to 23 November 2026. Real, read from the repository's git history: 207 backend and server features named in merged commits (Vulkan, CUDA, Metal, SYCL, OpenCL, HIP, CANN, Hexagon, WebGPU, RPC, CPU, the server), 98 model, multimodal and conversion additions grouped by family, 11 reverts that withdraw what they reverted, the latest release week by week from the tags (53, up to b12655), the build times in the local build directory, and the server's default port: 8080, a notice in August that it will change, and the change to 9931 in October. Simulated and marked `[simulated]` in each text, seeded: draft pull requests announcing features before they merge (plans), chat rumours, stale documentation, regression reports, equal-weight issue reports that disagree, benchmarks with and without the backend they ran on, release notes corrected by the next edition, and "what if" remarks. 1,076 claims: 337 facts held now, 36 disputed, and 716 claims in other states, 1,098 nodes on the map; six questions with expected answers, among them the port before and after the change and a benchmark nobody has settled.
- A real project, `scenarios/pytorch-bughunt.yaml`: eight days of an agent hunting bugs and preparing fixes in the PyTorch repository (11 to 19 November 2026), built from that work's own logs and journals by `scripts/build_pytorch_demo.py`. Six fuzzing campaigns over 703 operators, 21 bugs and findings, 33 upstream issues, 4 patches, the local build and four environments: 4,696 claims from 27 sources. It shows what memory has to handle in real work: a release number corrected by the journal that stated it, issues the tracker shows open that git history proves fixed since July (late evidence revises the past), an issue closed as fixed whose fix was reverted, a bug that differs by CPU capability (context), a build that only reading the source says is affected (kept, unverified), a stale build tree and a stopped campaign flagged by rules, and a filed report that still breaks a project rule.

Baselines and measurements at scale come next ([checkpoints](docs/architecture.md#9-checkpoints)). Why the engine keys facts instead of matching them by vector similarity: [vector matching check](docs/research/vector-matching.md).

| Overview | A dispute, light theme |
|---|---|
| ![Overview: headline numbers, decisions per day, what needs attention, sources and subjects](docs/images/overview.png) | ![Two probes disagree at equal weight until a deploy receipt settles it](docs/images/fact-dispute-light.png) |
| **Memory graph** | **One subject's lineage** |
| ![Who says what about whom, with one source traced](docs/images/graph.png) | ![A wiki page that copies a deploy receipt, and what follows from it](docs/images/graph-lineage.png) |
| **Ask in plain words** | **Settle a dispute** |
| ![The search box answers a question: the port was 8080, then 9931 from 9 October](docs/images/ask.png) | ![Two benchmark runs of equal weight disagree; pick what you checked](docs/images/settle.png) |
| **Activity** | **Connect** |
| ![Every decision with its rule and reason](docs/images/activity.png) | ![Run it, connect an agent over MCP, or call the API](docs/images/connect.png) |

A year of llama.cpp (1,076 claims about 109 subjects, 1,098 memories on the map):

| The memory map: 337 saved facts and every claim in another state, in 29 frames | One source picked: everything git history said, across every frame |
|---|---|
| ![1,098 memories in frames named by backend and model family](docs/images/llamacpp-map.png) | ![Git history selected: a noodle from the sources column to every fact and claim it made](docs/images/llamacpp-map-trace.png) |
| **Closer in: claims wired into the facts they are about** | **Overview: a month by source, the year by day** |
| ![Planned, pending, disputed and corrected claims beside the facts they concern](docs/images/llamacpp-map-close.png) | ![November 2026 stacked by source, lifetime numbers and a year of days](docs/images/llamacpp-overview.png) |
| **One day's stack** | **The default port: 8080, a notice, then 9931** |
| ![Hovering one segment shows that day's sources](docs/images/llamacpp-month-hover.png) | ![The real port change from git history, with stale docs and chat rejected](docs/images/llamacpp-port.png) |

The same interface on the PyTorch bug hunt (4,715 claims about 795 subjects):

| Overview, hovering one day's confirmations | The memory map: operators, campaigns, bugs, issues |
|---|---|
| ![Overview of the PyTorch memory with a chart segment hovered](docs/images/pytorch-chart-hover.png) | ![703 operators framed by namespace, wired to the campaigns that checked them and the bugs they exposed](docs/images/pytorch-graph.png) |
| **Late evidence corrects the past** | **The history of one fact** |
| ![Git history proves an issue fixed since July, correcting what the journal recorded](docs/images/pytorch-late-evidence.png) | ![The local build tree: running, stopped for low memory, finished, stale, stopped again](docs/images/pytorch-history.png) |

## Repository map

| Path | Contents |
|---|---|
| [`docs/problem-statement.md`](docs/problem-statement.md) | The hackathon brief and where each requirement is implemented |
| [`docs/architecture.md`](docs/architecture.md) | Design, semantics, guarantees, scale notes and roadmap |
| [`docs/research/`](docs/research/problem-and-outcomes.md) | Research checkpoints 0.1 and 0.2 (below), the [efficiency review](docs/research/efficiency-review.md) and the [vector matching check](docs/research/vector-matching.md) |
| [`backend/memorymesh/`](backend/memorymesh) | The engine (policy, timeline, adjudication, derivation, store, queries) and its interfaces: `service.py` (the verbs), `interface.py` (inputs, errors and result shapes), `curation.py` (settling), `transfer.py` (export and import), `graphs.py`, `reader.py` (the background reader), `story.py` (a fact in sentences), `ask.py` (questions in plain words), `api.py` (REST and events), `mcp_server.py`, `cli.py` |
| [`frontend/`](frontend) | The web UI (overview, facts, memory graph, activity, connection snippets): React and TypeScript, built to `frontend/dist` and served by `mm serve` (`npm run dev` for development on :5173) |
| [`scenarios/`](scenarios) | Domain packs and replayable scenarios with expected decisions and answers, including the flagship [`fleet-week.yaml`](scenarios/fleet-week.yaml), the real-project [`pytorch-bughunt.yaml`](scenarios/pytorch-bughunt.yaml) (pack [`codebase`](scenarios/packs/codebase.yaml)) and [`llamacpp-year.yaml`](scenarios/llamacpp-year.yaml) (pack [`oss`](scenarios/packs/oss.yaml)); [`heldout/`](scenarios/heldout) messages never used to tune the prompt |
| [`scripts/build_pytorch_demo.py`](scripts/build_pytorch_demo.py) | Builds the PyTorch scenario from the bug hunt's logs and journals |
| [`scripts/build_llamacpp_demo.py`](scripts/build_llamacpp_demo.py) | Builds the llama.cpp scenario from a clone's git history (`--repo`, read only), with seeded noise marked as simulated |
| [`scripts/llm-server.sh`](scripts/llm-server.sh) | Starts the local model server, CPU only by default |
| [`examples/local_agent.py`](examples/local_agent.py) | A local model as the agent: drives the MCP tools with the model served by `llm-server.sh` |
| [`backend/tests/`](backend/tests) | Engine, scenario, property, API and MCP tests |
| [`backend/bench/`](backend/bench) | `smoke.py` (write and read paths on a synthetic fleet), `history_depth.py` (cost against one fact's history), `newest_wins.py` and `vector_identity.py` (baselines for the vector matching check) |

## Research guide

Checkpoint 0.1 (4 December 2026) defines the problem, challenges, intended outcomes and prior art. Checkpoint 0.2 compares storage, conflict decisions, search and cache repair, and includes a [protocol for testing at scale](docs/research/solutions/scale-protocol.md).

MemoryMesh should let an agent answer three different questions. **What is supported now? What applied on a past date? What could the agent have known at the time?** A useful answer gives the applicable value, scope and supporting evidence. If credible sources still disagree, the useful answer describes the dispute and identifies what would settle it. The same distinction matters when an agent uses a remembered fact to select a build, apply a policy or act on a preference.

**Research conclusion.** Temporal graphs, provenance, write-time conflict resolution and dependency-based revision all have direct precedents. The strongest direction for this project is to measure **when to trust a repaired memory, when to recheck its source and when the evidence warrants deferring**. In particular, a missing dependency can make a cheap local repair unsafe, while rereading a short authoritative source can be cheaper than maintaining memory at all. An improvement would show fewer stale decisions or lower *total* cost at comparable quality, coverage and freshness. [StateGraph](https://arxiv.org/abs/2611.02912) · [Tether](https://arxiv.org/abs/2610.25123v2) · [When Evidence Changes](https://arxiv.org/abs/2610.03902)

## Where to look during development

| Step | Question | Chapter |
|---|---|---|
| 1 | What exactly is a memory, a contradiction, a correction or a justified overwrite? | [The problem and the decision table](docs/research/problem-and-outcomes.md#step-1-what-changes-when-a-memory-arrives) |
| 2 | Which failures are in the challenge, and which additional problems matter in real deployments? | [Failure modes and priorities](docs/research/problem-and-outcomes.md#step-2-failure-modes-and-priorities) |
| 3 | What should each of the six deliverables show a judge or operator? | [Outputs and acceptance examples](docs/research/problem-and-outcomes.md#step-3-what-the-six-requested-outputs-must-show) · [Server A walkthrough](docs/research/problem-and-outcomes.md#worked-trace-for-server-a) |
| 4 | Which established ideas can we reuse, and what assumptions do they make? | [Foundations](docs/research/foundations.md) covers bitemporal data, belief revision, W3C provenance, temporal constraints, source copying, calibration and truth maintenance. |
| 4 | What have researchers and developers already built? | [Systems and direct prior art](docs/research/systems.md) covers Graphiti, Mem0, Letta, Hindsight, AgentCore, MemTact, LatticeMind, MemGov, TOKI, Tether and others. |
| 4 | Which dataset can expose the failure we care about? | [Benchmarks and scorecard](docs/research/benchmarks.md) includes MemConflict, TANGLE, HaluMem, LongMemEval, MemoryAgentBench, LoCoMo and organizational event histories. |
| 4 | Which results are closest to our problem, and where is there room to improve? | [Research conclusions and opportunities](docs/research/research-directions.md) covers LEDGER, StateGraph, SimpleMem, Copilot, competing baselines, compute and interoperability. |

The Server A trace is a small fixture for checking temporal semantics. For a real-world example, read the two GitHub rollout announcements next to the report from a single job. For a future release decision, use the benchmark scorecard and the cost example together. [Public rollout case](docs/research/problem-and-outcomes.md#a-case-from-a-public-rollout) · [Evaluation scorecard](docs/research/benchmarks.md#proposed-scorecard-for-the-problem-statement) · [Cost comparison](docs/research/research-directions.md#counting-the-compute-the-project-intends-to-save)

## How to interpret the evidence

This is a targeted primary-source review through 4 December 2026. The search covered temporal databases and knowledge graphs, belief revision and provenance, agent-memory implementations, conflict and task benchmarks, cost measurements, and interoperability. Selection favored direct overlap with a requested capability, an inspectable method or implementation, a concrete measured result, or a strong counterexample. The sections link to the relevant proceedings, manuscript, official documentation, code, or firsthand operational record beside each claim.

| Evidence | What the reader can rely on |
|---|---|
| Standards and formal methods | Definitions and properties under the stated assumptions. A valid temporal query still depends on correct input dates and identity. |
| Peer-reviewed papers and workshop studies | Published methods, tasks and reported results. Venue and experimental scope matter. |
| Preprints | Direct evidence of ongoing work and the authors' reported experiments. Compare the cited revision, setup and evaluation population. |
| First-party product manuals and engineering reports | Documented capabilities or measurements for the described product and configuration. A hosted service and an open-source release may behave differently. |
| Project fixtures and research hypotheses | Expected behavior chosen for MemoryMesh and falsifiable proposals for future work. The numbers in the cost example come from a cited study. |

**Verification scope.** Reported measurements were checked against primary sources. They were not independently reproduced in this project. Cross-paper scores reflect different readers, retrieval budgets, data releases, subsets and judges. Checkpoint 0.2 adds original component experiments, independently described and reproducible in the linked studies. Integrated implementation and hackathon delivery remain later milestones.
