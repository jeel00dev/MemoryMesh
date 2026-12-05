"""Baseline: find the stored fact, save the new statement as its newest version, newest wins.

This is the "match the fact, then version it" design, given every advantage:
  - perfect extraction: it reads the hand-written claims, not the text;
  - perfect matching: it finds the right fact by its exact key, no similarity search;
  - plans and hypotheticals are recognised and never become versions;
  - each version carries its effective date, so "what was true on day X" uses it;
  - derived facts are computed at read time from its own answer for the premise.
What it lacks is MemoryMesh's decision rules: links (amendments, retractions, copies),
source authority, disputes and missing context. Every scenario query is answered by
both and scored against the expected answer.

    uv run python bench/newest_wins.py
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from memorymesh.engine import Engine
from memorymesh.model import Modality, canonical_json
from memorymesh.policy import load_packs
from memorymesh.query import Memory
from memorymesh.scenario import QuerySpec, Scenario, load_scenario, run
from memorymesh.store import Store, connect

ROOT = Path(__file__).resolve().parents[2]
FILES = ["server-a.yaml", "brief-example.yaml", "decisions/authority.yaml", "decisions/context.yaml",
         "decisions/withdrawal.yaml"]


class NewestWins:
    def __init__(self, scenario: Scenario, pack):
        self.pack = pack
        self.versions: dict[tuple, list[tuple[datetime, datetime, object, str]]] = {}
        for event in sorted(scenario.events, key=lambda e: e.at):
            for c in event.claims:
                if c.modality in (Modality.PLANNED, Modality.HYPOTHETICAL):
                    continue
                many = pack.attribute(c.attribute).cardinality == "many"
                key = (c.entity, c.attribute, canonical_json(c.scope), str(c.value) if many else "")
                effective = c.valid_from or event.reported_at or event.at
                self.versions.setdefault(key, []).append((event.at, effective, c.present if many else c.value,
                                                          event.id))

    def value(self, key: tuple, valid_at: datetime, known_by: datetime | None):
        seen = [v for v in self.versions.get(key, [])
                if (known_by is None or v[0] <= known_by) and v[1] <= valid_at]
        return max(seen, key=lambda v: v[0])[2] if seen else None

    def answer(self, q: QuerySpec):
        """Returns ("accepted", value), ("unknown", None) or ("members", set)."""
        scope = canonical_json(q.scope)
        if q.expect.members is not None:
            members = {k[3] for k in self.versions if k[:3] == (q.entity, q.attribute, scope)
                       and self.value(k, q.valid_at, q.known_by) is True}
            return "members", members
        derivations = self.pack.derivations_to(q.attribute)
        if derivations:
            d = derivations[0]
            premise = self.value((q.entity, d.premise, scope, ""), q.valid_at, q.known_by)
            mapped = d.map.get(str(premise)) if premise is not None else None
            return ("accepted", mapped) if mapped is not None else ("unknown", None)
        v = self.value((q.entity, q.attribute, scope, q.member or ""), q.valid_at, q.known_by)
        return ("accepted", v) if v is not None else ("unknown", None)


def score(q: QuerySpec, got) -> str | None:
    e, (status, value) = q.expect, got
    if e.contexts:
        return f"should ask which environment ({e.contexts} answers); answered {value!r}"
    if e.members is not None:
        return None if value == set(e.members) else f"members {sorted(e.members)} expected, got {sorted(value)}"
    if e.status == "disputed":
        return f"should report the dispute {sorted(e.values or [])}; answered {value!r}"
    if e.status == "unknown":
        return None if status == "unknown" else f"should be unknown; answered {value!r}"
    return None if status == "accepted" and str(value) == str(e.value) else f"expected {e.value!r}, got {value!r}"


def main() -> None:
    packs = load_packs(ROOT / "scenarios" / "packs")
    store = Store(connect())
    engine, memory = Engine(store, packs), Memory(store, packs)
    totals = {"queries": 0, "engine": 0, "baseline": 0}
    for name in FILES:
        scenario = load_scenario(ROOT / "scenarios" / name)
        tenant = f"bench-newest-{scenario.scenario}"
        report = run(engine, memory, scenario, tenant=tenant)
        store.drop_tenant(tenant)
        engine_ok = {o.query.id: not o.problems for o in report.queries}
        baseline = NewestWins(scenario, packs[scenario.pack])
        print(f"\n{scenario.scenario}")
        for q in scenario.queries:
            problem = score(q, baseline.answer(q))
            totals["queries"] += 1
            totals["engine"] += engine_ok[q.id]
            totals["baseline"] += problem is None
            mark = "ok   " if problem is None else "WRONG"
            print(f"  {mark} {q.id:<22} {q.question[:58]:<58} {problem or ''}")
    print(f"\nMemoryMesh {totals['engine']}/{totals['queries']} · newest-wins with perfect matching "
          f"{totals['baseline']}/{totals['queries']}")


if __name__ == "__main__":
    main()
