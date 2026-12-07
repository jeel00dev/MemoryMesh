"""Free text → typed claims: a small local model at the edge, deterministic guards around it.

The model only reads. It copies the evidence, names the attribute and fills a
schema-constrained form. Everything with consequences is done by code: dates are
resolved from the copied phrase, values are normalised, entities are resolved,
and any fact whose quote does not occur in the message is dropped. What the
facts mean for memory is then decided by the deterministic engine, never by
the model.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from .inputs import ClaimIn
from .llm import JsonModel
from .model import Modality
from .policy import DomainPack
from .timeparse import resolve as resolve_time

PROMPT_VERSION = "x1"
_VERSION = re.compile(r"\d+(?:\.\d+)+")
_WORD = re.compile(r"[a-z0-9]+(?:[.\-_/][a-z0-9]+)*")  # keeps "edge-5", "3.12", "v1/beta" whole
_FIELD_ORDER = ("quote", "entity", "attribute", "value")  # evidence first, then the fields it supports
_TAIL_FIELDS = ("present", "modality", "when", "when_kind")


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def grounded(quote: str, message_words: list[str]) -> bool:
    """True when the quote's words occur consecutively in the message, ignoring case and punctuation.

    Punctuation is ignored ("edge-5: production" matches "edge-5 production"), but no word may be
    skipped or added, so words from different parts of the message cannot be stitched together.
    """
    words = _words(quote)
    n = len(words)
    return n > 0 and any(message_words[i:i + n] == words for i in range(len(message_words) - n + 1))


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class ExtractionCache(Protocol):
    def get_extraction(self, key: str) -> dict[str, Any] | None: ...

    def put_extraction(self, key: str, model: str, prompt_version: str, output: dict[str, Any],
                       prompt_tokens: int, completion_tokens: int, latency_ms: float) -> None: ...


@dataclass
class Dropped:
    fact: dict[str, Any]
    reason: str


@dataclass
class Extraction:
    claims: list[ClaimIn]
    facts: list[dict[str, Any]]
    extractor: str
    cached: bool
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    dropped: list[Dropped] = field(default_factory=list)


class Extractor:
    def __init__(self, model: JsonModel, pack: DomainPack, cache: ExtractionCache | None = None):
        self.model = model
        self.pack = pack
        self.cache = cache
        self.attributes = [name for name, spec in pack.attributes.items() if not spec.derived]
        self.dims = sorted({d for name in self.attributes for d in pack.attributes[name].scope_dims})
        self.fields = [*_FIELD_ORDER, *self.dims, *_TAIL_FIELDS]
        self.schema = self._schema()
        self.system = self._system_prompt()
        self.id = f"llm:{model.model}@{PROMPT_VERSION}"

    # ---------------------------------------------------------------- prompt
    def _schema(self) -> dict[str, Any]:
        props: dict[str, Any] = {
            "quote": {"type": "string", "maxLength": 240},
            "entity": {"type": "string", "maxLength": 80},
            "attribute": {"type": "string", "enum": self.attributes},
            "value": {"type": "string", "maxLength": 60},
        }
        for dim in self.dims:
            values = list(self.pack.extraction.scope_values.get(dim, {}))
            props[dim] = {"type": "string", "enum": [*values, ""]} if values else {"type": "string", "maxLength": 40}
        props |= {
            "present": {"type": "boolean"},
            "modality": {"type": "string", "enum": [m.value for m in Modality]},
            "when": {"type": "string", "maxLength": 60},
            "when_kind": {"type": "string", "enum": ["effective", "observed", "none"]},
        }
        item = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
        return {"type": "object", "properties": {"facts": {"type": "array", "items": item, "maxItems": 8}},
                "required": ["facts"], "additionalProperties": False}

    def _source_label(self, source_kind: str) -> str:
        kind = self.pack.source_kinds.get(source_kind)
        label = source_kind.replace("_", " ")
        return f"{label}: {kind.description}" if kind and kind.description else label

    def _system_prompt(self) -> str:
        x = self.pack.extraction
        lines = [
            "You read one message and list the facts it states, for a memory that tracks how things change over time.",
            "Reply with JSON only.",
            "",
            "Facts you may record (attribute: meaning):",
        ]
        for name in self.attributes:
            spec = self.pack.attributes[name]
            line = f"- {name}: {spec.description}."
            if name in x.value_hints:
                line += f" Value: {x.value_hints[name]}."
            if spec.cardinality == "many":
                line += " Several values can hold at once; present=false records a removal."
            if spec.scope_dims:
                line += f" Context: {', '.join(spec.scope_dims)}."
            lines.append(line)
        if self.dims:
            lines += ["", 'Context fields ("" when the message does not say):']
            for dim in self.dims:
                values = x.scope_values.get(dim, {})
                described = "; ".join(f"{canon}" + (f" (also written {', '.join(syn)})" if syn else "")
                                      for canon, syn in values.items())
                lines.append(f"- {dim}: {described}" if described else f"- {dim}")
        lines += [
            "",
            "Fields:",
            "- quote: the shortest exact words from the message that state the fact. Copy them, do not rephrase.",
            f"- entity: {x.entity_hint}.",
            ("- modality: observed = issued or measured by a system (receipt, scan, probe); reported = a person or "
             "document says it is so; planned = scheduled or intended, not done yet; hypothetical = a possibility."),
            ('- when: the words giving the date or time of the fact, copied exactly (e.g. "5 March", "10 March 12:00"); '
             '"" if none.'),
            ("- when_kind: effective = the fact started or took effect then (effective, migrated, moved, switched, set "
             "to, since); observed = only when it was seen or reported; none = no time given."),
            "- present: true unless the message says the value was removed.",
            ('Record only facts about the attributes above, one per thing, attribute and context. If there are none, '
             'reply {"facts": []}.'),
        ]
        if x.hints:
            lines += ["", "Domain notes:", *[f"- {hint}" for hint in x.hints]]
        for example in x.examples:
            ordered = [{k: fact.get(k, "") for k in self.fields} for fact in example.facts]
            lines += ["", f"Message ({self._source_label(example.source_kind)}): {example.text}",
                      json.dumps({"facts": ordered}, ensure_ascii=False)]
        return "\n".join(lines)

    def _user_prompt(self, text: str, source_kind: str) -> str:
        return f"Message ({self._source_label(source_kind)}): {text}"

    # ------------------------------------------------------------- extraction
    def cache_key(self, text: str, source_kind: str) -> str:
        material = json.dumps([self.id, self.pack.policy_version, source_kind, text], ensure_ascii=False)
        return hashlib.sha256(material.encode()).hexdigest()

    def extract(self, text: str, *, source_kind: str, reference: datetime,
                resolve: Callable[[str], str] | None = None) -> Extraction:
        key = self.cache_key(text, source_kind)
        hit = self.cache.get_extraction(key) if self.cache else None
        if hit is not None:
            facts = hit["output"].get("facts", [])
            result = Extraction([], facts, self.id, True, hit["latency_ms"] or 0.0, hit["prompt_tokens"] or 0,
                                hit["completion_tokens"] or 0)
        else:
            completion = self.model.complete_json(self.system, self._user_prompt(text, source_kind), self.schema)
            facts = completion.data.get("facts", []) if isinstance(completion.data, dict) else []
            if self.cache:
                self.cache.put_extraction(key, self.model.model, PROMPT_VERSION, {"facts": facts},
                                          completion.prompt_tokens, completion.completion_tokens,
                                          completion.latency_ms)
            result = Extraction([], facts, self.id, False, completion.latency_ms, completion.prompt_tokens,
                                completion.completion_tokens)
        result.claims, result.dropped = self.to_claims(facts, text, reference, resolve)
        return result

    def to_claims(self, facts: list[dict[str, Any]], text: str, reference: datetime,
                  resolve: Callable[[str], str] | None = None) -> tuple[list[ClaimIn], list[Dropped]]:
        """Deterministic guards between the model's form and the engine."""
        claims: list[ClaimIn] = []
        dropped: list[Dropped] = []
        seen: set[tuple[Any, ...]] = set()
        message = _words(text)
        for fact in facts:
            spec = self.pack.attributes.get(fact.get("attribute", ""))
            if spec is None or spec.derived:
                dropped.append(Dropped(fact, "not an attribute this domain records"))
                continue
            quote = str(fact.get("quote", "")).strip()
            if not grounded(quote, message):
                dropped.append(Dropped(fact, "quote does not occur in the message"))
                continue
            mention = str(fact.get("entity", "")).strip()
            if not mention:
                dropped.append(Dropped(fact, "no entity named"))
                continue
            value = self._value(spec.value_type, str(fact.get("value", "")).strip())
            if value is None:
                dropped.append(Dropped(fact, "no usable value"))
                continue
            entity = resolve(mention) if resolve else slugify(mention)
            scope = {d: str(fact[d]) for d in spec.scope_dims if fact.get(d)}
            try:
                modality = Modality(fact.get("modality", "reported"))
            except ValueError:
                modality = Modality.REPORTED
            when, kind = str(fact.get("when", "")).strip(), fact.get("when_kind", "none")
            valid_from = start_exact = None
            if when and kind != "none":
                valid_from = resolve_time(when, reference, future=modality == Modality.PLANNED)
                start_exact = (kind == "effective") if valid_from else None
            identity = (entity, fact["attribute"], tuple(sorted(scope.items())),
                        value if spec.cardinality == "many" else "")
            if identity in seen:
                dropped.append(Dropped(fact, "repeats a fact already listed"))
                continue
            seen.add(identity)
            claims.append(ClaimIn(
                entity=entity, attribute=fact["attribute"], value=value, scope=scope, modality=modality,
                valid_from=valid_from, start_exact=start_exact,
                present=bool(fact.get("present", True)) if spec.cardinality == "many" else True, evidence=quote,
            ))
        return claims, dropped

    @staticmethod
    def _value(value_type: str, raw: str) -> Any:
        if not raw:
            return None
        if value_type == "string":
            version = _VERSION.search(raw)
            return version.group(0) if version else raw
        if value_type == "number":
            try:
                return float(raw) if "." in raw else int(raw)
            except ValueError:
                return None
        if value_type == "boolean":
            lowered = raw.lower()
            return True if lowered in ("true", "yes", "on", "enabled") else False if lowered in (
                "false", "no", "off", "disabled") else None
        return raw
