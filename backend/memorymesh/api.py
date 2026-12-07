"""HTTP API: the five verbs, a live event stream, and the web UI.

    uv run mm serve                 # UI at http://127.0.0.1:8700, reference at /docs

Every route lives under /v1/{memory}/... and returns JSON. Errors have one shape:
{"error": {"code": "...", "message": "...", "hint": "..."}}. If MEMORYMESH_TOKEN is set,
requests need `Authorization: Bearer <token>` (or ?token= for the event stream).
"""

# No `from __future__ import annotations`: FastAPI resolves the dependency types declared inside
# create_app, which needs Python 3.14's lazily evaluated annotations, not strings.
import asyncio
import json
import os
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from starlette.concurrency import run_in_threadpool

from . import __version__
from .engine import ClockError
from .interface import EvidenceIn, MeshError, SettleIn, context_of
from .policy import PolicyError, load_packs
from .reader import InboxReader
from .service import MeshService
from .store import DEFAULT_DSN, SchemaError, Store

ROOT = Path(__file__).resolve().parents[2]
DEMOS = {
    "fleet": ROOT / "scenarios" / "fleet-week.yaml",  # one week of on-call memory for ten servers
    "pytorch": ROOT / "scenarios" / "pytorch-bughunt.yaml",  # eight days of a real bug hunt in PyTorch
    "llamacpp": ROOT / "scenarios" / "llamacpp-year.yaml",  # a year of llama.cpp development, from its git history
}
DEMO = DEMOS["fleet"]

DESCRIPTION = """
MemoryMesh keeps what agents learn as evidence, decides what each new piece does to what it
already holds, and answers with **two clocks**: when something was true (`true_at`) and what
was known at a time (`known_at`). Five verbs, the same in this API, the MCP server and the CLI:

| Verb | Route | Question it answers |
|---|---|---|
| remember | `POST /v1/{memory}/remember` | Here is new evidence. What does it change? |
| recall | `GET /v1/{memory}/recall` | What holds, true at T, as known at K? |
| why | `GET /v1/{memory}/why` | Which evidence and decisions say so? |
| history | `GET /v1/{memory}/history` | How did this fact change, and how did our belief about it change? |
| which | `GET /v1/{memory}/which` | Which subjects hold this value? |

Two more for people: `GET /v1/{memory}/ask?q=` reads a question in plain words into one of these verbs and
answers it, and `POST /v1/{memory}/settle` records what a person checked: a value that settles a dispute or an
unverified report, or the context an open question was missing.

Times are ISO 8601 or phrases such as `yesterday 18:00`, in UTC. Context is written `env:prod`.
"""


def _configure(conn) -> None:
    conn.execute("SET TIME ZONE 'UTC'")


