"""The HTTP API and the MCP server speak the same five verbs over the flagship demo."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from memorymesh.api import create_app
from memorymesh.mcp_server import build_server

MEMORY = "api-fleet"
PROD = "env:prod"
WED_NOON, WED_EVENING = "2026-12-02T12:00:00Z", "2026-12-02T18:00:00Z"
FRI_NOON = "2026-12-04T12:00:00Z"


@pytest.fixture(scope="module")
def client(dsn):
    with TestClient(create_app(dsn=dsn, read_inbox=False)) as c:
        loaded = c.post(f"/v1/memories/{MEMORY}/demo").json()
        assert loaded["checks_failed"] == [] and loaded["observations"] == 22
        yield c


def test_catalog_lists_subjects_sources_vocabulary_and_open_questions(client):
    catalog = client.get(f"/v1/{MEMORY}/catalog").json()
    assert len(catalog["subjects"]) == 10
    assert {s["id"] for s in catalog["sources"]} >= {"deploy", "chat", "wiki"}
    assert "runtime.python_eol" in {a["name"] for a in catalog["attributes"]}
    (question,) = catalog["questions"]
    assert question["entity"] == "edge-01" and "env" in question["question"]


def test_recall_answers_with_both_clocks(client):
    def recall(**params):
        r = client.get(f"/v1/{MEMORY}/recall", params={"entity": "pay-api-01", "attribute": "runtime.default_python",
                                                       "context": PROD, **params})
        assert r.status_code == 200, r.text
        (answer,) = r.json()["answers"]
        return answer

    then = recall(true_at=WED_NOON, known_at=WED_EVENING)
    now = recall(true_at=WED_NOON)
    assert (then["value"], [e["observation"] for e in then["evidence"]]) == ("3.12", ["E09"])
    assert (now["value"], [e["observation"] for e in now["evidence"]]) == ("3.10", ["E01"])
    assert "E10" in [e["observation"] for e in then["copies_and_weak"]]


def test_why_returns_the_decisions_behind_an_answer(client):
    r = client.get(f"/v1/{MEMORY}/why", params={"entity": "batch-01", "attribute": "runtime.python_eol",
                                                 "context": PROD}).json()
    (trail,) = r["trails"]
    assert trail["answer"]["value"] is True and trail["derived_from"][0]["attribute"] == "runtime.default_python"
    assert [d["rule"] for d in trail["decisions"]][-2:] == ["D-REPLACE-CHANGE", "D-MODIFY-RETRACTION"]


def test_history_holds_every_belief_on_both_axes_and_all_evidence(client):
    h = client.get(f"/v1/{MEMORY}/history", params={"entity": "pay-api-01", "attribute": "runtime.default_python",
                                                     "context": PROD}).json()
    statuses = {e["observation"]: e["status"] for e in h["evidence"]}
    assert statuses["E09"] == "superseded" and statuses["E13"] == "accepted" and statuses["E02"] == "plan"
    closed = [b for b in h["beliefs"] if b["known_to"] is not None]
    assert closed, "the belief revised by the amendment is kept, with the time it stopped being held"


def test_which_answers_the_fleet_question_at_any_two_times(client):
    def eol(**params):
        r = client.get(f"/v1/{MEMORY}/which", params={"attribute": "runtime.python_eol", "value": "true",
                                                       "context": PROD, **params})
        assert r.status_code == 200, r.text
        return sorted(s["entity"] for s in r.json()["subjects"])

    assert eol() == ["batch-01", "ledger-db-01"]
    assert eol(true_at=FRI_NOON, known_at=FRI_NOON) == ["ledger-db-01"]  # before the batch receipt was withdrawn
    assert eol(true_at="2026-11-30T12:00:00Z", known_at="2026-11-30T12:00:00Z") == [
        "batch-01", "ledger-db-01", "pay-api-01", "pay-api-02"]


def test_remember_decides_typed_facts_and_queues_text(client):
    fact = {"entity": "auth-01", "attribute": "runtime.default_python", "value": "3.11", "context": {"env": "prod"},
            "kind": "observed"}
    r = client.post(f"/v1/{MEMORY}/remember", json={"source": "probe-eu1", "id": "api-probe-1", "facts": [fact]})
    assert r.status_code == 200 and r.json()["decisions"][0]["action"] == "corroborate"
    again = client.post(f"/v1/{MEMORY}/remember", json={"source": "probe-eu1", "id": "api-probe-1", "facts": [fact]})
    assert again.json()["duplicate_of"] == "api-probe-1" and again.json()["decisions"] == []

    queued = client.post(f"/v1/{MEMORY}/remember", json={"source": "chat", "text": "cache-01 prod is on 3.12 now"})
    assert queued.status_code == 202
    item = client.get(f"/v1/{MEMORY}/inbox/{queued.json()['inbox']}").json()
    assert item["status"] == "queued" and item["text"].startswith("cache-01")


def test_activity_counts_evidence_and_decisions_per_day(client):
    days = client.get(f"/v1/{MEMORY}/activity").json()["days"]
    counts = client.get(f"/v1/{MEMORY}/catalog").json()["counts"]
    assert [d["day"] for d in days] == sorted(d["day"] for d in days)
    assert sum(d["evidence"] for d in days) == counts["observations"]
    assert sum(sum(d["decisions"].values()) for d in days) == counts["decisions"]
    assert days[0]["day"] == "2026-11-30" and days[0]["decisions"]["record"] >= 10
    assert len(client.get(f"/v1/{MEMORY}/activity", params={"days": 2}).json()["days"]) == 2


def test_graph_links_sources_to_subjects_by_status(client):
    g = client.get(f"/v1/{MEMORY}/graph").json()
    assert len(g["subjects"]) == 10 and {s["id"] for s in g["sources"]} >= {"deploy", "probe-eu1", "wiki"}
    links = {(link["source"], link["entity"]): link for link in g["links"]}
    assert len(links) == len(g["links"])
    assert links[("probe-eu1", "search-01")]["statuses"] == {"disputed": 1}
    assert links[("deploy", "pay-api-01")]["statuses"] == {"accepted": 1, "superseded": 1}
    assert links[("chat", "edge-01")]["statuses"].get("needs_scope") == 1
    assert all(link["claims"] == sum(link["statuses"].values()) for link in g["links"])


def test_lineage_and_ledger(client):
    g = client.get(f"/v1/{MEMORY}/lineage", params={"entity": "pay-api-01"}).json()
    kinds = {e["kind"] for e in g["edges"]}
    assert {"said", "states", "quotes", "amends", "derives"} <= kinds
    assert any(c["attribute"] == "runtime.python_eol" for c in g["conclusions"])
    ledger = client.get(f"/v1/{MEMORY}/ledger", params={"limit": 3}).json()["decisions"]
    assert len(ledger) == 3 and ledger[0]["seq"] > ledger[-1]["seq"]


@pytest.mark.parametrize(("path", "params", "status", "code"), [
    ("/v1/nobody/catalog", {}, 404, "unknown_tenant"),
    (f"/v1/{MEMORY}/recall", {"entity": "pay-api-01", "attribute": "runtime.colour"}, 422, "unknown_attribute"),
    (f"/v1/{MEMORY}/recall", {"entity": "pay-api-01", "attribute": "runtime.default_python", "true_at": "soonish"},
     422, "bad_time"),
])
def test_errors_say_what_went_wrong_and_what_to_do(client, path, params, status, code):
    r = client.get(path, params=params)
    assert r.status_code == status
    assert r.json()["error"]["code"] == code and r.json()["error"]["message"]


def test_mcp_tools_mirror_the_api(client, dsn):
    server = build_server(MEMORY, dsn)

    async def call(name, args):
        return (await server.call_tool(name, args)).structured_content

    async def scenario():
        tools = {t.name for t in await server.list_tools()}
        assert tools == {"catalog", "remember", "recall", "why", "history", "which"}
        eol = await call("which", {"attribute": "runtime.python_eol", "value": True, "context": {"env": "prod"}})
        assert sorted(s["entity"] for s in eol["subjects"]) == ["batch-01", "ledger-db-01"]
        answer = (await call("recall", {"entity": "search-01", "attribute": "runtime.default_python",
                                        "context": {"env": "prod"}, "true_at": "2026-12-03T15:00:00Z"}))["answers"][0]
        assert answer["status"] == "disputed" and {a["value"] for a in answer["alternatives"]} == {"3.11", "3.12"}
        with pytest.raises(ToolError, match="not part of the fleet-ops domain"):
            await server.call_tool("recall", {"entity": "search-01", "attribute": "runtime.colour"})

    asyncio.run(scenario())
