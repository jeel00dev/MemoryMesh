"""Every scenario file replays with exactly the expected decisions, answers and statuses."""

from __future__ import annotations

import pytest

from memorymesh.scenario import load_scenario, run

from .conftest import SCENARIOS

# The two large demos (generated from real logs and from a simulated organisation) replay in tests/test_demos.py.
DEMOS = {"pytorch-bughunt", "platform-month"}
FILES = [p for p in sorted(SCENARIOS.glob("*.yaml")) if p.stem not in DEMOS] + sorted((SCENARIOS / "decisions").glob("*.yaml"))


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_scenario_replays_as_expected(mesh, tenant, path):
    engine, memory = mesh
    report = run(engine, memory, load_scenario(path), tenant=tenant)
    assert report.ok, "\n".join(report.problems())


def test_every_decision_rule_is_exercised(mesh, tenant):
    engine, memory = mesh
    rules: set[str] = set()
    for i, path in enumerate(FILES):
        report = run(engine, memory, load_scenario(path), tenant=f"{tenant}-{i}")
        rules |= {d.rule for e in report.events for d in e.result.decisions}
    expected = {
        "D-RECORD", "D-CORROBORATE-INDEPENDENT", "D-CORROBORATE-COPY", "D-CORROBORATE-WEAK",
        "D-REPLACE-CHANGE", "D-REPLACE-SETTLES-DISPUTE", "D-REPLACE-REMOVAL",
        "D-MODIFY-AMENDMENT", "D-MODIFY-OVERRIDE", "D-MODIFY-RETRACTION",
        "D-COEXIST-SCOPE", "D-COEXIST-PLAN", "D-COEXIST-MULTIVALUE",
        "D-REJECT-AUTHORITY", "D-REJECT-OVERRULED", "D-REJECT-SUPERSEDED",
        "D-DEFER-DISPUTE", "D-DEFER-UNVERIFIED", "D-DEFER-SCOPE",
    }
    assert expected <= rules, f"never exercised: {sorted(expected - rules)}"
