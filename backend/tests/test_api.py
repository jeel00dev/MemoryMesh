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
        assert tools == {"catalog", "remember", "recall", "why", "history", "which", "ask", "changes"}
        asked = await call("ask", {"question": "Which prod servers run an end-of-life Python?"})
        assert asked["verb"] == "which" and len(asked["result"]["subjects"]) == 2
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


# --------------------------------------------------------------- 0.7: ask, settle, export, import, delete
def test_ask_reads_plain_questions_into_the_verbs(client):
    def ask(q):
        r = client.get(f"/v1/{MEMORY}/ask", params={"q": q, "model": False})
        assert r.status_code == 200, r.text
        return r.json()

    now = ask("What Python does pay-api-01 run in production?")
    read = now["understood"]
    assert (now["verb"], read["entity"], read["attribute"], read["context"]) == \
        ("recall", "pay-api-01", "runtime.default_python", {"env": "prod"})
    direct = client.get(f"/v1/{MEMORY}/recall", params={"entity": "pay-api-01", "attribute": "runtime.default_python",
                                                         "context": PROD}).json()
    assert now["result"]["answers"][0]["value"] == direct["answers"][0]["value"]
    assert now["text"].startswith("pay-api-01 · Default Python (prod): ")

    then = ask("What was the default Python of pay-api-01 in prod on 2 December 12:00?")
    assert then["understood"]["true_at"].startswith(WED_NOON[:16]) and then["result"]["answers"][0]["value"] == "3.10"

    fleet = ask("Which prod servers run an end-of-life Python?")
    assert fleet["verb"] == "which" and sorted(s["entity"] for s in fleet["result"]["subjects"]) == ["batch-01", "ledger-db-01"]

    why = ask("Why is batch-01 on an end-of-life Python?")
    assert why["verb"] == "why" and why["understood"]["attribute"] == "runtime.python_eol"

    changed = ask("How did the default Python of search-01 in prod change?")
    held = sorted((b for b in changed["result"]["beliefs"] if b["known_to"] is None and b["status"] == "accepted"),
                  key=lambda b: b["from"])
    assert changed["verb"] == "history" and [b["shown"] for b in held] == ["3.11", "3.12"]

    lost = ask("What is the weather on Mars?")
    assert lost["understood"] is None and lost["text"]
    r = client.get(f"/v1/{MEMORY}/ask", params={"q": "  "})
    assert r.status_code == 422 and r.json()["error"]["code"] == "empty_question"


def test_settle_decides_a_dispute_confirms_a_report_and_answers_a_question(client):
    name = "api-settle"
    created = client.post("/v1/memories", json={"tenant": name, "domain": "fleet-ops", "replace": True, "sources": {
        "eu": {"kind": "runtime_probe", "name": "Probe EU"}, "us": {"kind": "runtime_probe", "name": "Probe US"}}})
    assert created.status_code == 200, created.text
    fact = {"entity": "web-01", "attribute": "runtime.default_python", "context": {"env": "prod"},
            "since": "2026-12-01T10:00:00Z"}
    client.post(f"/v1/{name}/remember", json={"source": "eu", "id": "eu-1", "facts": [{**fact, "value": "3.11"}]})
    client.post(f"/v1/{name}/remember", json={"source": "us", "id": "us-1", "facts": [{**fact, "value": "3.12"}]})

    def answer():
        r = client.get(f"/v1/{name}/recall", params={"entity": "web-01", "attribute": "runtime.default_python",
                                                      "context": PROD}).json()
        return r["answers"][0]

    assert answer()["status"] == "disputed"
    settled = client.post(f"/v1/{name}/settle", json={"entity": "web-01", "attribute": "runtime.default_python",
                                                       "context": {"env": "prod"}, "value": "3.12",
                                                       "note": "Checked on the host."})
    assert settled.status_code == 200, settled.text
    after = answer()
    assert (after["status"], after["value"], after["since"][:16]) == ("accepted", "3.12", "2026-12-01T10:00")
    assert {e["source_name"] for e in after["evidence"]} == {"You", "Probe US"}
    history = client.get(f"/v1/{name}/history", params={"entity": "web-01", "attribute": "runtime.default_python",
                                                         "context": PROD}).json()
    assert {e["observation"]: e["status"] for e in history["evidence"]}["eu-1"] == "overruled"

    # An open question: the report left out its environment; the answer amends it and keeps its source and weight.
    asked = client.post(f"/v1/{name}/remember", json={"source": "us", "id": "no-env", "facts": [
        {"entity": "web-03", "attribute": "runtime.default_python", "value": "3.13"}]}).json()
    assert asked["decisions"][0]["action"] == "defer"
    (question,) = client.get(f"/v1/{name}/catalog").json()["questions"]
    wrong = client.post(f"/v1/{name}/settle", json={"claim": question["claim"], "context": {"region": "eu"}})
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "bad_context"
    answered = client.post(f"/v1/{name}/settle", json={"claim": question["claim"], "context": {"env": "staging"}})
    assert answered.status_code == 200, answered.text
    catalog = client.get(f"/v1/{name}/catalog").json()
    assert catalog["questions"] == []
    web3 = client.get(f"/v1/{name}/recall", params={"entity": "web-03", "attribute": "runtime.default_python",
                                                     "context": "env:staging"}).json()["answers"][0]
    assert web3["value"] == "3.13" and {e["source_name"] for e in web3["evidence"]} == {"Probe US"}

    # A derived fact is settled through what it follows from; a claim that is no question says so.
    derived = client.post(f"/v1/{name}/settle", json={"entity": "web-01", "attribute": "runtime.python_eol",
                                                       "context": {"env": "prod"}, "value": True})
    assert derived.status_code == 422 and derived.json()["error"]["code"] == "derived"
    again = client.post(f"/v1/{name}/settle", json={"claim": question["claim"], "context": {"env": "prod"}})
    assert again.status_code == 409 and again.json()["error"]["code"] == "not_a_question"


