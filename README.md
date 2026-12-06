# MemoryMesh

Conflict-aware, time-aware long-term memory for AI agents. When new information arrives, MemoryMesh decides whether it should **replace, modify, coexist with or reject** what it already holds, and it keeps temporal validity, provenance, evidence strength, disputes, context and dependent conclusions. [Problem statement](docs/problem-statement.md)

**Latest checkpoint 0.6 · 5 December 2026 · interface** · [Architecture](docs/architecture.md) · [Changelog](CHANGELOG.md)

![One fact replayed: what was known at noon on Wednesday, before the deploy receipt was amended](docs/images/fact-replay.png)

## Quick start

Requires Docker, [uv](https://docs.astral.sh/uv/) and Node.js 20.19 or 22.12+ (to build the UI once).

```sh
docker compose up -d                       # PostgreSQL 18 on 127.0.0.1:5433
(cd frontend && npm install && npm run build)
cd backend && uv sync
uv run mm init                             # create the schema (after upgrading from 0.4: mm init --reset)
uv run mm demo --memory platform           # a 13-team engineering organisation: 2,001 pieces of evidence, 13,007 claims, 830 subjects (about 90 s)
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

The UI's Connect page has the same snippets for Claude Desktop, Cursor and VS Code, and `/docs` serves the OpenAPI reference. `uv run pytest` runs 64 tests, including every decision rule, incremental = full recomputation, and the API and MCP tools; `MM_DEMOS=1 uv run pytest tests/test_demos.py` replays the two large demos with their expected answers (about two minutes).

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

## What works now

- Seven explained decisions (record, corroborate, replace, modify, coexist, reject, defer) with 19 named rules, driven by a per-domain authority policy.
- Bitemporal answers: what held at a time, and what MemoryMesh knew at a time. Every earlier answer stays reproducible.
- Provenance: copies never count as independent confirmation, and amendments and retractions work even when they arrive before the original.
- Context: environment-scoped facts, multi-valued facts, and questions about ambiguous context instead of guesses.
- Derived conclusions recomputed when their premises change, including certain answers across unresolved disputes.
- Order-independent, idempotent writes; a database constraint against two beliefs for one fact and time.
- Incremental writes: each write resumes from a stored checkpoint, so its cost does not grow with a fact's history, and an agreeing reading adds one evidence link instead of a new belief version. Random histories written incrementally and by full recomputation give identical stored state.

- Free-text evidence read by a local 4B model on the CPU. Output is constrained to the domain's schema; any fact whose quote isn't in the message is dropped; dates are resolved in code; results are cached. The model reads, and only the engine decides.
- One service, three interfaces with the same verbs (remember, recall, why, history, which): a REST API with live decisions over server-sent events, an MCP server for any agent, and a web UI. Errors carry a code and a hint; an optional bearer token protects everything but the health check.
- The web UI is laid out for scanning. The overview reads top-left to bottom-right: four tiles with one anatomy (number, note, sparkline), decisions per day (hover a segment for its count and share of the day), then what needs attention beside what changed last, and sources beside subjects. Facts works like an issue page: a navigator grouped by kind of subject, the answer with both clocks on one time axis (drag the playhead or press Replay to see what was known at any moment), a connected history of every decision with the evidence behind it, and the attribute's properties and rules. Activity pages through every decision on the server, with filters and search. Search with ⌘K or Ctrl K. A dark theme modelled on the Z.ai code editor is the default, with a light one.
- Relations between subjects are facts like any other: an attribute can point at another subject (an owner team, an API called, a library in the build, an advisory the build is affected by), so the memory holds its own dependency graph and every link follows the same decisions, corrections and removals.
- A memory map draws every subject and every link as one node scene, in the manner of a large Blender node tree: frames by owning team (or namespace), nodes with their headline facts, noodles coloured by kind of link. It is drawn on one canvas, so 830 subjects and 3,337 links stay smooth: far out, frames and tiles; closer in, nodes with text. Hover traces a subject's links, a click opens an inspector, search flies to any subject, chips filter kinds of link, a minimap shows where you are. A Sources view shows provenance (which sources said what about which kinds of subject), and each subject opens into its lineage: sources, evidence, facts and the conclusions derived from them.
- A flagship scenario, `scenarios/fleet-week.yaml`: a week on call for 10 servers, 22 pieces of evidence that exercise every decision type, and 15 questions with expected answers.
- A month in an engineering organisation, `scenarios/platform-month.yaml` (`scripts/build_platform_demo.py`, seeded): "Northwind", a fictional retailer modelled on Backstage's software catalog with 13 teams, 96 people, 120 services, 164 APIs, 36 datastores, 48 Kafka topics, 50 libraries, 24 security advisories, 12 clusters, 151 feature flags, 72 alert rules and 30 incidents, from 9 November to 6 December 2026. 26 sources observe it the way real systems do: deploy receipts and Kubernetes report what runs, scanners report builds, the CMDB is a week behind, the wiki is months old, chat is often right and sometimes wrong or vague, tickets announce plans. Scripted on top: a reorg, a critical library advisory on which two scanners disagree, a payments SEV1 whose cause only the postmortem names (it corrects what was believed about the past), an amended deploy receipt, a swapped on-call shift, a withdrawn ticket, on-call rotations scheduled ahead. 13,007 claims; twelve questions with expected answers.
- A real project, `scenarios/pytorch-bughunt.yaml`: eight days of an agent hunting bugs and preparing fixes in the PyTorch repository (11 to 19 November 2026), built from that work's own logs and journals by `scripts/build_pytorch_demo.py`. Six fuzzing campaigns over 703 operators, 21 bugs and findings, 33 upstream issues, 4 patches, the local build and four environments: 4,696 claims from 27 sources. It shows what memory has to handle in real work: a release number corrected by the journal that stated it, issues the tracker shows open that git history proves fixed since July (late evidence revises the past), an issue closed as fixed whose fix was reverted, a bug that differs by CPU capability (context), a build that only reading the source says is affected (kept, unverified), a stale build tree and a stopped campaign flagged by rules, and a filed report that still breaks a project rule.

Baselines and measurements at scale come next ([checkpoints](docs/architecture.md#9-checkpoints)). Why the engine keys facts instead of matching them by vector similarity: [vector matching check](docs/research/vector-matching.md).

| Overview | A dispute, light theme |
|---|---|
| ![Overview: headline numbers, decisions per day, what needs attention, sources and subjects](docs/images/overview.png) | ![Two probes disagree at equal weight until a deploy receipt settles it](docs/images/fact-dispute-light.png) |
| **Memory graph** | **One subject's lineage** |
| ![Who says what about whom, with one source traced](docs/images/graph.png) | ![A wiki page that copies a deploy receipt, and what follows from it](docs/images/graph-lineage.png) |
| **Activity** | **Connect** |
| ![Every decision with its rule and reason](docs/images/activity.png) | ![Run it, connect an agent over MCP, or call the API](docs/images/connect.png) |

The engineering organisation (13,007 claims about 830 subjects): the memory map, and one subject traced.

| The memory map: 13 team frames and shared infrastructure, 3,337 links | payment-gateway traced: what it calls, runs on, depends on |
|---|---|
| ![830 subjects in 17 frames with every link between them](docs/images/platform-map.png) | ![One service selected: its links lit, the inspector open](docs/images/platform-map-trace.png) |
| **Overview** | **The postmortem corrects the past** |
| ![Overview of the engineering organisation](docs/images/platform-overview.png) | ![A connection pool that was 5 for 85 minutes, learned three days later](docs/images/platform-late-evidence.png) |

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
| [`backend/memorymesh/`](backend/memorymesh) | The engine (policy, timeline, adjudication, derivation, store, queries) and its interfaces: `service.py` (the verbs), `api.py` (REST and events), `mcp_server.py`, `cli.py` |
| [`frontend/`](frontend) | The web UI (overview, facts, memory graph, activity, connection snippets): React and TypeScript, built to `frontend/dist` and served by `mm serve` (`npm run dev` for development on :5173) |
| [`scenarios/`](scenarios) | Domain packs and replayable scenarios with expected decisions and answers, including the flagship [`fleet-week.yaml`](scenarios/fleet-week.yaml) and the real-project [`pytorch-bughunt.yaml`](scenarios/pytorch-bughunt.yaml) (pack [`codebase`](scenarios/packs/codebase.yaml)); [`heldout/`](scenarios/heldout) messages never used to tune the prompt |
| [`scripts/build_pytorch_demo.py`](scripts/build_pytorch_demo.py) | Builds the PyTorch scenario from the bug hunt's logs and journals |
| [`scripts/build_platform_demo.py`](scripts/build_platform_demo.py) | Builds the engineering-organisation scenario (seeded simulation; pack [`platform`](scenarios/packs/platform.yaml)) |
| [`scripts/llm-server.sh`](scripts/llm-server.sh) | Starts the local model server, CPU only by default |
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
