"""The story of one fact in a few plain sentences, written from its history by rules (no language model).

What holds now and on whose word, what it was before, plans that have not happened, what was set aside and why,
and whether it is still fresh. `tell` returns the text, for agents, and the same text in parts (plain text, values,
sources, dates) so an interface can set values as chips.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .adjudicate import show_value
from .policy import AttributeSpec


def _day(t: datetime) -> str:
    return f"{t.day} {t:%b %Y}"


def _every(window: str) -> str:
    """'7d' as 'every 7 days'."""
    n, unit = int(window[:-1]), {"m": "minute", "h": "hour", "d": "day", "w": "week"}[window[-1]]
    return f"every {unit}" if n == 1 else f"every {n} {unit}s"


def _names(names: list[str], limit: int = 2) -> list[str]:
    unique = list(dict.fromkeys(names))
    return unique[:limit] + ([f"{len(unique) - limit} more"] if len(unique) > limit else [])


class _Story:
    def __init__(self) -> None:
        self.parts: list[dict[str, str]] = []

    def text(self, s: str) -> None:
        if self.parts and "t" in self.parts[-1]:
            self.parts[-1]["t"] += s
        else:
            self.parts.append({"t": s})

    def value(self, v: Any) -> None:
        self.parts.append({"v": v if isinstance(v, str) else show_value(v)})

    def source(self, names: list[str]) -> None:
        shown = _names(names)
        for i, name in enumerate(shown):
            if i:
                self.text(" and " if i == len(shown) - 1 else ", ")
            self.parts.append({"s": name})

    def date(self, t: datetime) -> None:
        self.parts.append({"d": _day(t)})

    def done(self) -> dict[str, Any]:
        text = "".join(p.get("t") or p.get("v") or p.get("s") or p.get("d") or "" for p in self.parts)
        return {"text": text.strip(), "parts": self.parts}


def tell(history: dict[str, Any], spec: AttributeSpec, now: datetime, answer: dict[str, Any] | None = None) -> dict[str, Any]:
    story = _Story()
    member = history["fact"].get("member")
    shown = (lambda v: "holds" if v is True else "no longer holds") if member else (lambda v: v)
    current = sorted((b for b in history["beliefs"] if b["known_to"] is None), key=lambda b: b["from"])
    holding = next((b for b in current if b["from"] <= now and (b["to"] is None or b["to"] > now)), None)
    evidence = history["evidence"]

    # What holds now.
    if holding is None:
        weak = [e for e in evidence if e["status"] == "unverified"]
        plans = [e for e in evidence if e["status"] == "plan"]
        if weak:
            story.text("No answer yet: only weak reports so far, from ")
            story.source([e["source_name"] for e in weak])
            story.text(". Nothing strong enough has confirmed them. ")
        elif plans:
            story.text("No answer yet: only plans so far. ")
        else:
            story.text("Nothing holds now. ")
    elif holding["status"] == "accepted":
        support = [e for e in reversed(evidence)
                   if e["status"] in ("accepted", "corroborating") and e["value"] == holding["value"]]
        story.value(shown(holding["shown"] if not member else holding["value"]))
        story.text(" since ")
        story.date(holding["from"])
        if support:
            story.text(", per ")
            story.source([e["source_name"] for e in support])
        story.text(". ")
    else:
        sides: dict[str, list[dict[str, Any]]] = {}
        for e in evidence:
            if e["status"] == "disputed":
                sides.setdefault(show_value(e["value"]), []).append(e)
        values = list(sides)[:3]
        weight = max((c["authority"] for cs in sides.values() for c in cs), default=None)
        sources = {c["source_name"] for cs in sides.values() for c in cs}
        story.text("Disputed since ")
        story.date(holding["from"])
        if len(sources) == 1:  # one source contradicting itself: say so once
            story.text(f": {len(values)} readings from ")
            story.source(list(sources))
            story.text(" disagree, ")
            for i, value in enumerate(values):
                if i:
                    story.text(" and " if i == len(values) - 1 else ", ")
                story.value(value if not member else shown(sides[value][0]["value"]))
        else:
            story.text(": ")
            for i, value in enumerate(values):
                if i:
                    story.text("; ")
                story.source([c["source_name"] for c in sides[value]])
                story.text(" says ")
                story.value(value if not member else shown(sides[value][0]["value"]))
        story.text(f", at equal weight{f' {weight}' if weight is not None else ''}. ")

    # What it was before.
    prior = [b for b in current if b["status"] == "accepted" and holding is not None and b["to"] is not None
             and b["to"] <= holding["from"]][::-1]
    if prior:
        story.text("Before that ")
        story.value(shown(prior[0]["shown"] if not member else prior[0]["value"]))
        story.text(", from ")
        story.date(prior[0]["from"])
        if len(prior) > 2:
            story.text(f"; {len(prior) + 1} values in all since ")
            story.date(current[0]["from"])
        elif len(prior) == 2:
            story.text(", and ")
            story.value(shown(prior[1]["shown"] if not member else prior[1]["value"]))
            story.text(" before it")
        story.text(". ")

    # A change that was announced in advance.
    if holding is not None and holding["status"] == "accepted":
        announced = [e for e in evidence if e["kind"] == "planned" and e["value"] == holding["value"]
                     and e["recorded_at"] < holding["from"]]
        if announced:
            first = min(announced, key=lambda e: e["recorded_at"])
            story.text("It was announced in advance by ")
            story.source([first["source_name"]])
            story.text(" on ")
            story.date(first["recorded_at"])
            story.text(". ")

    # Plans that have not happened.
    plans = [e for e in evidence if e["status"] == "plan" and (e["true_from"] is None or e["true_from"] > now)]
    if plans:
        p = plans[-1]
        story.text("A plan from ")
        story.source([p["source_name"]])
        story.text(" says ")
        story.value(shown(p["value"]))
        if p["true_from"]:
            story.text(" from ")
            story.date(p["true_from"])
        story.text("; plans never change what holds. ")

    # What was set aside, and why.
    aside = [e for e in evidence if e["status"] in ("rejected", "overruled")]
    if aside:
        weak = [e for e in aside if "below" in (e["reason"] or "")]
        word = "report was" if len(aside) == 1 else "reports were"
        story.text(f"{len(aside)} other {word} set aside (")
        story.source([e["source_name"] for e in aside])
        if weak and len(weak) == len(aside):
            story.text(f"): their weight is below the {spec.change_min} needed to change it. ")
        else:
            story.text("), outweighed by stronger evidence. ")
    gone = [e for e in evidence if e["status"] in ("superseded", "retracted")]
    if gone:
        story.text(f"{len(gone)} {'was' if len(gone) == 1 else 'were'} later corrected or withdrawn by {'its source' if len(gone) == 1 else 'their sources'}. ")

    # Whether it is still fresh.
    if answer and answer.get("confirm_every") and answer.get("confirmed"):
        confirmed = answer["confirmed"]
        if answer.get("stale"):
            story.text("Not confirmed since ")
            story.date(confirmed)
            story.text(f"; it should be confirmed {_every(spec.stale_after)}. ")
        else:
            story.text("Last confirmed ")
            story.date(confirmed)
            story.text(". ")

    if history["derived"]:
        story.text("Worked out by a rule from what it follows from. ")
    return story.done()
