"""`mm`: replay scenarios and question MemoryMesh from the terminal."""

from __future__ import annotations

import argparse
import json
import os
import sys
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
    store = Store(connect())
    store.init_schema()
    console.print("schema ready")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mm", description="MemoryMesh command line")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the database schema").set_defaults(func=cmd_db)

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

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