def test_settle_confirms_an_unverified_report(client):
    name = "api-settle-code"
    client.post("/v1/memories", json={"tenant": name, "domain": "codebase", "replace": True,
                                      "sources": {"reading": {"kind": "code_reading"}}})
    client.post(f"/v1/{name}/remember", json={"source": "reading", "facts": [
        {"entity": "bug-4", "attribute": "bug.reproduces", "value": "wrong result", "context": {"torch": "2.11.0"}}]})
    params = {"entity": "bug-4", "attribute": "bug.reproduces", "context": "torch:2.11.0"}
    assert client.get(f"/v1/{name}/recall", params=params).json()["answers"][0]["status"] != "accepted"
    r = client.post(f"/v1/{name}/settle", json={"entity": "bug-4", "attribute": "bug.reproduces",
                                                 "context": {"torch": "2.11.0"}, "value": "wrong result"})
    assert r.status_code == 200, r.text
    confirmed = client.get(f"/v1/{name}/recall", params=params).json()["answers"][0]
    assert (confirmed["status"], confirmed["value"]) == ("accepted", "wrong result")


def test_export_import_rebuilds_the_same_memory_and_delete_removes_it(client):
    doc = client.get(f"/v1/memories/{MEMORY}/export").json()
    assert doc["format"] == "memorymesh.export" and len(doc["observations"]) == doc["counts"]["observations"] > 20
    copy = "api-fleet-copy"
    r = client.post(f"/v1/memories/{copy}/import", json=doc, params={"replace": True})
    assert r.status_code == 200, r.text

    def facts(memory):
        catalog = client.get(f"/v1/{memory}/catalog").json()
        return {(s["entity"], f["attribute"], tuple(sorted(f["context"].items())), f.get("member")):
                (f["status"], f["value"], f["since"], f["evidence"]) for s in catalog["subjects"] for f in s["facts"]}

    def decisions(memory):
        rows = client.get(f"/v1/{memory}/ledger", params={"limit": 500}).json()["decisions"]
        return sorted((d["observation"], d["claim"] or "", d["action"], d["rule"], d["at"]) for d in rows)

    assert facts(copy) == facts(MEMORY) and decisions(copy) == decisions(MEMORY)
    assert client.post(f"/v1/memories/{copy}/import", json=doc).json()["error"]["code"] == "exists"
    assert client.post("/v1/memories/Bad Name/import", json=doc).json()["error"]["code"] == "bad_name"
    assert client.post("/v1/memories/other/import", json={"format": "x"}).json()["error"]["code"] == "bad_export"

    gone = client.delete(f"/v1/memories/{copy}")
    assert gone.status_code == 200 and gone.json()["deleted"] == copy
    assert client.get(f"/v1/{copy}/catalog").json()["error"]["code"] == "unknown_tenant"
    assert client.delete(f"/v1/memories/{copy}").status_code == 404


