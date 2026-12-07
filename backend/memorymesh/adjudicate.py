"""Explain what one new claim did, as one of seven decisions.

The timeline engine already settled the state; this module names the change so
that a person (or an agent) can audit it. Every decision carries the identifier
of the rule that fired and a plain-language reason.

| Action      | Meaning                                                                 |
|-------------|-------------------------------------------------------------------------|
| record      | First accepted value for this key (or for an unknown period)            |
| corroborate | Agrees with accepted state; independent or a copy (copies add no weight) |
| replace     | The world changed: the old value becomes historical from the effective time |
| modify      | Belief revision: an amendment or stronger evidence corrects what we held |
| coexist     | Not a conflict: another context, a multi-valued attribute, or only a plan |
| reject      | Kept for audit but excluded: overruled, inadmissible, stale or withdrawn |
| defer       | Unresolved: equal-authority dispute, missing context, or unverified     |
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from .model import (
    Action,
    Claim,
    ClaimStatus,
    Decision,
    Interval,
    StatusChange,
    Timeline,
    same_value,
)
from .policy import AttributeSpec


def fmt_time(t: datetime | None) -> str:
    if t is None:
        return "open"
    day = f"{t:%a} {t.day} {t:%b %Y}"  # "Wed 2 Dec 2026", as the UI writes dates
    return f"{day} {t:%H:%M}" if (t.hour or t.minute) else day


def show(claim: Claim, spec: AttributeSpec) -> str:
    if spec.cardinality == "many":
        return f"{claim.key.member} ({'present' if claim.value else 'absent'})"
    return str(claim.value)


def show_value(value: Any) -> str:
    """A value as people read it: JSON spelling for booleans and null."""
    if isinstance(value, bool) or value is None:
        return json.dumps(value)
    return str(value)


def show_interval(iv: Interval | None) -> str:
    if iv is None:
        return "unknown"
    if iv.status == "accepted":
        return show_value(iv.value)
    return " vs ".join(show_value(a.value) for a in iv.alternatives) + " (disputed)"


def status_changes(exclude: str | None, before: Timeline, after: Timeline, claims: dict[str, Claim]) -> list[StatusChange]:
    """Claims (other than `exclude`) whose status differs between two timelines of one key."""
    changes: list[StatusChange] = []
    for claim_id, (status, reason) in sorted(after.statuses.items()):
        if claim_id == exclude:
            continue
        previous = before.status_of(claim_id)
        if previous != status:
            other = claims.get(claim_id)
            changes.append(StatusChange(claim_id, other.observation_id if other else "?",
                                        previous.value if previous else None, status.value, reason))
    return changes


def _late_note(claim: Claim) -> str:
    if claim.anchor is not None and claim.recorded_at - claim.anchor > timedelta(hours=24):
        return (
            f" Late evidence: recorded {fmt_time(claim.recorded_at)} but effective {fmt_time(claim.anchor)}, "
            f"so what MemoryMesh believed about that period has been revised; earlier answers stay reproducible."
        )
    return ""


def _counterpart(claim: Claim, superseded: list[Claim]) -> Claim:
    """The claim of the amended observation that this one replaces: same key, else same attribute and entity."""
    return next((o for o in superseded if o.key == claim.key),
                next((o for o in superseded if (o.key.entity, o.key.attribute) == (claim.key.entity, claim.key.attribute)),
                     superseded[0]))


def _amendment_diff(claim: Claim, superseded: list[Claim], spec: AttributeSpec) -> str:
    if not superseded:
        return "replaces an earlier version from the same source"
    old = _counterpart(claim, superseded)
    parts: list[str] = []
    if old.key != claim.key:
        parts.append(f"context {old.key.label()} → {claim.key.label()}")
    if not same_value(old.value, claim.value):
        parts.append(f"value {show(old, spec)} → {show(claim, spec)}")
    if old.valid_from != claim.valid_from:
        parts.append(f"effective time {fmt_time(old.valid_from)} → {fmt_time(claim.valid_from)}")
    if old.valid_to != claim.valid_to:
        parts.append(f"end {fmt_time(old.valid_to)} → {fmt_time(claim.valid_to)}")
    return "; ".join(parts) if parts else "content unchanged"


def classify(
    claim: Claim,
    before: Timeline,
    after: Timeline,
    spec: AttributeSpec,
    claims: dict[str, Claim],
    *,
    neighbours: list[tuple[str, Any]] | None = None,
    superseded: list[Claim] | None = None,
) -> Decision:
    """Classify the effect of `claim`.

    `neighbours` lists values held by the same entity and attribute under other
    contexts (or, for multi-valued attributes, the other members present) at the
    claim's effective time. `superseded` lists the claims this claim's
    observation amends.
    """
    status = after.status_of(claim.id)
    detail = after.reason_of(claim.id)
    affected = status_changes(claim.id, before, after, claims)
    anchor = claim.anchor

    def decide(action: Action, rule: str, reason: str) -> Decision:
        return Decision(action, rule, reason, claim.id, claim.observation_id, claim.key, affected)

    current = before.at(anchor) if anchor else None

    if status == ClaimStatus.SUPERSEDED:
        return decide(Action.REJECT, "D-REJECT-SUPERSEDED", f"Already superseded: {detail}.")
    if status == ClaimStatus.RETRACTED:
        return decide(Action.REJECT, "D-REJECT-RETRACTED", f"Already withdrawn: {detail}.")
    if status == ClaimStatus.PLAN:
        when = f" effective {fmt_time(anchor)}" if anchor else ""
        return decide(
            Action.COEXIST,
            "D-COEXIST-PLAN",
            f"Planned change to {show(claim, spec)}{when}. A plan is not evidence that the change happened; "
            f"the accepted value stays {show_interval(current)} until it is confirmed.",
        )
    if status == ClaimStatus.HYPOTHETICAL:
        return decide(Action.COEXIST, "D-COEXIST-HYPOTHETICAL",
                      "Hypothetical statement; recorded without changing accepted state.")
    if superseded and status in (ClaimStatus.ACCEPTED, ClaimStatus.DISPUTED, ClaimStatus.CORROBORATING):
        revised = []
        for old in superseded or []:
            if old.key == claim.key and old.anchor is not None:
                was, now = before.at(old.anchor), after.at(old.anchor)
                if show_interval(was) != show_interval(now):
                    revised.append(f"{fmt_time(old.anchor)} now resolves to {show_interval(now)} "
                                   f"(was {show_interval(was)})")
        consequence = "; ".join(revised) if revised else (
            f"from {fmt_time(anchor)} the value is {show_interval(after.at(anchor) if anchor else None)}")
        return decide(
            Action.MODIFY,
            "D-MODIFY-AMENDMENT",
            f"Amends {claim.amends_observation} from the same source: {_amendment_diff(claim, superseded or [], spec)}. "
            f"Belief revised: {consequence}. The superseded version stays in the history.",
        )
    if status == ClaimStatus.REJECTED:
        return decide(Action.REJECT, "D-REJECT-AUTHORITY", f"Rejected: {detail}.")
    if status == ClaimStatus.OVERRULED:
        return decide(Action.REJECT, "D-REJECT-OVERRULED", f"Overruled: {detail}.")
    if status == ClaimStatus.UNVERIFIED:
        return decide(Action.DEFER, "D-DEFER-UNVERIFIED",
                      f"Not enough authority to act on: {detail}. Waiting for an authoritative source.")
    if status == ClaimStatus.DISPUTED:
        return decide(
            Action.DEFER,
            "D-DEFER-DISPUTE",
            f"Dispute: {detail}. Both sides are kept and cited; nothing is overwritten. "
            f"To settle it, record a fresh observation from a source with authority of at least {spec.change_min}.",
        )
    if status == ClaimStatus.CORROBORATING:
        rule = "D-CORROBORATE-COPY" if detail.startswith("copy of") else "D-CORROBORATE-WEAK"
        return decide(Action.CORROBORATE, rule, f"Corroborates {show_interval(current)}: {detail}.")

    # The claim is accepted support for the timeline.
    overruled_now = [c for c in affected if c.after == ClaimStatus.OVERRULED.value
                     and c.before in (ClaimStatus.ACCEPTED.value, ClaimStatus.DISPUTED.value)]
    if overruled_now:
        names = ", ".join(c.observation_id for c in overruled_now)
        return decide(
            Action.MODIFY,
            "D-MODIFY-OVERRIDE",
            f"Corrects what was believed for {fmt_time(anchor)}: {show_interval(current)} → {show(claim, spec)}. "
            f"{claim.source_kind} (authority {claim.authority}) outweighs {names}, which stays on record as overruled.",
        )

    if current is not None and current.status == "disputed":
        sides = " vs ".join(show_value(a.value) for a in current.alternatives)
        return decide(
            Action.REPLACE,
            "D-REPLACE-SETTLES-DISPUTE",
            f"Settles the dispute ({sides}) from {fmt_time(anchor)}: {show(claim, spec)} "
            f"from {claim.source_kind} (authority {claim.authority}). The disputed period stays on record."
            + _late_note(claim),
        )

    if spec.cardinality == "many":
        member = claim.key.member
        present_before = current is not None and current.status == "accepted" and current.value is True
        others = [str(v) for _, v in (neighbours or [])]
        if claim.value is True:
            if present_before:
                return decide(Action.CORROBORATE, "D-CORROBORATE-INDEPENDENT",
                              f"Confirms {member} is present; independent support from {claim.source_kind}.")
            if others:
                return decide(
                    Action.COEXIST,
                    "D-COEXIST-MULTIVALUE",
                    f"Adds {member} alongside {', '.join(others)}: {claim.key.attribute} holds several values, "
                    f"so this is not a contradiction.",
                )
            return decide(Action.RECORD, "D-RECORD", f"Records {member} as present from {fmt_time(anchor)}.")
        if present_before:
            return decide(Action.REPLACE, "D-REPLACE-REMOVAL",
                          f"{member} removed from {fmt_time(anchor)}; its earlier presence stays in the history."
                          + _late_note(claim))
        return decide(Action.RECORD, "D-RECORD", f"Records {member} as absent from {fmt_time(anchor)}.")

    if current is None:
        if before.empty:
            different = [(label, v) for label, v in (neighbours or []) if not same_value(v, claim.value)]
            if different:
                where = "; ".join(f"{label} is {v}" for label, v in different)
                return decide(
                    Action.COEXIST,
                    "D-COEXIST-SCOPE",
                    f"Looks like a contradiction but applies to a different context: {where}. "
                    f"Both stay valid in their own context.",
                )
            return decide(Action.RECORD, "D-RECORD",
                          f"First evidence for this key: {show(claim, spec)} from {fmt_time(anchor)}.")
        return decide(Action.RECORD, "D-RECORD-HISTORY",
                      f"Fills in {show(claim, spec)} for a period that had no accepted value, from {fmt_time(anchor)}.")

    if same_value(current.value, claim.value):
        return decide(
            Action.CORROBORATE,
            "D-CORROBORATE-INDEPENDENT",
            f"Independent confirmation of {current.value} from {claim.source_kind} (authority {claim.authority}).",
        )
    after_iv = after.at(anchor) if anchor else None
    if after_iv is not None and after_iv.start_exact:
        timing = f"effective {fmt_time(after_iv.start)}"
    elif after_iv is not None:
        timing = (f"observed at {fmt_time(after_iv.start)}; the change happened after "
                  f"{fmt_time(after_iv.earliest_start)}" if after_iv.earliest_start else
                  f"observed at {fmt_time(after_iv.start)}")
    else:
        timing = f"from {fmt_time(anchor)}"
    return decide(
        Action.REPLACE,
        "D-REPLACE-CHANGE",
        f"{current.value} → {show(claim, spec)} ({timing}), from {claim.source_kind} "
        f"(authority {claim.authority} ≥ change threshold {spec.change_min}). {current.value} is now historical, "
        f"not deleted." + _late_note(claim),
    )
