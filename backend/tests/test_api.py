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


def test_activity_breaks_each_day_down_by_source_and_by_kind_of_subject(client):
    days = client.get(f"/v1/{MEMORY}/activity", params={"days": 400}).json()["days"]
    counts = client.get(f"/v1/{MEMORY}/catalog").json()["counts"]
    assert all(sum(d["sources"].values()) == d["evidence"] for d in days)
    assert sum(sum(d["kinds"].values()) for d in days) == counts["claims"]
    assert days[0]["sources"] == {"chat": 1, "inventory": 1, "tickets": 2} and days[0]["kinds"] == {"server": 16}


def test_map_holds_each_fact_once_and_every_other_claim_with_its_state(client):
    m = client.get(f"/v1/{MEMORY}/map").json()
    counts = client.get(f"/v1/{MEMORY}/catalog").json()["counts"]
    # every claim either backs a fact held now or is a node of its own
    assert sum(f["support"] for f in m["facts"]) + len(m["items"]) == counts["claims"]
    assert sum(s["observations"] for s in m["sources"]) == counts["observations"]
    facts = {f["id"]: f for f in m["facts"]}
    items = {(i["entity"], i["source"], i["state"]): i for i in m["items"]}
    # the receipt its source amended is corrected; the value the upgrade replaced is past; a plan stays a plan
    assert items[("pay-api-01", "deploy", "corrected")]["fact"] in facts
    assert items[("pay-api-01", "inventory", "past")]["value"] == "3.10"
    assert items[("pay-api-01", "tickets", "planned")]["value"] == "3.12"
    assert ("batch-01", "deploy", "withdrawn") in items and ("edge-02", "wiki", "rejected") in items
    # a report that leaves out the environment waits for it, and belongs to no fact yet
    assert items[("edge-01", "chat", "needs_context")]["fact"] is None
    # the probes disagreed until a receipt settled it: both sides point at the fact, which the receipt alone backs now
    sides = [i for i in m["items"] if i["entity"] == "search-01" and i["state"] == "disputed"]
    assert {i["value"] for i in sides} == {"3.11", "3.12"} and len({i["fact"] for i in sides}) == 1
    settled = facts[sides[0]["fact"]]
    assert settled["status"] == "accepted" and settled["value"] == "3.12" and settled["sources"] == ["deploy"]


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


def test_ledger_pages_back_and_filters_on_the_server(client):
    everything = client.get(f"/v1/{MEMORY}/ledger", params={"limit": 500}).json()
    total = len(everything["decisions"])
    assert sum(everything["counts"].values()) == total
    first = client.get(f"/v1/{MEMORY}/ledger", params={"limit": 10}).json()["decisions"]
    second = client.get(f"/v1/{MEMORY}/ledger", params={"limit": 10, "before": first[-1]["seq"]}).json()["decisions"]
    seqs = [d["seq"] for d in first + second]
    assert seqs == sorted(seqs, reverse=True) and len(set(seqs)) == 20
    assert seqs == [d["seq"] for d in everything["decisions"][:20]]
    held = client.get(f"/v1/{MEMORY}/ledger", params={"action": "defer,reject", "limit": 500}).json()["decisions"]
    assert held and {d["action"] for d in held} <= {"defer", "reject"}
    assert len(held) == everything["counts"].get("defer", 0) + everything["counts"].get("reject", 0)
    about = client.get(f"/v1/{MEMORY}/ledger", params={"q": "edge-01", "limit": 500}).json()["decisions"]
    assert about and all(d["fact"]["entity"] == "edge-01" for d in about)
    # each decision carries the value its claim stated
    assert any(d.get("value") == "3.12" for d in first + second)


def test_catalog_and_graph_carry_subject_types_and_attribute_labels(client):
    catalog = client.get(f"/v1/{MEMORY}/catalog").json()
    assert {s["type"] for s in catalog["subjects"]} == {"server"}
    labels = {a["name"]: a["label"] for a in catalog["attributes"]}
    assert labels["runtime.default_python"] == "Default Python"
    graph = client.get(f"/v1/{MEMORY}/graph").json()
    assert {s["type"] for s in graph["subjects"]} == {"server"}


