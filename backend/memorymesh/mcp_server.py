"""MCP server: MemoryMesh as a tool for any MCP client (Claude Code, Claude Desktop, Cursor, VS Code).

    claude mcp add memorymesh -- uv --directory /path/to/backend run mm mcp --memory fleet

The tools are the five verbs, `ask` for plain-language questions, `changes` to catch up, and `catalog`. They work on one memory, chosen at start.
"""

from __future__ import annotations

import functools
import os
from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import __version__
from .engine import ClockError
from .interface import EvidenceIn, Fact, MeshError
from .policy import PolicyError, load_packs
from .service import MeshService
from .store import DEFAULT_DSN, Store, connect

INSTRUCTIONS = """MemoryMesh is a memory that keeps evidence and decides what is true, with two clocks:
when something was true (true_at) and what was known at a time (known_at). It never overwrites:
corrections, disputes and late news are kept and explained.

Start with `catalog` to see the subjects, the attributes you can state and the source ids.
Call `changes` with the time of your last session to catch up. Use `ask` for a question in plain words when you are not sure of the names, `remember` to record what you observe (prefer typed facts; plain text is read by a local
model in the background), `recall` to ask what holds, `why` for the evidence behind an answer,
`history` for how a fact and the belief about it changed, and `which` for fleet-wide questions.
Times are ISO 8601 or phrases like "yesterday 18:00" (UTC). Context is an object like {"env": "prod"}."""

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


def explained(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    """Turn MemoryMesh's own errors into tool errors the agent can read and act on."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return fn(*args, **kwargs)
        except MeshError as exc:
            raise ToolError(f"{exc.message}. {exc.hint or ''}".strip()) from exc
        except (PolicyError, ClockError) as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


def build_server(memory: str, dsn: str | None = None) -> MCPServer:
    from .api import ROOT

    packs = load_packs(ROOT / "scenarios" / "packs")
    state: dict[str, Any] = {}

    def mesh() -> MeshService:
        conn = state.get("conn")
        if conn is None or conn.closed:
            conn = state["conn"] = connect(dsn or os.environ.get("MEMORYMESH_DSN", DEFAULT_DSN))
        return MeshService(Store(conn), packs)

    server = MCPServer("MemoryMesh", instructions=INSTRUCTIONS, version=__version__)

    @server.tool(annotations=READ)
    @explained
    def catalog() -> dict[str, Any]:
        """What this memory holds now: subjects and their current facts, open questions, the attributes
        that can be stated (with their required context), and the source ids to use with `remember`."""
        return mesh().catalog(memory)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    @explained
    def remember(source: str, facts: list[Fact] | None = None, text: str | None = None, id: str | None = None,
                 reported_at: str | None = None, quotes: str | None = None, amends: str | None = None,
                 retracts: str | None = None) -> dict[str, Any]:
        """Record evidence from a source (a source id from `catalog`, such as "deploy" or "chat").

        Prefer `facts`: typed statements such as {"entity": "pay-api-01", "attribute":
        "runtime.default_python", "value": "3.12", "context": {"env": "prod"}, "since": "2026-12-02T09:00Z",
        "kind": "observed"}. Use kind "planned" for intentions and "hypothetical" for maybes. A plain
        `text` without facts is read by the local model in the background. `amends` corrects and
        `retracts` withdraws an earlier evidence id from the same source; `quotes` marks a copy.
        Returns the decision MemoryMesh took for each fact and why.
        """
        evidence = EvidenceIn(source=source, facts=facts or [], text=text, id=id, reported_at=reported_at,
                              quotes=quotes, amends=amends, retracts=retracts)
        return mesh().remember(memory, evidence)

    @server.tool(annotations=READ)
    @explained
    def recall(entity: str, attribute: str, context: dict[str, str] | None = None, true_at: str | None = None,
               known_at: str | None = None, member: str | None = None) -> dict[str, Any]:
        """What holds for `attribute` of `entity`: true at `true_at` (default now), as known at `known_at`
        (default now). Answers are a value, a dispute with both sides, or unknown, with the evidence and
        an explanation. Leaving out context returns one answer per context."""
        return mesh().recall(memory, entity, attribute, context, true_at, known_at, member)

    @server.tool(annotations=READ)
    @explained
    def why(entity: str, attribute: str, context: dict[str, str] | None = None, true_at: str | None = None,
            known_at: str | None = None, member: str | None = None) -> dict[str, Any]:
        """The answer plus the decisions that led to it, each with its rule and reason, as they stood at
        `known_at`. For a derived fact, the decisions about the facts it is derived from."""
        return mesh().why(memory, entity, attribute, context, true_at, known_at, member)

    @server.tool(annotations=READ)
    @explained
    def history(entity: str, attribute: str, context: dict[str, str] | None = None,
                member: str | None = None) -> dict[str, Any]:
        """The whole record of one fact: every belief with when it was true and when it was held,
        every piece of evidence with its status, and every decision."""
        return mesh().history(memory, entity, attribute, context, member)

    @server.tool(annotations=READ)
    @explained
    def which(attribute: str, value: str | bool | float, context: dict[str, str] | None = None,
              true_at: str | None = None, known_at: str | None = None) -> dict[str, Any]:
        """Which subjects hold `value` for `attribute`, true at `true_at`, as known at `known_at`.
        Example: which("runtime.python_eol", true, {"env": "prod"}) lists production servers on an
        end-of-life Python."""
        return mesh().which(memory, attribute, value, context, true_at, known_at)

    @server.tool(annotations=READ)
    @explained
    def changes(since: str, until: str | None = None) -> dict[str, Any]:
        """What changed in the memory between `since` and `until` (default now): new facts, changed values, disputes
        opened and settled, questions asked and answered, facts gone stale. Call it at the start of a session with
        the time of your last one to catch up."""
        return mesh().changes(memory, since, until)

    @server.tool(annotations=READ)
    @explained
    def ask(question: str) -> dict[str, Any]:
        """A question in plain words, e.g. "What port does the server use?" or "Which prod servers run an
        end-of-life Python?". Returns how it was read (`understood`: verb, subject, attribute, context, time), the
        answer of that verb (`result`) and a one-line `text`; without a match, the closest facts (`suggestions`).
        Prefer recall/why/history/which when you know the names."""
        return mesh().ask(memory, question)

    return server


def main(memory: str, dsn: str | None = None) -> None:
    build_server(memory, dsn).run("stdio")