def create_app(dsn: str | None = None, packs_dir: Path | None = None, ui_dir: Path | None = None,
               read_inbox: bool = True, token: str | None = None) -> FastAPI:
    dsn = dsn or os.environ.get("MEMORYMESH_DSN", DEFAULT_DSN)
    token = token if token is not None else os.environ.get("MEMORYMESH_TOKEN") or None
    packs = load_packs(packs_dir or ROOT / "scenarios" / "packs")
    pool = ConnectionPool(dsn, min_size=1, max_size=8, open=False, configure=_configure,
                          kwargs={"row_factory": dict_row, "autocommit": True})
    reader = InboxReader(dsn, packs) if read_inbox else None

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        pool.open(wait=True)
        with pool.connection() as conn:
            Store(conn).init_schema()
        if reader:
            reader.start()
        yield
        if reader:
            reader.stop()
        pool.close()

    app = FastAPI(title="MemoryMesh", version=__version__, summary="Conflict-aware, time-aware memory for agents.",
                  description=DESCRIPTION, lifespan=lifespan,
                  openapi_tags=[{"name": "verbs", "description": "The five verbs."},
                                {"name": "memory", "description": "What a memory holds and how it got there."},
                                {"name": "admin", "description": "Creating memories and loading the demo."}])

    def authorized(request: Request) -> None:
        if not token:
            return
        header = request.headers.get("authorization", "")
        given = header.removeprefix("Bearer ").strip() if header.startswith("Bearer ") else request.query_params.get("token")
        if given != token:
            raise MeshError("unauthorized", "missing or wrong token", "Send Authorization: Bearer <MEMORYMESH_TOKEN>.", 401)

    def mesh() -> Iterator[MeshService]:
        with pool.connection() as conn:
            yield MeshService(Store(conn), packs)

    Mesh = Annotated[MeshService, Depends(mesh)]
    guard = [Depends(authorized)]

    @app.exception_handler(MeshError)
    async def _mesh_error(_: Request, exc: MeshError) -> JSONResponse:
        return JSONResponse({"error": exc.as_dict()}, status_code=exc.status)

    @app.exception_handler(PolicyError)
    async def _policy_error(_: Request, exc: PolicyError) -> JSONResponse:
        return JSONResponse({"error": {"code": "policy", "message": str(exc)}}, status_code=422)

    @app.exception_handler(ClockError)
    async def _clock_error(_: Request, exc: ClockError) -> JSONResponse:
        return JSONResponse({"error": {"code": "clock", "message": str(exc)}}, status_code=409)

    @app.exception_handler(SchemaError)
    async def _schema_error(_: Request, exc: SchemaError) -> JSONResponse:
        return JSONResponse({"error": {"code": "schema", "message": str(exc)}}, status_code=500)

    # ------------------------------------------------------------------ admin
    @app.get("/v1/health", tags=["admin"])
    def health() -> dict[str, Any]:
        model = reader.llm.available() if reader else None
        return {"ok": True, "version": __version__, "local_model": {True: "online", False: "offline", None: "off"}[model]}

    @app.get("/v1/memories", tags=["admin"], dependencies=guard)
    def memories(m: Mesh) -> dict[str, Any]:
        return {"memories": m.memories(), "domains": sorted(packs)}

    @app.post("/v1/memories", tags=["admin"], dependencies=guard)
    def create_memory(m: Mesh, tenant: Annotated[str, Body()], domain: Annotated[str, Body()],
                      sources: Annotated[dict[str, dict[str, str]], Body()],
                      replace: Annotated[bool, Body()] = False) -> dict[str, Any]:
        """Create a memory for one domain, with its sources: {"deploy": {"kind": "deploy_receipt"}}."""
        return m.create(tenant, domain, sources, replace)

    @app.post("/v1/memories/{tenant}/demo", tags=["admin"], dependencies=guard)
    def load_demo(m: Mesh, tenant: str, scenario: str | None = None) -> dict[str, Any]:
        """Replace `tenant` with a demo: `fleet` (one week of on-call memory for ten servers, the default), `pytorch`
        (eight days of a real bug hunt in PyTorch) or `llamacpp` (a year of llama.cpp development). By default the
        memory's name picks the demo."""
        name = scenario or (tenant if tenant in DEMOS else "fleet")
        if name not in DEMOS:
            raise MeshError("unknown_demo", f"no demo named {name!r}", f"Demos: {', '.join(DEMOS)}.", 404)
        return m.load_scenario(tenant, str(DEMOS[name]))

    @app.delete("/v1/memories/{tenant}", tags=["admin"], dependencies=guard)
    def delete_memory(m: Mesh, tenant: str) -> dict[str, Any]:
        """Delete a memory and everything in it."""
        return m.delete(tenant)

    @app.get("/v1/memories/{tenant}/export", tags=["admin"], dependencies=guard)
    def export_memory(m: Mesh, tenant: str) -> JSONResponse:
        """Everything needed to rebuild the memory: sources, subjects, and every piece of evidence in order."""
        return JSONResponse(jsonable_encoder(m.export(tenant)),
                            headers={"Content-Disposition": f'attachment; filename="{tenant}.memorymesh.json"'})

    @app.post("/v1/memories/{tenant}/import", tags=["admin"], dependencies=guard)
    def import_memory(m: Mesh, tenant: str, doc: Annotated[dict[str, Any], Body()], replace: bool = False) -> dict:
        """Rebuild an export under `tenant` by replaying its evidence: the same evidence gives the same memory."""
        return m.import_memory(tenant, doc, replace)

    # ------------------------------------------------------------------ verbs
    @app.post("/v1/{tenant}/remember", tags=["verbs"], dependencies=guard)
    def remember(m: Mesh, tenant: str, evidence: EvidenceIn) -> JSONResponse:
        """Add evidence. Typed facts are decided at once; a text message is queued for the local model (202)."""
        result = m.remember(tenant, evidence)
        return JSONResponse(jsonable_encoder(result), status_code=202 if result["queued"] else 200)

    @app.get("/v1/{tenant}/recall", tags=["verbs"], dependencies=guard)
    def recall(m: Mesh, tenant: str, entity: str, attribute: str, context: str | None = None,
               true_at: str | None = None, known_at: str | None = None, member: str | None = None) -> dict:
        """What holds for a fact, true at `true_at` (default now), as known at `known_at` (default now)."""
        return m.recall(tenant, entity, attribute, context_of(context), true_at, known_at, member)

    @app.get("/v1/{tenant}/why", tags=["verbs"], dependencies=guard)
    def why(m: Mesh, tenant: str, entity: str, attribute: str, context: str | None = None,
            true_at: str | None = None, known_at: str | None = None, member: str | None = None) -> dict:
        """The answer with the evidence and the decisions behind it, as they stood at `known_at`."""
        return m.why(tenant, entity, attribute, context_of(context), true_at, known_at, member)

    @app.get("/v1/{tenant}/history", tags=["verbs"], dependencies=guard)
    def history(m: Mesh, tenant: str, entity: str, attribute: str, context: str | None = None,
                member: str | None = None) -> dict:
        """Every belief about a fact on both time axes, every piece of evidence, every decision."""
        return m.history(tenant, entity, attribute, context_of(context), member)

    @app.get("/v1/{tenant}/which", tags=["verbs"], dependencies=guard)
    def which(m: Mesh, tenant: str, attribute: str, value: str, context: str | None = None,
              true_at: str | None = None, known_at: str | None = None) -> dict:
        """Which subjects hold `value`, true at `true_at`, as known at `known_at`."""
        return m.which(tenant, attribute, value, context_of(context) if context else None, true_at, known_at)

    @app.get("/v1/{tenant}/ask", tags=["verbs"], dependencies=guard)
    def ask(m: Mesh, tenant: str, q: str, model: bool = True) -> dict:
        """A question in plain words ("What port does the server use?", "Which prod servers run an end-of-life
        Python?", "Why is the benchmark disputed?"), read into recall, why, history or which and answered by it.
        `understood` says how it was read; without a match, `suggestions` lists the closest facts. The local model
        is asked only when the words are not enough (`model=false` never asks it)."""
        return m.ask(tenant, q, model=model)

    @app.post("/v1/{tenant}/settle", tags=["verbs"], dependencies=guard)
    def settle(m: Mesh, tenant: str, request: SettleIn) -> dict:
        """What a person checked: a value for a disputed or unverified fact (recorded as evidence from "you", at
        full weight, from when the conflict began), or the context an open question was missing (`claim`)."""
        return m.settle(tenant, request)

    # ----------------------------------------------------------------- memory
    @app.get("/v1/{tenant}/catalog", tags=["memory"], dependencies=guard)
    def catalog(m: Mesh, tenant: str, at: str | None = None) -> dict:
        """What this memory holds now (or at the moment `at`, as it was known then), its sources, and the
        vocabulary of its domain. Facts that should be confirmed every so often say when they last were, and from
        when they count as stale."""
        return m.catalog(tenant, at)

    @app.get("/v1/{tenant}/changes", tags=["memory"], dependencies=guard)
    def changes(m: Mesh, tenant: str, since: str, until: str | None = None,
                limit: Annotated[int, Query(ge=1, le=1000)] = 200) -> dict:
        """What changed between `since` and `until` (default now), each as known then: new facts, changed values,
        disputes opened and settled, facts that ended, questions asked and answered, facts that went stale."""
        return m.changes(tenant, since, until, limit)

    @app.get("/v1/{tenant}/timeline", tags=["memory"], dependencies=guard)
    def timeline(m: Mesh, tenant: str) -> dict:
        """The memory's life for a time scrubber: facts held and disputed per step as known then, evidence and
        changes per step, and the moments that changed something."""
        return m.timeline(tenant)

    @app.get("/v1/{tenant}/activity", tags=["memory"], dependencies=guard)
    def activity(m: Mesh, tenant: str, days: Annotated[int, Query(ge=1, le=800)] = 30) -> dict:
        """Per day: evidence received (by source), decisions made (by action), claims read (by kind of subject).
        The overview's month chart and its year of days."""
        return m.activity(tenant, days)

    @app.get("/v1/{tenant}/map", tags=["memory"], dependencies=guard)
    def memory_map(m: Mesh, tenant: str) -> dict:
        """Every memory as a node: the facts held now with their sources, and every other claim with its state
        (planned, pending, needs context, hypothetical, rejected, overruled, corrected, withdrawn, disputed, past)."""
        return m.memory_map(tenant)

    @app.get("/v1/{tenant}/graph", tags=["memory"], dependencies=guard)
    def graph(m: Mesh, tenant: str, links: bool = True, relations: bool = True) -> dict:
        """The whole memory as a graph: which sources made how many claims about which subjects, by status
        (`links`), and how subjects point to each other in what the memory holds now (`relations`)."""
        return m.graph(tenant, links=links, relations=relations)

    @app.get("/v1/{tenant}/lineage", tags=["memory"], dependencies=guard)
    def lineage(m: Mesh, tenant: str, entity: str) -> dict:
        """Sources, evidence, facts and conclusions about one subject, and how they connect."""
        return m.lineage(tenant, entity)

    @app.get("/v1/{tenant}/ledger", tags=["memory"], dependencies=guard)
    def ledger(m: Mesh, tenant: str, after: int | None = None, before: int | None = None,
               limit: Annotated[int, Query(ge=1, le=500)] = 50, action: str | None = None, entity: str | None = None,
               q: str | None = None, until: str | None = None) -> dict:
        """Decisions newest first, and recent messages for the local model. Page back with `before` (a seq);
        filter with `action` (comma-separated: record, corroborate, replace, modify, coexist, reject, defer),
        `entity`, or `q` (words matched against subject, attribute, source and reason). `counts` gives the
        number of decisions per action in the whole memory."""
        actions = [a.strip() for a in action.split(",") if a.strip()] if action else None
        return m.ledger(tenant, after, limit, before=before, actions=actions, entity=entity, text=q, until=until)

    @app.get("/v1/{tenant}/inbox/{item}", tags=["memory"], dependencies=guard)
    def inbox(m: Mesh, tenant: str, item: str) -> dict:
        """A queued message: queued, waiting for the model, reading, done or failed."""
        return m.inbox(tenant, item)

    @app.get("/v1/{tenant}/events", tags=["memory"], dependencies=guard)
    async def events(request: Request, tenant: str, after: int | None = None) -> StreamingResponse:
        """Server-sent events: `decision` for each new decision, `message` when a queued message changes."""
        def first() -> int:
            with pool.connection() as conn:
                MeshService(Store(conn), packs)._pack(tenant)
                rows = Store(conn).ledger(tenant, None, 1)
                return rows[0]["seq"] if rows else 0

        def poll(last: int, since: datetime) -> tuple[list[dict], list[dict]]:
            with pool.connection() as conn:
                service = MeshService(Store(conn), packs)
                decisions = list(reversed(service.ledger(tenant, after=last, limit=200)["decisions"]))
                messages = [m for m in service.ledger(tenant, limit=1)["inbox"] if m["updated_at"] > since]
                return decisions, messages

        last = after if after is not None else await run_in_threadpool(first)

        async def stream():
            nonlocal last
            since = datetime.now(UTC)
            quiet = 0
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                decisions, messages = await run_in_threadpool(poll, last, since)
                for d in decisions:
                    last = d["seq"]
                    yield f"id: {last}\nevent: decision\ndata: {json.dumps(jsonable_encoder(d))}\n\n"
                for msg in messages:
                    since = max(since, msg["updated_at"])
                    yield f"event: message\ndata: {json.dumps(jsonable_encoder(msg))}\n\n"
                quiet = 0 if decisions or messages else quiet + 1
                if quiet and quiet % 20 == 0:
                    yield ": still here\n\n"
                await asyncio.sleep(0.75)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # --------------------------------------------------------------------- UI
    ui = ui_dir or ROOT / "frontend" / "dist"
    if (ui / "index.html").exists():
        app.mount("/", StaticFiles(directory=ui, html=True), name="ui")
    else:
        @app.get("/", include_in_schema=False)
        def no_ui() -> HTMLResponse:
            return HTMLResponse("<p>MemoryMesh API is running. The web UI is not built yet: "
                                "<code>cd frontend &amp;&amp; npm install &amp;&amp; npm run build</code>. "
                                "API reference: <a href='/docs'>/docs</a>.</p>")

    return app
