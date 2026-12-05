"""Derived conclusions whose dependencies are captured by construction.

A derivation rule reads one premise attribute and produces a target attribute on
the same entity and scope (for example: default interpreter -> wheel tag). Because
the rule declares what it reads, MemoryMesh knows exactly which conclusions to
recompute when a premise changes: no dependency is ever inferred from text, so
none can be silently missed.

Under an unresolved premise, a conclusion is justified only if it holds for
every alternative (a "certain answer"). Otherwise the conclusion is reported as
disputed, or as no conclusion at all when no alternative justifies one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .model import Alternative, Interval, Key, canonical_json
from .policy import Derivation


def conclusion(derivation: Derivation, value: Any) -> Any:
    """What `derivation` concludes from a premise value, or None."""
    key = value if isinstance(value, str) else canonical_json(value)
    return derivation.map.get(key)


@dataclass
class _Segment:
    start: datetime
    end: datetime | None
    # derived value (canonical) -> (value, premise claim ids); value None means "no conclusion"
    options: dict[str, tuple[Any, list[str]]]
    certain: bool
    justification: list[dict[str, Any]]
    start_exact: bool
    earliest_start: datetime | None


@dataclass
class _Span:
    start: datetime
    end: datetime | None
    options: dict[str, tuple[Any, list[str]]] = field(default_factory=dict)
    certain: bool = True
    justification: list[dict[str, Any]] = field(default_factory=list)
    start_exact: bool = True
    earliest_start: datetime | None = None


def _segments(derivation: Derivation, premise_key: Key, intervals: list[Interval]) -> list[_Segment]:
    out: list[_Segment] = []
    for iv in intervals:
        basis = {
            "rule": derivation.id,
            "premise": premise_key.as_dict(),
            "premise_start": iv.start.isoformat(),
            "premise_end": iv.end.isoformat() if iv.end else None,
        }
        if iv.status == "accepted":
            derived = conclusion(derivation, iv.value)
            if derived is None:
                continue
            out.append(
                _Segment(iv.start, iv.end, {canonical_json(derived): (derived, list(iv.support))}, True,
                         [{**basis, "premise_value": iv.value}], iv.start_exact, iv.earliest_start)
            )
            continue
        options: dict[str, tuple[Any, list[str]]] = {}
        for alt in iv.alternatives:
            derived = conclusion(derivation, alt.value)
            slot = options.setdefault(canonical_json(derived), (derived, []))
            slot[1].extend(alt.support)
        if all(v is None for v, _ in options.values()):
            continue  # no alternative justifies any conclusion
        certain = len(options) == 1  # every alternative leads to the same conclusion
        out.append(
            _Segment(iv.start, iv.end, options, certain,
                     [{**basis, "premise_alternatives": [a.value for a in iv.alternatives]}],
                     iv.start_exact, iv.earliest_start)
        )
    return out


def derive(inputs: list[tuple[Derivation, Key, list[Interval]]]) -> list[Interval]:
    """Compute a derived timeline from one or more (rule, premise key, premise timeline) inputs.

    Several rules may justify the same target (alternative justifications). Where
    they agree the conclusion is supported by all of them; where they disagree the
    conclusion is disputed.
    """
    segments = [s for d, k, ivs in inputs for s in _segments(d, k, ivs)]
    if not segments:
        return []
    bounds = sorted({s.start for s in segments} | {s.end for s in segments if s.end is not None})
    spans: list[_Span] = []
    for i, lo in enumerate(bounds):
        hi = bounds[i + 1] if i + 1 < len(bounds) else None
        span = _Span(lo, hi)
        covering = [s for s in segments if s.start <= lo and (s.end is None or lo < s.end)]
        if not covering:
            continue
        first = True
        for s in covering:
            for canon, (value, support) in s.options.items():
                slot = span.options.setdefault(canon, (value, []))
                slot[1].extend(x for x in support if x not in slot[1])
            span.certain = span.certain and s.certain
            span.justification.extend(j for j in s.justification if j not in span.justification)
            if s.start == lo and first:
                span.start_exact, span.earliest_start = s.start_exact, s.earliest_start
                first = False
        if len(span.options) > 1:
            span.certain = False
        spans.append(span)

    # Merge neighbouring spans that conclude the same thing.
    merged: list[_Span] = []
    for span in spans:
        prev = merged[-1] if merged else None
        if (
            prev is not None
            and prev.end == span.start
            and prev.certain == span.certain
            and set(prev.options) == set(span.options)
        ):
            prev.end = span.end
            for canon, (_, support) in span.options.items():
                prev.options[canon][1].extend(x for x in support if x not in prev.options[canon][1])
            prev.justification.extend(j for j in span.justification if j not in prev.justification)
        else:
            merged.append(span)

    out: list[Interval] = []
    for span in merged:
        if span.certain:
            value, support = next(iter(span.options.values()))
            out.append(Interval(span.start, span.end, "accepted", value=value, support=sorted(support),
                                start_exact=span.start_exact, earliest_start=span.earliest_start,
                                justification=span.justification))
        else:
            alternatives = [Alternative(v, sorted(s)) for v, s in span.options.values()]
            out.append(Interval(span.start, span.end, "disputed", alternatives=alternatives,
                                start_exact=span.start_exact, earliest_start=span.earliest_start,
                                justification=span.justification))
    return out