# ------------------------------------------------------- 0.8: freshness, time travel, changes, timeline
FRESH = "api-fresh"


@pytest.fixture(scope="module")
def fresh(client):
    """A probe reports web-01's Python on 1 November; the pack wants it confirmed every 3 days."""
    client.post("/v1/memories", json={"tenant": FRESH, "domain": "fleet-ops", "replace": True,
                                      "sources": {"probe": {"kind": "runtime_probe", "name": "Probe"},
                                                  "other": {"kind": "runtime_probe", "name": "Second probe"}}})

    def remember(at, value, source="probe", entity="web-01"):
        r = client.post(f"/v1/{FRESH}/remember", json={
            "source": source, "recorded_at": at, "facts": [{"entity": entity, "attribute": "runtime.default_python",
                                                             "value": value, "context": {"env": "prod"}, "since": at}]})
        assert r.status_code == 200, r.text
        return r.json()

    remember("2026-11-01T10:00:00Z", "3.12")
    return remember


def _fact(catalog, entity="web-01"):
    (subject,) = [s for s in catalog["subjects"] if s["entity"] == entity]
    (f,) = [f for f in subject["facts"] if f["attribute"] == "runtime.default_python"]
    return f


def test_a_fact_goes_stale_when_nothing_confirms_it_in_time(client, fresh):
    day2 = _fact(client.get(f"/v1/{FRESH}/catalog", params={"at": "2026-11-02T12:00:00Z"}).json())
    assert (day2["confirmed"][:16], day2["confirm_every"], day2["stale"]) == ("2026-11-01T10:00", "3d", None)
    day6 = _fact(client.get(f"/v1/{FRESH}/catalog", params={"at": "2026-11-06T12:00:00Z"}).json())
    assert day6["stale"][:16] == "2026-11-04T10:00" and day6["value"] == "3.12"  # stale, still the answer
    answer = client.get(f"/v1/{FRESH}/recall", params={"entity": "web-01", "attribute": "runtime.default_python",
                                                        "context": PROD, "true_at": "2026-11-06T12:00:00Z"}).json()
    assert answer["answers"][0]["stale"][:10] == "2026-11-04"
    asked = client.get(f"/v1/{FRESH}/ask", params={"q": "What Python did web-01 run in prod on 6 November 12:00?",
                                                    "model": False}).json()
    assert "Not confirmed since 1 Nov 2026" in asked["text"]
    # Before any evidence the memory held nothing; a fresh reading makes it fresh again.
    empty = client.get(f"/v1/{FRESH}/catalog", params={"at": "2026-10-01T00:00:00Z"}).json()
    assert empty["subjects"] == [] and empty["counts"]["observations"] == 0
    fresh("2026-11-05T10:00:00Z", "3.12")
    again = _fact(client.get(f"/v1/{FRESH}/catalog", params={"at": "2026-11-06T12:00:00Z"}).json())
    assert again["confirmed"][:10] == "2026-11-05" and again["stale"] is None


def test_changes_between_two_moments(client, fresh):
    fresh("2026-11-10T10:00:00Z", "3.13")
    fresh("2026-11-12T10:00:00Z", "3.13", entity="web-02")
    fresh("2026-11-12T10:00:00Z", "3.11", source="other", entity="web-02")  # equal weight, same time: a dispute
    r = client.get(f"/v1/{FRESH}/changes", params={"since": "2026-11-09T00:00:00Z", "until": "2026-11-13T00:00:00Z"}).json()
    kinds = {(c["kind"], c["fact"]["entity"]) for c in r["changes"]}
    assert ("changed", "web-01") in kinds and ("disputed", "web-02") in kinds
    (changed,) = [c for c in r["changes"] if c["kind"] == "changed"]
    assert (changed["before"]["shown"], changed["after"]["shown"]) == ("3.12", "3.13")
    assert r["counts"]["changed"] == 1
    first = client.get(f"/v1/{FRESH}/changes", params={"since": "2026-10-31T00:00:00Z", "until": "2026-11-02T00:00:00Z"}).json()
    # the reading, and the conclusion derived from it
    assert {(c["kind"], c["fact"]["entity"], c["fact"]["attribute"]) for c in first["changes"]} == \
        {("new", "web-01", "runtime.default_python"), ("new", "web-01", "runtime.python_eol")}
    assert client.get(f"/v1/{FRESH}/changes").status_code == 422  # since is required