def test_unverified_facts_say_why_and_an_amendment_answers_an_open_question(client):
    name = "api-codebase"
    created = client.post("/v1/memories", json={"tenant": name, "domain": "codebase", "replace": True, "sources": {
        "reading": {"kind": "code_reading"}, "tracker": {"kind": "issue_tracker"}}})
    assert created.status_code == 200, created.text
    # Reading the source is not enough to say a build is affected: kept, but unverified.
    client.post(f"/v1/{name}/remember", json={"source": "reading", "facts": [
        {"entity": "bug-4", "attribute": "bug.reproduces", "value": "wrong result", "context": {"torch": "2.11.0"}}]})
    # A report that leaves out the version is a question, until the same source amends it.
    asked = client.post(f"/v1/{name}/remember", json={"source": "tracker", "id": "post", "facts": [
        {"entity": "bug-5", "attribute": "bug.reproduces", "value": "wrong result and crash"}]}).json()
    assert asked["decisions"][0]["action"] == "defer"
    assert len(client.get(f"/v1/{name}/catalog").json()["questions"]) == 1
    client.post(f"/v1/{name}/remember", json={"source": "tracker", "amends": "post", "facts": [
        {"entity": "bug-5", "attribute": "bug.reproduces", "value": "wrong result and crash", "context": {"torch": "2.16.0"}}]})
    catalog = client.get(f"/v1/{name}/catalog").json()
    assert catalog["questions"] == []
    facts = {(s["entity"], f["attribute"], tuple(f["context"].values())): f for s in catalog["subjects"] for f in s["facts"]}
    unverified = facts[("bug-4", "bug.reproduces", ("2.11.0",))]
    assert unverified["status"] == "unknown" and unverified["pending"] == "unverified"
    assert facts[("bug-5", "bug.reproduces", ("2.16.0",))]["value"] == "wrong result and crash"


def test_demo_endpoint_names_its_demos(client):
    r = client.post("/v1/memories/elsewhere/demo", params={"scenario": "nope"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "unknown_demo"


def test_graph_relations_follow_references_members_and_scope_references(client):
    name = "api-codebase-relations"
    created = client.post("/v1/memories", json={"tenant": name, "domain": "codebase", "replace": True, "sources": {
        "tracker": {"kind": "issue_tracker"}, "fuzz": {"kind": "fuzzer"}, "notes": {"kind": "agent_notes"}}})
    assert created.status_code == 200, created.text
    client.post(f"/v1/{name}/remember", json={"source": "tracker", "facts": [
        {"entity": "#101", "attribute": "issue.state", "value": "open"},
        {"entity": "bug-1", "attribute": "bug.issue", "value": "#101"}]})
    client.post(f"/v1/{name}/remember", json={"source": "fuzz", "facts": [
        {"entity": "cmp-a", "attribute": "campaign.state", "value": "finished"},
        {"entity": "cmp-a", "attribute": "campaign.findings", "value": "bug-1"},
        {"entity": "torch.roll", "attribute": "op.verdict", "value": "mismatch", "context": {"check": "cmp-a"}}]})
    graph = client.get(f"/v1/{name}/graph", params={"links": "false"}).json()
    assert graph["links"] == []
    found = {(r["from"], r["to"], r["attribute"]): r for r in graph["relations"]}
    assert found[("bug-1", "#101", "bug.issue")]["relation"] == "filed"
    assert found[("cmp-a", "bug-1", "campaign.findings")]["relation"] == "finding"
    checked = found[("torch.roll", "cmp-a", "op.verdict")]
    assert checked["relation"] == "checked" and checked["value"] == "mismatch"
    catalog = client.get(f"/v1/{name}/catalog").json()
    assert catalog["domain"]["map"]["frame_by"] == {"op": "prefix"}
    specs = {a["name"]: a for a in catalog["attributes"]}
    assert specs["bug.issue"]["ref"] == "issue" and specs["op.verdict"]["scope_refs"] == {"check": "campaign"}
