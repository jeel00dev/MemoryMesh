"""Deterministic timeline computation for one key.

`compute(key, claims, spec)` turns the set of claims about one key into the
accepted history of that key, plus a status and reason for every claim. It is a
pure function of the claim *set* and the policy: the order in which evidence
arrived never changes the result. Arrival order only matters for the
bitemporal record of what MemoryMesh believed at each moment, which the store
keeps separately.

Semantics (documented in docs/architecture.md):

* A state claim asserts its value from its effective time (the anchor). The
  value persists until the next supported change, or until the claim's explicit
  end (valid_to).
* Claims anchored within the attribute's conflict window are simultaneous.
  Among simultaneous claims the highest authority wins; equal authority with
  different values is a dispute, never a silent "newest wins".
* A later anchor with a different value is a change, but only if its authority
  reaches the attribute's change threshold. Weaker evidence cannot move an
  accepted value; it is overruled and kept with its reason.
* Claims below the attribute's admission threshold never count as support. They
  corroborate when they agree and are rejected when they contradict.
* A copy (an observation that quotes another) adds no independent weight and
  shares the fate of its origin. An amendment supersedes the claims of the
  observation it amends. A retraction withdraws them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .model import (
    Alternative,
    Claim,
    ClaimStatus,
    Interval,
    Key,
    Modality,
    Timeline,
    canonical_json,
    same_value,
)
from .policy import AttributeSpec


@dataclass
class _Side:
    value: Any
    claims: list[Claim] = field(default_factory=list)


@dataclass
class _Open:
    """The interval being built during the sweep."""

    start: datetime
    status: str
    value: Any
    alternatives: dict[str, Alternative]
    support: list[str]
    start_exact: bool
    earliest_start: datetime | None
    end_by: datetime | None  # explicit end implied by the supporting claims
    last_seen: datetime  # latest anchor that asserted the current value(s)


def _fmt(t: datetime) -> str:
    return t.strftime("%d %b %Y %H:%M") if (t.hour or t.minute) else t.strftime("%d %b %Y")


def _sides(claims: list[Claim]) -> list[_Side]:
    sides: dict[str, _Side] = {}
    for c in claims:
        sides.setdefault(canonical_json(c.value), _Side(c.value)).claims.append(c)
    return list(sides.values())


def _end_by(claims: Iterable[Claim]) -> datetime | None:
    ends = [c.valid_to for c in claims]
    if not ends or any(e is None for e in ends):
        return None
    return max(ends)  # type: ignore[type-var]


def _origin(claim: Claim, by_obs: dict[str, list[Claim]]) -> Claim | None:
    """Follow quote links to the original claim with the same value, if any."""
    seen = {claim.id}
    current = claim
    origin = None
    while current.quotes_observation:
        match = next(
            (c for c in by_obs.get(current.quotes_observation, []) if same_value(c.value, current.value)),
            None,
        )
        if match is None or match.id in seen:
            break
        seen.add(match.id)
        origin = match
        current = match
    return origin


def compute(key: Key, claims: Iterable[Claim], spec: AttributeSpec) -> Timeline:
    claims = sorted(claims, key=lambda c: c.id)
    statuses: dict[str, tuple[ClaimStatus, str]] = {}
    by_obs: dict[str, list[Claim]] = {}
    for c in claims:
        by_obs.setdefault(c.observation_id, []).append(c)

    # 1. Withdrawn evidence and statements that never alter accepted state.
    live: list[Claim] = []
    for c in claims:
        if c.retracted_by:
            statuses[c.id] = (ClaimStatus.RETRACTED, f"withdrawn by its source in {c.retracted_by}")
        elif c.superseded_by:
            statuses[c.id] = (ClaimStatus.SUPERSEDED, f"amended by {c.superseded_by} from the same source")
        elif c.modality == Modality.PLANNED:
            statuses[c.id] = (ClaimStatus.PLAN, "a planned change; accepted state waits for evidence that it happened")
        elif c.modality == Modality.HYPOTHETICAL:
            statuses[c.id] = (ClaimStatus.HYPOTHETICAL, "hypothetical; does not alter accepted state")
        else:
            live.append(c)

    # 2. Copies carry no independent weight; they follow their origin.
    copies: dict[str, Claim] = {}
    originals: list[Claim] = []
    for c in live:
        origin = _origin(c, by_obs)
        if origin is not None:
            copies[c.id] = origin
        else:
            originals.append(c)

    admitted = [c for c in originals if c.authority >= spec.min_authority and c.anchor is not None]
    weak = [c for c in originals if c.authority < spec.min_authority and c.anchor is not None]
    for c in originals:
        if c.anchor is None:
            statuses[c.id] = (ClaimStatus.UNVERIFIED, "no effective time")

    # 3. Sweep the admitted anchors in effective-time order.
    window = spec.conflict_window_seconds
    ordered = sorted(admitted, key=lambda c: (c.anchor, -c.authority, c.id))
    groups: list[list[Claim]] = []
    for c in ordered:
        if groups and (c.anchor - groups[-1][0].anchor).total_seconds() <= window:  # type: ignore[operator]
            groups[-1].append(c)
        else:
            groups.append([c])

    intervals: list[Interval] = []
    current: _Open | None = None
    prev_last_seen: datetime | None = None

    def close(open_: _Open, end: datetime | None) -> Interval:
        nonlocal prev_last_seen
        prev_last_seen = open_.last_seen
        return Interval(
            start=open_.start,
            end=end,
            status=open_.status,
            value=open_.value if open_.status == "accepted" else None,
            alternatives=list(open_.alternatives.values()),
            support=list(open_.support),
            start_exact=open_.start_exact,
            earliest_start=open_.earliest_start,
        )

    def start(t: datetime, sides: list[_Side], authority: int, contiguous: bool) -> _Open:
        group_claims = [c for side in sides for c in side.claims]
        exact = any(c.start_exact for c in group_claims)
        earliest = None
        if not exact and intervals:
            earliest = prev_last_seen if contiguous else intervals[-1].end
        last_seen = max(c.anchor for c in group_claims)  # type: ignore[type-var]
        if len(sides) == 1:
            side = sides[0]
            for c in side.claims:
                statuses[c.id] = (ClaimStatus.ACCEPTED, "")
            return _Open(t, "accepted", side.value, {}, [c.id for c in side.claims], exact, earliest,
                         _end_by(side.claims), last_seen)
        alternatives = {canonical_json(s.value): Alternative(s.value, [c.id for c in s.claims]) for s in sides}
        for side in sides:
            others = [c.observation_id for s in sides if s is not side for c in s.claims]
            for c in side.claims:
                statuses[c.id] = (
                    ClaimStatus.DISPUTED,
                    f"conflicts with {', '.join(others)} for the same time at equal authority {authority}",
                )
        return _Open(t, "disputed", None, alternatives, [], exact, earliest, None, last_seen)

    def settle_lower(lower: list[Claim], open_: _Open, winners: list[Claim]) -> None:
        names = ", ".join(c.observation_id for c in winners)
        for c in lower:
            if open_.status == "accepted" and same_value(c.value, open_.value):
                statuses[c.id] = (ClaimStatus.ACCEPTED, "")
                open_.support.append(c.id)
            elif open_.status == "disputed" and canonical_json(c.value) in open_.alternatives:
                statuses[c.id] = (ClaimStatus.DISPUTED, "joins one side of an open dispute")
                open_.alternatives[canonical_json(c.value)].support.append(c.id)
            else:
                statuses[c.id] = (
                    ClaimStatus.OVERRULED,
                    f"{c.source_kind} (authority {c.authority}) is outweighed by {names} "
                    f"(authority {winners[0].authority}) for the same time",
                )

    for group in groups:
        t: datetime = group[0].anchor  # type: ignore[assignment]
        if current is not None and current.end_by is not None and current.end_by <= t:
            intervals.append(close(current, current.end_by))
            current = None

        top_authority = max(c.authority for c in group)
        top = [c for c in group if c.authority == top_authority]
        lower = [c for c in group if c.authority < top_authority]
        sides = _sides(top)

        if current is None:
            if top_authority < spec.establish_min:
                for c in group:
                    statuses[c.id] = (
                        ClaimStatus.UNVERIFIED,
                        f"authority {c.authority} is below the {spec.establish_min} needed to establish "
                        f"{key.attribute}; kept as an unverified report",
                    )
                continue
            contiguous = bool(intervals) and intervals[-1].end == t
            current = start(t, sides, top_authority, contiguous)
            settle_lower(lower, current, top)
            continue

        if current.status == "accepted":
            if len(sides) == 1 and same_value(sides[0].value, current.value):
                for c in top:
                    statuses[c.id] = (ClaimStatus.ACCEPTED, "")
                    current.support.append(c.id)
                    current.end_by = None if (current.end_by is None or c.valid_to is None) else max(
                        current.end_by, c.valid_to
                    )
                current.last_seen = max(current.last_seen, t)
                settle_lower(lower, current, top)
                continue
            if top_authority < spec.change_min:
                for c in group:
                    if same_value(c.value, current.value):
                        statuses[c.id] = (ClaimStatus.ACCEPTED, "")
                        current.support.append(c.id)
                    else:
                        statuses[c.id] = (
                            ClaimStatus.OVERRULED,
                            f"{c.source_kind} (authority {c.authority}) is below the {spec.change_min} needed "
                            f"to change {key.attribute}; accepted value {current.value} stands",
                        )
                continue
        else:  # an open dispute
            if top_authority < spec.change_min:
                for c in group:
                    side = current.alternatives.get(canonical_json(c.value))
                    if side is not None:
                        statuses[c.id] = (ClaimStatus.DISPUTED, "joins one side of an open dispute")
                        side.support.append(c.id)
                    else:
                        statuses[c.id] = (
                            ClaimStatus.OVERRULED,
                            f"{c.source_kind} (authority {c.authority}) is below the {spec.change_min} needed "
                            f"to settle the open dispute",
                        )
                continue
            if {canonical_json(s.value) for s in sides} == set(current.alternatives):
                for side in sides:
                    for c in side.claims:
                        statuses[c.id] = (ClaimStatus.DISPUTED, "repeats one side of an open dispute")
                        current.alternatives[canonical_json(side.value)].support.append(c.id)
                current.last_seen = max(current.last_seen, t)
                settle_lower(lower, current, top)
                continue

        # A supported change: close the running interval and open the next one.
        intervals.append(close(current, t))
        current = start(t, sides, top_authority, contiguous=True)
        settle_lower(lower, current, top)

    if current is not None:
        intervals.append(close(current, current.end_by))

    def interval_at(t: datetime) -> Interval | None:
        return next((iv for iv in intervals if iv.covers(t)), None)

    # 4. Evidence below the admission threshold corroborates or is rejected.
    for c in weak:
        iv = interval_at(c.anchor)  # type: ignore[arg-type]
        if iv is None:
            statuses[c.id] = (
                ClaimStatus.UNVERIFIED,
                f"no accepted value at {_fmt(c.anchor)}; authority {c.authority} is below the admission "  # type: ignore[arg-type]
                f"threshold {spec.min_authority}",
            )
        elif c.value is not None and any(same_value(c.value, v) for v in iv.values()):
            statuses[c.id] = (
                ClaimStatus.CORROBORATING,
                f"agrees, but authority {c.authority} is below the admission threshold {spec.min_authority}",
            )
            iv.corroboration.append(c.id)
        else:
            shown = iv.value if iv.status == "accepted" else " / ".join(str(v) for v in iv.values())
            statuses[c.id] = (
                ClaimStatus.REJECTED,
                f"contradicts accepted {shown}; {c.source_kind} (authority {c.authority}) is below the "
                f"admission threshold {spec.min_authority} for {key.attribute}",
            )

    # 5. Copies follow their origin.
    for copy_id, origin in copies.items():
        origin_status, _ = statuses[origin.id]
        if origin_status in (ClaimStatus.ACCEPTED, ClaimStatus.CORROBORATING, ClaimStatus.DISPUTED):
            statuses[copy_id] = (
                ClaimStatus.CORROBORATING,
                f"copy of {origin.observation_id}; counts as the same origin, not an independent confirmation",
            )
            iv = interval_at(origin.anchor) if origin.anchor else None  # type: ignore[arg-type]
            if iv is not None:
                iv.corroboration.append(copy_id)
        else:
            statuses[copy_id] = (origin_status, f"copy of {origin.observation_id}, which is {origin_status}")

    return Timeline(key=key, intervals=intervals, statuses=statuses)
