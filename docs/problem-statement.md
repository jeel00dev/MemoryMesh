# Problem statement: MemoryMesh — Conflict-Aware Long-Term AI Memory

[Project README](../README.md) · [Architecture](architecture.md) · [Research index](research/problem-and-outcomes.md)

This is the hackathon brief, recorded verbatim from the original problem statement (4 December 2026). Only the formatting has changed.

## Problem statement

AI agents increasingly maintain memories about users, organizations, tasks, and environments.

But conventional memory systems generally treat memory as:

> Store → Retrieve → Generate

Real-world memory is much harder. Information becomes:

- Outdated
- Contradictory
- Duplicated
- Context-dependent
- Partially reliable
- Temporally invalid

## Challenge

Build an AI memory system capable of determining whether a new piece of information should **replace**, **modify**, **coexist with**, or **reject** an existing memory.

The system should maintain:

- Temporal validity
- Source provenance
- Confidence
- Contradictions
- Context
- Dependency relationships

## Example

Memory 1: “Server A uses Python 3.10.”

Later: “Server A migrated to Python 3.12.”

The system shouldn't simply append another memory. It should understand:

- Python 3.10 → historically valid
- Python 3.12 → currently valid

## Expected output

1. Memory graph
2. Contradiction engine
3. Temporal reasoning system
4. Provenance tracker
5. Context-aware retrieval
6. Demonstration involving intentionally conflicting information

## Where each requirement lives in MemoryMesh

| Requirement | Component | First version |
|---|---|---|
| Replace / modify / coexist / reject | Decision cascade over typed claims, plus *record*, *corroborate* and *defer* ([architecture](architecture.md#decisions)) | 0.3 |
| Temporal validity | Bitemporal belief intervals: when a value held, and when MemoryMesh knew it | 0.3 |
| Source provenance | Observation log, evidence text, copy and amendment links back to the origin | 0.3 |
| Confidence | Evidence strength from source authority and independent origins (no uncalibrated probabilities) | 0.3 |
| Contradictions | Explicit disputes with both sides cited and the evidence that would settle them | 0.3 |
| Context | Scoped keys (for example environment) and multi-valued attributes | 0.3 |
| Dependency relationships | Derived conclusions recomputed from declared premises; certain answers across disputes | 0.3 |
| Memory graph, context-aware retrieval UI, demonstration | API, MCP server and web UI | 0.5 |