def test_timeline_has_points_and_moments(client, fresh):
    t = client.get(f"/v1/{FRESH}/timeline").json()
    assert t["start"][:10] == "2026-11-01" and t["points"] and t["points"][-1]["at"] >= t["points"][0]["at"]
    assert all({"facts", "disputed", "evidence", "changes"} <= set(p) for p in t["points"])
    assert any(m["label"] == "Default Python" for m in t["moments"])


def test_ledger_until_a_moment(client, fresh):
    rows = client.get(f"/v1/{FRESH}/ledger", params={"until": "2026-11-02T00:00:00Z", "limit": 50}).json()["decisions"]
    assert rows and all(d["at"] <= "2026-11-02T00:00:00Z" for d in rows)


def test_ask_ranks_a_numeric_fact_over_the_context_left_open(client):
    name = "api-rank"
    client.post("/v1/memories", json={"tenant": name, "domain": "oss", "replace": True,
                                      "sources": {"bench": {"kind": "benchmark", "name": "llama-bench runs"}}})
    for backend, tps in (("cpu", 20.1), ("cuda", 138.6), ("metal", 85.6)):
        r = client.post(f"/v1/{name}/remember", json={"source": "bench", "facts": [
            {"entity": "llama.cpp", "attribute": "bench.tokens_per_s", "value": tps,
             "context": {"backend": backend, "model": "Qwen3-30B-A3B Q8_0"}}]})
        assert r.status_code == 200, r.text
    fast = client.get(f"/v1/{name}/ask", params={"q": "Which backend is fastest for Qwen3-30B?", "model": False}).json()
    assert fast["verb"] == "rank" and fast["understood"]["context"] == {"model": "Qwen3-30B-A3B Q8_0"}
    assert [a["fact"]["context"]["backend"] for a in fast["result"]["answers"]] == ["cuda", "metal", "cpu"]
    assert fast["text"].startswith("Fastest (Qwen3-30B-A3B Q8_0): cuda, 138.6.")
    slow = client.get(f"/v1/{name}/ask", params={"q": "Which backend is slowest for Qwen3-30B?", "model": False}).json()
    assert slow["result"]["answers"][0]["fact"]["context"]["backend"] == "cpu"


def test_withdrawing_your_settlement_reopens_the_dispute(client):
    name = "api-undo"
    client.post("/v1/memories", json={"tenant": name, "domain": "fleet-ops", "replace": True,
                                      "sources": {"eu": {"kind": "runtime_probe"}, "us": {"kind": "runtime_probe"}}})
    for source, value in (("eu", "3.11"), ("us", "3.12")):
        client.post(f"/v1/{name}/remember", json={"source": source, "facts": [
            {"entity": "web-01", "attribute": "runtime.default_python", "value": value, "context": {"env": "prod"},
             "since": "2026-12-01T10:00:00Z"}]})
    params = {"entity": "web-01", "attribute": "runtime.default_python", "context": PROD}
    settled = client.post(f"/v1/{name}/settle", json={"entity": "web-01", "attribute": "runtime.default_python",
                                                        "context": {"env": "prod"}, "value": "3.12"}).json()
    assert client.get(f"/v1/{name}/recall", params=params).json()["answers"][0]["status"] == "accepted"
    undo = client.post(f"/v1/{name}/remember", json={"source": "you", "retracts": settled["observation"], "text": "Withdrawn."})
    assert undo.status_code == 200 and undo.json()["decisions"][0]["rule"] == "D-MODIFY-RETRACTION"
    assert client.get(f"/v1/{name}/recall", params=params).json()["answers"][0]["status"] == "disputed"
    # settling the same way again after an undo is a new check, not a repeat of the withdrawn one
    again = client.post(f"/v1/{name}/settle", json={"entity": "web-01", "attribute": "runtime.default_python",
                                                      "context": {"env": "prod"}, "value": "3.12"}).json()
    assert again["observation"] != settled["observation"] and again["decisions"]
    assert client.get(f"/v1/{name}/recall", params=params).json()["answers"][0]["value"] == "3.12"

