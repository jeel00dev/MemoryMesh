"""`mm`: replay scenarios and question MemoryMesh from the terminal."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.text import Text

from .adjudicate import fmt_time
from .engine import Engine
from .policy import load_packs
from .query import Answer, Memory
from .scenario import load_scenario, run
from .store import Store, connect

ROOT = Path(__file__).resolve().parents[2]
COLORS = {"record": "cyan", "corroborate": "green", "replace": "yellow", "modify": "magenta",
          "coexist": "blue", "reject": "red", "defer": "bright_yellow"}
console = Console()


def _packs():
    return load_packs(os.environ.get("MEMORYMESH_PACKS", ROOT / "scenarios" / "packs"))


def _open():
    store = Store(connect())
    packs = _packs()
    return store, Engine(store, packs), Memory(store, packs)


def _when(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


def _scope(pairs: list[str] | None) -> dict[str, str]:
    return dict(p.split("=", 1) for p in pairs or [])


def show_answer(a: Answer) -> Text:
    if a.status == "accepted":
        shown = str(a.value) if a.member is None else f"{a.member}: {'present' if a.value else 'absent'}"
        text = Text(shown, style="bold green")
    elif a.status == "disputed":
        text = Text(" vs ".join(str(x.value) for x in a.alternatives) + " (disputed)", style="bold bright_yellow")
    else:
        text = Text("unknown", style="bold")
    context = ", ".join(f"{k}={v}" for k, v in a.scope.items())
    if context:
        text.append(f"  [{context}]", style="dim")
    return text


def cmd_replay(args) -> int:
    store, engine, memory = _open()
    scenario = load_scenario(args.file)
    report = run(engine, memory, scenario, tenant=args.tenant)
    pack = engine.pack_for(report.tenant)
    console.rule(f"[bold]{scenario.title}")
    console.print(f"pack [bold]{pack.policy_version}[/]  ·  tenant [bold]{report.tenant}[/]\n")

    table = Table(show_lines=True, expand=True)
    for column, width in (("Recorded", 12), ("Event", 5), ("Source", 18), ("Claim", 30), ("Decision", 11), ("Why", 60)):
        table.add_column(column, ratio=width)
    for outcome in report.events:
        e = outcome.event
        src = scenario.sources[e.source]
        claims = "\n".join(
            f"{c.attribute.split('.')[-1]}"
            + (f" [{', '.join(f'{k}={v}' for k, v in c.scope.items())}]" if c.scope else "")
            + f" = {c.value}{'' if c.present else ' (removed)'}"
            + (f" ({c.modality.value})" if c.modality.value not in ("observed", "reported") else "")
            + (f" from {fmt_time(c.valid_from)}" if c.valid_from else "")
            for c in e.claims
        ) or (f"retracts {e.retracts}" if e.retracts else "")
        claims = Text(claims)  # plain text: "[env=prod]" must not be read as markup
        decisions, reasons = Text(), Text()
        for i, d in enumerate(outcome.result.decisions):
            if i:
                decisions.append("\n")
                reasons.append("\n")
            decisions.append(d.action.value.upper(), style=f"bold {COLORS[d.action.value]}")
            reasons.append(d.reason)
            for a in d.affected:
                reasons.append(f"\n↳ {a.observation_id}: {a.before} → {a.after}", style="dim")
            for effect in d.effects:
                reasons.append(f"\n⟶ {effect}", style="italic cyan")
        if outcome.problems:
            reasons.append("\n✗ " + "; ".join(outcome.problems), style="bold red")
        table.add_row(fmt_time(e.at), e.id, f"{src.name}\n({src.kind})", claims, decisions, reasons)
    console.print(table)

    if report.queries:
        q_table = Table(title="Questions", expand=True, show_lines=True)
        q_table.add_column("", ratio=4)
        q_table.add_column("Question", ratio=26)
        q_table.add_column("Answer", ratio=60)
        q_table.add_column("", ratio=3)
        for outcome in report.queries:
            q = outcome.query
            when = f"\n[dim]true at {fmt_time(q.valid_at)}" + (f", known by {fmt_time(q.known_by)}" if q.known_by else ", known now") + "[/]"
            answer = Text()
            for i, a in enumerate(outcome.answers):
                if i:
                    answer.append("\n")
                answer.append_text(show_answer(a))
                answer.append(f"\n{a.explanation}", style="dim")
            if outcome.problems:
                answer.append("\n✗ " + "; ".join(outcome.problems), style="bold red")
            mark = Text("✓", style="bold green") if not outcome.problems else Text("✗", style="bold red")
            q_table.add_row(q.id, q.question + when, answer, mark)
        console.print(q_table)

    for problem in report.status_problems:
        console.print(f"[bold red]✗ {problem}")
    checks = (sum(1 for e in report.events if e.event.expect) + len(report.queries)
              + len(scenario.final_status))
    failed = len(report.problems())
    style = "bold green" if not failed else "bold red"
    console.print(f"\n[{style}]{checks - failed}/{checks} checks passed[/]")
    return 0 if not failed else 1


def cmd_ask(args) -> int:
    _, _, memory = _open()
    answers = memory.ask(args.tenant, args.entity, args.attribute, _scope(args.scope), valid_at=_when(args.at),
                         known_by=_when(args.known_by), member=args.member)
    if args.json:
        print(json.dumps([a.model_dump(mode="json") for a in answers], indent=2))
        return 0
    for a in answers:
        console.print(show_answer(a))
        console.print(f"  {a.explanation}", style="dim")
        for plan in a.plans:
            console.print(f"  plan: {plan.value} from {fmt_time(plan.effective)} ({plan.observation}, {plan.state})",
                          style="dim")
    return 0


def _interval_table(title: str, rows, show_known: bool) -> Table:
    table = Table(title=title, expand=True)
    columns = ("Valid from", "Valid until", "Value", "Support", "Copies / weak", "Known from", "Known until")
    for column in columns[: 7 if show_known else 5]:
        table.add_column(column)
    for r in rows:
        if r.status == "accepted":
            value = str(r.value)
            support = ", ".join(r.support)
        else:
            value = " vs ".join(str(a["value"]) for a in r.alternatives) + " (disputed)"
            support = "; ".join(f"{a['value']}: {', '.join(a['support'])}" for a in r.alternatives)
        start = fmt_time(r.start) + ("" if r.start_exact else f" (after {fmt_time(r.earliest_start)})" if r.earliest_start else " (observed)")
        cells = [start, fmt_time(r.end), value, support or "-", ", ".join(r.corroboration) or "-"]
        if show_known:
            cells += [fmt_time(r.known_from), fmt_time(r.known_to)]
        table.add_row(*cells)
    return table


def cmd_timeline(args) -> int:
    _, _, memory = _open()
    rows = memory.timeline(args.tenant, args.entity, args.attribute, _scope(args.scope), _when(args.known_by),
                           args.member or "")
    console.print(_interval_table(f"{args.entity} · {args.attribute}", rows, show_known=False))
    return 0


def cmd_evolution(args) -> int:
    _, _, memory = _open()
    rows = memory.evolution(args.tenant, args.entity, args.attribute, _scope(args.scope), _when(args.at),
                            args.member or "")
    console.print(_interval_table(f"What MemoryMesh believed about {args.at}", rows, show_known=True))
    return 0


def cmd_log(args) -> int:
    store, _, memory = _open()
    table = Table(expand=True, show_lines=True)
    for column, ratio in (("When", 12), ("Obs", 6), ("Decision", 10), ("Rule", 20), ("Reason", 60)):
        table.add_column(column, ratio=ratio)
    for d in memory.decisions(args.tenant):
        table.add_row(fmt_time(d["decided_at"]), d["observation_id"],
                      Text(d["action"].upper(), style=f"bold {COLORS[d['action']]}"), d["rule"], d["reason"])
    console.print(table)
    return 0


def cmd_db(args) -> int:
    from .store import SchemaError

    store = Store(connect())
    try:
        store.init_schema(reset=args.reset)
    except SchemaError as exc:
        console.print(Text(str(exc), style="red"))
        return 1
    console.print("schema reset and ready (extraction cache kept)" if args.reset else "schema ready")
    return 0


def _extractor(store: Store, pack):
    from .extract import Extractor
    from .llm import LocalLLM

    return Extractor(LocalLLM(), pack, cache=store)


def _show_extraction(extraction) -> None:
    origin = "cache" if extraction.cached else f"model, {extraction.latency_ms / 1000:.1f} s"
    console.print(f"[dim]{extraction.extractor} ({origin}; {extraction.prompt_tokens} prompt + "
                  f"{extraction.completion_tokens} output tokens)[/]")
    for c in extraction.claims:
        scope = ", ".join(f"{k}={v}" for k, v in c.scope.items())
        when = fmt_time(c.valid_from) + (" (effective)" if c.start_exact else " (observed)") if c.valid_from else "time of report"
        console.print(Text(f"  + {c.entity} · {c.attribute}{f' [{scope}]' if scope else ''} = {c.value}"
                           f"{'' if c.present else ' (removed)'} · {c.modality.value} · {when}", style="green"))
        console.print(Text(f'      "{c.evidence}"', style="dim"))
    for d in extraction.dropped:
        console.print(Text(f"  − dropped: {d.reason}: {d.fact.get('quote', '')!r}", style="yellow"))
    if not extraction.claims and not extraction.dropped:
        console.print("  (no facts for this domain)")


def cmd_extract(args) -> int:
    store = Store(connect())
    extractor = _extractor(store, _packs()[args.pack])
    reference = _when(args.reference) or datetime.now().astimezone()
    _show_extraction(extractor.extract(args.text, source_kind=args.source_kind, reference=reference))
    return 0


def cmd_ingest_text(args) -> int:
    store, engine, _ = _open()
    extractor = _extractor(store, engine.pack_for(args.tenant))
    result, extraction = engine.ingest_text(args.tenant, extractor, source=args.source, text=args.text,
                                            recorded_at=_when(args.at), reported_at=_when(args.reported_at))
    _show_extraction(extraction)
    for d in result.decisions:
        console.print(Text(d.action.value.upper(), style=f"bold {COLORS[d.action.value]}"), Text(d.reason))
        for a in d.affected:
            console.print(Text(f"    ↳ {a.observation_id}: {a.before} → {a.after}", style="dim"))
        for effect in d.effects:
            console.print(Text(f"    ⟶ {effect}", style="italic cyan"))
    if result.duplicate_of:
        console.print(f"duplicate of {result.duplicate_of}; nothing changed")
    return 0


def cmd_eval_extract(args) -> int:
    from .evaluate import evaluate, summarise

    store, engine, memory = _open()
    files = args.files or [*sorted((ROOT / "scenarios").glob("*.yaml")),
                           *sorted((ROOT / "scenarios" / "decisions").glob("*.yaml"))]
    reports = []
    table = Table(title="Free-text extraction against hand-written claims", expand=True)
    for column in ("Scenario", "Exact claims", "Recall", "Precision", "Field errors", "Same decisions",
                   "Answers", "Model calls"):
        table.add_column(column)
    for path in files:
        scenario = load_scenario(path)
        extractor = _extractor(store, engine.packs[scenario.pack])
        if args.no_cache:
            extractor.cache = None
        report = evaluate(engine, memory, extractor, scenario, tenant=f"eval-{scenario.scenario}")
        reports.append(report)
        table.add_row(scenario.scenario, f"{report.exact}/{report.gold_claims}",
                      f"{report.matched}/{report.gold_claims}", f"{report.matched}/{report.predicted_claims}",
                      ", ".join(f"{k} {v}" for k, v in report.field_errors.items()) or "-",
                      f"{report.decisions_same}/{report.decision_events}",
                      f"{report.queries_passed}/{report.queries}",
                      f"{report.extractions - report.cached} (+{report.cached} cached)")
        if args.details:
            for check in report.checks:
                console.print(Text(f"{scenario.scenario} {check.event}: {', '.join(check.problems)}\n"
                                   f"   gold {check.gold}\n   got  {check.got}", style="yellow"))
            for event, d in report.dropped:
                console.print(Text(f"{scenario.scenario} {event}: dropped ({d.reason}) {d.fact}", style="dim"))
            for line in report.decision_diffs + report.query_problems:
                console.print(Text(f"{scenario.scenario} {line}", style="red"))
    console.print(table)
    summary = summarise(reports)
    console.print(summary)
    if args.save:
        out = ROOT / "bench" / "results"
        out.mkdir(parents=True, exist_ok=True)
        target = out / f"extraction-{datetime.now():%Y%m%d-%H%M%S}.json"
        target.write_text(json.dumps(summary, indent=2))
        console.print(f"saved {target}")
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from .api import create_app

    console.print(f"MemoryMesh on http://{args.host}:{args.port}  (API reference: /docs)")
    # Open pages hold a live event stream that never ends by itself: on Ctrl+C, wait for it at most 2 seconds, then
    # close it (the pages notice, say so, and reconnect when the server is back).
    uvicorn.run(create_app(read_inbox=not args.no_reader), host=args.host, port=args.port, log_level="warning",
                timeout_graceful_shutdown=2)
    return 0


def cmd_mcp(args) -> int:
    from .mcp_server import main as serve_mcp

    serve_mcp(args.memory)
    return 0


def cmd_demo(args) -> int:
    from .api import DEMOS
    from .service import MeshService

    name = args.scenario or (args.memory if args.memory in DEMOS else "fleet")
    store = Store(connect())
    started = time.monotonic()
    result = MeshService(store, _packs()).load_scenario(args.memory, str(DEMOS[name]))
    failed = result["checks_failed"]
    console.print(f"memory {args.memory!r}: {result['observations']} observations from the {name} demo "
                  f"in {time.monotonic() - started:.0f} s; "
                  + ("all checks passed" if not failed else f"{len(failed)} checks failed"))
    for problem in failed:
        console.print(Text(problem, style="red"))
    return 1 if failed else 0


def _service():
    from .service import MeshService

    return MeshService(Store(connect()), _packs())


def _run_service(work) -> int:
    from .service import MeshError

    try:
        return work()
    except MeshError as exc:
        console.print(Text(f"{exc.message}. {exc.hint or ''}".strip(), style="red"))
        return 1


def cmd_question(args) -> int:
    def work() -> int:
        result = _service().ask(args.memory, args.question, model=not args.no_model)
        if args.json:
            print(json.dumps(result, indent=2, default=_json_default))
            return 0
        console.print(result["text"])
        read = result.get("understood")
        if read:
            context = ", ".join(f"{k} {v}" for k, v in read["context"].items())
            console.print(f"  read as {read['verb']}: {read['name'] or 'every subject'} · {read['label']}"
                          f"{' · ' + context if context else ''}{' (by the local model)' if read['via'] == 'model' else ''}",
                          style="dim")
        return 0

    return _run_service(work)


def _json_default(value):
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def cmd_export(args) -> int:
    def work() -> int:
        doc = _service().export(args.memory)
        out = Path(args.output or f"{args.memory}.memorymesh.json")
        out.write_text(json.dumps(doc, default=_json_default))
        console.print(f"memory {args.memory!r}: {doc['counts']['observations']} pieces of evidence written to {out}")
        return 0

    return _run_service(work)


def cmd_import(args) -> int:
    def work() -> int:
        doc = json.loads(Path(args.file).read_text())
        name = args.memory or doc.get("memory")
        started = time.monotonic()
        result = _service().import_memory(name, doc, replace=args.replace)
        console.print(f"memory {name!r}: rebuilt from {result['observations']} pieces of evidence "
                      f"({result['claims']} claims, {result['subjects']} subjects) in {time.monotonic() - started:.0f} s")
        return 0

    return _run_service(work)


def cmd_delete(args) -> int:
    def work() -> int:
        result = _service().delete(args.memory)
        console.print(f"memory {args.memory!r} deleted: {result['observations']} pieces of evidence, "
                      f"{result['claims']} claims")
        return 0

    return _run_service(work)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mm", description="MemoryMesh command line")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", help="run the HTTP API and the web UI")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8700)
    p.add_argument("--no-reader", action="store_true", help="do not read queued messages with the local model")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("mcp", help="run the MCP server on stdio for one memory")
    p.add_argument("--memory", default="fleet", help="memory (tenant) the tools work on")
    p.set_defaults(func=cmd_mcp)

    p = sub.add_parser("demo", help="load a demo: llamacpp (a year of llama.cpp), pytorch (a real bug hunt) or fleet (a week on call)")
    p.add_argument("--memory", default="fleet")
    p.add_argument("--scenario", choices=["fleet", "pytorch", "llamacpp"], help="default: the memory's name, else fleet")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("question", help="ask a memory a question in plain words")
    p.add_argument("question")
    p.add_argument("--memory", default="fleet")
    p.add_argument("--no-model", action="store_true", help="never ask the local model, even when the words are not enough")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_question)

    p = sub.add_parser("export", help="write a memory's sources, subjects and evidence to a file")
    p.add_argument("memory")
    p.add_argument("-o", "--output", help="default: <memory>.memorymesh.json")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("import", help="rebuild a memory from an export by replaying its evidence")
    p.add_argument("file")
    p.add_argument("--memory", help="name for the rebuilt memory (default: the exported name)")
    p.add_argument("--replace", action="store_true", help="replace a memory of that name")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("delete", help="delete a memory and everything in it")
    p.add_argument("memory")
    p.set_defaults(func=cmd_delete)

    p = sub.add_parser("init", help="create the database schema")
    p.add_argument("--reset", action="store_true",
                   help="drop stored memories and recreate the schema (keeps the extraction cache)")
    p.set_defaults(func=cmd_db)

    p = sub.add_parser("replay", help="replay a scenario and check its expectations")
    p.add_argument("file")
    p.add_argument("--tenant")
    p.set_defaults(func=cmd_replay)

    def key_args(p, at_required=False):
        p.add_argument("--tenant", required=True)
        p.add_argument("entity")
        p.add_argument("attribute")
        p.add_argument("--scope", nargs="*", metavar="KEY=VALUE")
        p.add_argument("--member")
        p.add_argument("--at", required=at_required, help="valid time (ISO 8601)")

    p = sub.add_parser("ask", help="what holds for an entity attribute")
    key_args(p)
    p.add_argument("--known-by", help="use only evidence recorded by this time (ISO 8601)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_ask)

    p = sub.add_parser("timeline", help="the accepted history of one key")
    key_args(p)
    p.add_argument("--known-by")
    p.set_defaults(func=cmd_timeline)

    p = sub.add_parser("evolution", help="how the belief about one instant changed over time")
    key_args(p, at_required=True)
    p.set_defaults(func=cmd_evolution)

    p = sub.add_parser("log", help="decision log of a tenant")
    p.add_argument("--tenant", required=True)
    p.set_defaults(func=cmd_log)

    p = sub.add_parser("extract", help="show the facts the local model extracts from a message")
    p.add_argument("text")
    p.add_argument("--pack", default="fleet-ops")
    p.add_argument("--source-kind", default="chat")
    p.add_argument("--reference", help="time the message was written (ISO 8601); default now")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("ingest-text", help="extract facts from a message and add them to memory")
    p.add_argument("--tenant", required=True)
    p.add_argument("--source", required=True, help="source id registered for the tenant")
    p.add_argument("--at", help="recorded time (ISO 8601); default now")
    p.add_argument("--reported-at")
    p.add_argument("text")
    p.set_defaults(func=cmd_ingest_text)

    p = sub.add_parser("eval-extract", help="measure extraction against the hand-written scenarios")
    p.add_argument("files", nargs="*")
    p.add_argument("--no-cache", action="store_true", help="call the model even for cached texts")
    p.add_argument("--details", action="store_true")
    p.add_argument("--save", action="store_true", help="write the summary to bench/results/")
    p.set_defaults(func=cmd_eval_extract)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
