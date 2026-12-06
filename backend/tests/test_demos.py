"""The two large demos replay with every expected answer. They take one to two minutes, so they run on request:

    MM_DEMOS=1 uv run pytest tests/test_demos.py
"""

from __future__ import annotations

import os

import pytest

from memorymesh.scenario import load_scenario, run

from .conftest import SCENARIOS

pytestmark = pytest.mark.skipif(os.environ.get("MM_DEMOS") != "1", reason="set MM_DEMOS=1 to replay the large demos")


@pytest.mark.parametrize("name", ["pytorch-bughunt", "platform-month"])
def test_demo_replays_with_its_expected_answers(mesh, tenant, name):
    engine, memory = mesh
    report = run(engine, memory, load_scenario(SCENARIOS / f"{name}.yaml"), tenant=tenant)
    assert report.ok, "\n".join(report.problems())
