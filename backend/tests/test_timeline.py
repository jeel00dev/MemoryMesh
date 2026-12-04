"""Pure tests of the timeline engine and the decision classifier (no database)."""

from __future__ import annotations

import itertools
from datetime import datetime, timezone

from memorymesh.adjudicate import classify
from memorymesh.derive import derive
from memorymesh.model import Action, Claim, ClaimStatus, Key, Modality
from memorymesh.policy import AttributeSpec, Derivation
from memorymesh.timeline import compute

KEY = Key.make("server-a", "runtime.default_python", {"env": "prod"})
SPEC = AttributeSpec(
    scope_dims=["env"], min_authority=20, establish_min=30, change_min=70, conflict_window_seconds=300
)
AUTH = {"deploy_receipt": 90, "inventory_scan": 80, "runtime_probe": 80, "ticket": 40, "chat": 30, "wiki": 10}


def t(day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(2026, 3, day, hour, minute, tzinfo=timezone.utc)


def claim(obs: str, value: str, at: datetime, kind: str, *, exact: bool = True, recorded: datetime | None = None,
          modality: Modality = Modality.OBSERVED, quotes: str | None = None, amends: str | None = None,
          valid_to: datetime | None = None, key: Key = KEY) -> Claim:
    return Claim(
        id=f"{obs}#1", observation_id=obs, source_id=f"src-{obs}", source_kind=kind, key=key, value=value,
        modality=modality, valid_from=at, valid_to=valid_to, start_exact=exact, authority=AUTH[kind],
        recorded_at=recorded or at, quotes_observation=quotes, amends_observation=amends,
    )


def replay(claims: list[Claim], spec: AttributeSpec = SPEC):
    """Apply claims one at a time, as the engine does, returning each decision and the final timeline."""
    seen: list[Claim] = []
    decisions = []
    for c in claims:
        before = compute(KEY, seen, spec)
        superseded = []
        if c.amends_observation:
            for other in seen:
                if other.observation_id == c.amends_observation:
                    other.superseded_by = c.observation_id
                    superseded.append(other)
        seen.append(c)
        after = compute(KEY, seen, spec)
        decisions.append(classify(c, before, after, spec, {x.id: x for x in seen}, superseded=superseded))
    return decisions, compute(KEY, seen, spec)


def server_a() -> list[Claim]:
    return [
        claim("E1", "3.10", t(1), "inventory_scan", recorded=t(1, 9)),
        claim("E3", "3.12", t(5), "ticket", modality=Modality.PLANNED, recorded=t(3, 11)),
        claim("E4", "3.12", t(5), "deploy_receipt", recorded=t(7, 10)),
        claim("E5", "3.12", t(5), "wiki", quotes="E4", recorded=t(8, 9)),
        claim("E6", "3.12", t(6), "deploy_receipt", amends="E4", recorded=t(9, 9)),
        claim("E7", "3.11", t(10, 12), "runtime_probe", exact=False, recorded=t(10, 12, 1)),
        claim("E8", "3.12", t(10, 12), "runtime_probe", exact=False, recorded=t(10, 12, 2)),
    ]


def test_server_a_decisions_and_final_timeline():
    decisions, final = replay(server_a())
    assert [d.action for d in decisions] == [
        Action.RECORD, Action.COEXIST, Action.REPLACE, Action.CORROBORATE, Action.MODIFY, Action.REPLACE, Action.DEFER,
    ]
    assert [(iv.start, iv.end, iv.status, iv.value) for iv in final.intervals] == [
        (t(1), t(6), "accepted", "3.10"),
        (t(6), t(10, 12), "accepted", "3.12"),
        (t(10, 12), None, "disputed", None),
    ]
    dispute = final.intervals[-1]
    assert {a.value: a.support for a in dispute.alternatives} == {"3.11": ["E7#1"], "3.12": ["E8#1"]}
    assert dispute.earliest_start == t(6)  # the probes only bound when the change happened
    assert final.status_of("E4#1") == ClaimStatus.SUPERSEDED
    assert final.status_of("E5#1") == ClaimStatus.SUPERSEDED  # a copy shares its origin's fate
    assert final.status_of("E3#1") == ClaimStatus.PLAN


def test_result_does_not_depend_on_arrival_order():
    claims = server_a()
    replay(claims)  # sets the amendment flag on E4, as the ingest layer does
    reference = compute(KEY, claims, SPEC)
    for order in itertools.islice(itertools.permutations(claims), 0, 5040, 97):
        again = compute(KEY, list(order), SPEC)
        assert [iv.signature() for iv in again.intervals] == [iv.signature() for iv in reference.intervals]
        assert again.statuses == reference.statuses


def test_copy_adds_no_independent_weight():
    _, final = replay([
        claim("E4", "3.12", t(5), "deploy_receipt"),
        claim("E5", "3.12", t(5), "wiki", quotes="E4"),
    ])
    (iv,) = final.intervals
    assert iv.support == ["E4#1"] and iv.corroboration == ["E5#1"]


def test_weaker_source_cannot_move_an_accepted_value():
    decisions, final = replay([
        claim("E4", "3.12", t(5), "deploy_receipt"),
        claim("C1", "3.10", t(8), "chat", modality=Modality.REPORTED),
    ])
    assert decisions[-1].action == Action.REJECT and decisions[-1].rule == "D-REJECT-OVERRULED"
    assert [(iv.value, iv.end) for iv in final.intervals] == [("3.12", None)]


def test_inadmissible_source_rejected_when_contradicting_and_corroborates_when_agreeing():
    decisions, final = replay([
        claim("E4", "3.12", t(5), "deploy_receipt"),
        claim("W1", "3.10", t(8), "wiki", modality=Modality.REPORTED),
        claim("W2", "3.12", t(8), "wiki", modality=Modality.REPORTED),
    ])
    assert [d.rule for d in decisions[1:]] == ["D-REJECT-AUTHORITY", "D-CORROBORATE-WEAK"]
    assert final.intervals[0].support == ["E4#1"]


def test_low_authority_alone_is_unverified():
    decisions, final = replay([claim("W1", "3.10", t(8), "wiki", modality=Modality.REPORTED)])
    assert decisions[0].action == Action.DEFER and final.intervals == []


def test_stronger_simultaneous_evidence_overrides_and_is_a_modification():
    decisions, final = replay([
        claim("C1", "3.10", t(8, 10), "chat", modality=Modality.REPORTED),
        claim("S1", "3.12", t(8, 10, 2), "inventory_scan"),  # within the 5-minute conflict window
    ])
    assert decisions[1].action == Action.MODIFY and decisions[1].rule == "D-MODIFY-OVERRIDE"
    assert final.status_of("C1#1") == ClaimStatus.OVERRULED
    assert [iv.value for iv in final.intervals] == ["3.12"]


def test_independent_agreement_is_corroboration():
    decisions, final = replay([
        claim("E1", "3.10", t(1), "inventory_scan"),
        claim("P1", "3.10", t(4), "runtime_probe", exact=False),
    ])
    assert decisions[1].rule == "D-CORROBORATE-INDEPENDENT"
    assert final.intervals[0].support == ["E1#1", "P1#1"]


def test_fresh_authoritative_observation_settles_a_dispute():
    decisions, final = replay(server_a() + [claim("E9", "3.12", t(11), "inventory_scan")])
    assert decisions[-1].rule == "D-REPLACE-SETTLES-DISPUTE"
    assert [(iv.status, iv.value) for iv in final.intervals[-2:]] == [("disputed", None), ("accepted", "3.12")]


def test_explicit_end_leaves_later_time_unknown():
    _, final = replay([claim("E1", "3.10", t(1), "inventory_scan", valid_to=t(4))])
    assert final.at(t(3)).value == "3.10" and final.at(t(5)) is None


def test_derivation_is_certain_only_when_every_alternative_agrees():
    r1 = Derivation(id="R1", target="build.wheel_tag", premise="runtime.default_python", map={"3.10": "cp310"})
    general = Derivation(id="R2", target="build.wheel_tag", premise="runtime.default_python",
                         map={"3.10": "cp310", "3.11": "cp311", "3.12": "cp312"})
    _, final = replay(server_a())
    (only,) = derive([(r1, KEY, final.intervals)])
    assert (only.start, only.end, only.value) == (t(1), t(6), "cp310")  # nothing justified under the dispute
    tags = derive([(general, KEY, final.intervals)])
    assert [(iv.status, iv.value) for iv in tags] == [("accepted", "cp310"), ("accepted", "cp312"), ("disputed", None)]
    assert {a.value for a in tags[-1].alternatives} == {"cp311", "cp312"}
