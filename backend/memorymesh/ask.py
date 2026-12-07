"""Questions in plain words, read into the verbs.

`understand` reads a question against what one memory holds: the names and aliases of its subjects, the words of
each attribute (label, name, description), the context values it has seen (with the pack's synonyms), the values it
holds now, and time phrases ("on 3 March", "in August", "yesterday 18:00"). It returns the verb to run and its
arguments, or the facts that come closest. When the words are not enough, `model_understand` asks the local model to
fill in the same form: the model only fills the form, and the verbs answer. Nothing here decides anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from .llm import JsonModel, LLMError
from .policy import AttributeSpec, DomainPack
from .timeparse import MONTHS, resolve

Verb = Literal["recall", "why", "history", "which", "rank"]

_WORD = re.compile(r"[a-z0-9]+")
STOP = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "is", "are", "was", "were", "be", "been", "being", "does",
    "do", "did", "what", "whats", "which", "who", "how", "when", "why", "where", "it", "its", "this", "that", "these",
    "those", "now", "currently", "current", "today", "use", "uses", "used", "using", "with", "and", "or", "by", "about",
    "me", "tell", "show", "we", "our", "you", "your", "us", "there", "has", "have", "had", "any", "s", "please", "say",
    "says", "said", "think", "thought", "believe", "believed", "know", "knew", "known", "still", "right", "then", "ago",
    "as", "from", "since", "until", "get", "gets", "got", "run", "runs", "running", "per", "value", "set", "according",
    "memory", "meshmemory", "memorymesh", "yesterday", "tomorrow", "week", "month", "year", "last", "next", "during",
    "end", "before", "after", "will", "would", "should", "can", "could", "if", "not", "no", "yes", "one", "some", "all",
    "many", "much", "here", "into", "out", "up", "down", "over", "between", "via", "also", "only", "just",
    *MONTHS, "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
}
_CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b|\b\d{1,2}\s*(?:am|pm)\b")
_IN_MONTH = re.compile(r"\b(?:in|during|by|end of)\s+(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
                       r"|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?(?:\s+(\d{4}))?")
_KNOWN = re.compile(r"\b(?:think|thought|believed?|knew|know|known|told)\b")
_WHY = re.compile(r"\bwhy\b|\bhow (?:do|does|did) (?:we|you|it|i) know\b|\bon what (?:basis|evidence)\b|\bevidence\b"
                  r"|\bwho (?:says|said|told)\b")
_HISTORY = re.compile(r"\bhistory\b|\bchanged?\b|\bchanges\b|\bover time\b|\btimeline\b|\bwhen did\b|\bevolv")
# "Which backend is fastest?": a ranking over the context the question leaves open, for numeric attributes
_MOST = re.compile(r"\b(fastest|highest|most|largest|biggest|best|top|quickest|maximum)\b")
_LEAST = re.compile(r"\b(slowest|lowest|least|smallest|worst|minimum)\b")


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def phrase(text: Any) -> str:
    """A name or value as a run of lowercase words: 'Qwen3-30B-A3B Q8_0' → 'qwen3 30b a3b q8 0'."""
    return " ".join(words(str(text)))


def stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def contains(text: str, part: str) -> bool:
    return bool(part) and f" {part} " in f" {text} "


@dataclass
class Vocabulary:
    """What one memory holds, as `understand` needs it."""

    names: list[tuple[str, str]]  # every (name as written, subject id): ids, display names and aliases
    subjects: dict[str, tuple[str | None, str]]  # subject id -> (type, display name)
    keys: list[tuple[str, str, dict[str, str], str]]  # every (subject, attribute, context, member) with evidence
    values: dict[str, set[str]]  # attribute -> the values held now, as text

    def holds(self, entity: str, attribute: str) -> bool:
        return any(k[0] == entity and k[1] == attribute for k in self.keys)


@dataclass
class Understood:
    verb: Verb
    entity: str | None = None
    attribute: str | None = None
    context: dict[str, str] = field(default_factory=dict)
    member: str | None = None
    value: Any = None
    true_at: datetime | None = None
    known_at: datetime | None = None
    via: Literal["words", "model"] = "words"
    order: Literal["desc", "asc"] | None = None  # rank: highest first, or lowest first
    word: str | None = None  # rank: the question's own word ("fastest")


@dataclass
class Reading:
    """What a question was read as: a verb with its arguments, or else the closest facts."""

    understood: Understood | None
    suggestions: list[tuple[str, str, dict[str, str], str]] = field(default_factory=list)
    missing: str | None = None  # what the question left out, when it named only part of a fact


# ------------------------------------------------------------------ time
def read_time(text: str, now: datetime) -> tuple[datetime | None, bool]:
    """The moment a question asks about, and whether it asks what was *known* then (not only what was true)."""
    low = text.lower()
    found = resolve(low, now)
    if found is not None and found != now and not _CLOCK.search(low) and found.hour == 0 and found.minute == 0:
        found = min(found + timedelta(days=1) - timedelta(microseconds=1), now)  # "on 3 March": as the day ended
    if found is None:
        m = _IN_MONTH.search(low)
        if m:
            month = MONTHS[m.group(1)]
            year = int(m.group(2)) if m.group(2) else now.year
            if not m.group(2) and month > now.month:
                year -= 1
            first_of_next = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=now.tzinfo)
            found = min(first_of_next - timedelta(microseconds=1), now)  # "in August": as the month ended
    if found is not None and found >= now:
        found = None  # "now" is the default
    return found, bool(found and _KNOWN.search(low))


# ------------------------------------------------------------ attributes
def _attribute_words(name: str, spec: AttributeSpec, pack: DomainPack) -> tuple[set[str], set[str]]:
    strong = {stem(w) for w in words(spec.label) + words(name.replace(".", " ").replace("_", " "))} - STOP
    weak = {stem(w) for w in words(spec.description) + words(pack.extraction.value_hints.get(name, ""))} - STOP
    return strong, weak - strong


def _score(asked: set[str], strong: set[str], weak: set[str]) -> float:
    score = 2.0 * len(asked & strong) + 0.5 * len(asked & weak)
    for a in asked - strong:  # "releases" for "release", "throughput" for "throughp…"
        if len(a) >= 4 and any(len(s) >= 4 and (s.startswith(a) or a.startswith(s)) for s in strong):
            score += 1.0
    return score


def _context(question: str, pack: DomainPack, attribute: str, entity: str | None, vocab: Vocabulary) -> dict[str, str]:
    """The context values a question names, among those the memory has seen for this attribute (and subject)."""
    spec = pack.attribute(attribute)
    seen: dict[str, set[str]] = {d: set() for d in spec.scope_dims}
    for e, a, ctx, _ in vocab.keys:
        if a == attribute and (entity is None or e == entity):
            for d, v in ctx.items():
                if d in seen:
                    seen[d].add(v)
    chosen: dict[str, str] = {}
    for dim, values in seen.items():
        synonyms = pack.extraction.scope_values.get(dim, {})
        full: list[tuple[int, str]] = []
        partial: list[tuple[int, str]] = []
        for value in values | set(synonyms):
            for form in [value, *synonyms.get(value, [])]:
                p = phrase(form)
                if contains(question, p):
                    full.append((len(p), value))
                elif len(p.split()) >= 3 and contains(question, " ".join(p.split()[:2])):
                    partial.append((len(p), value))  # "Qwen3-30B" for "Qwen3-30B-A3B Q8_0"
        if full:
            chosen[dim] = max(full)[1]
        elif len({v for _, v in partial}) == 1:
            chosen[dim] = partial[0][1]
    return chosen


# ------------------------------------------------------------- the reader
def understand(question: str, pack: DomainPack, vocab: Vocabulary, now: datetime) -> Reading:
    q = phrase(question)
    low = question.lower()
    when, known = read_time(question, now)
    verb: Verb = "why" if _WHY.search(low) else "history" if _HISTORY.search(low) else "recall"
    superlative = _MOST.search(low) or _LEAST.search(low)

    # Subjects named in the question, longest name first ("llama.cpp" before "cpp").
    named: dict[str, tuple[int, int, str]] = {}
    for name, entity in vocab.names:
        p = phrase(name)
        if not p or (" " not in p and p in STOP) or not contains(q, p):
            continue
        size = (len(p.split()), len(p), p)
        if entity not in named or size > named[entity]:
            named[entity] = size
    subjects = sorted(named, key=lambda e: named[e], reverse=True)[:6]

    asked_all = {stem(w) for w in words(question)} - STOP
    attribute_words = {name: _attribute_words(name, spec, pack) for name, spec in pack.attributes.items()}

    # The best (subject, attribute) pair: a subject the attribute applies to, and one that holds it, wins.
    best: tuple[float, str | None, str] | None = None
    for entity in [*subjects, None]:
        etype = vocab.subjects.get(entity, (None, ""))[0] if entity else None
        asked = asked_all - ({stem(w) for w in named[entity][2].split()} if entity else set())
        for name, spec in pack.attributes.items():
            score = _score(asked, *attribute_words[name])
            if superlative and spec.value_type == "number":
                score += 2.5  # "fastest" names no attribute, but only numbers can be ranked
            if score <= 0:
                continue
            if entity:
                if spec.entity_type and etype and spec.entity_type != etype:
                    continue
                score += 3.0 + (1.5 if vocab.holds(entity, name) else -1.0) + 0.1 * named[entity][0]
            if best is None or score > best[0]:
                best = (score, entity, name)

    def fact(entity: str, attribute: str, value: Any = None, which: bool = False) -> Reading:
        spec = pack.attribute(attribute)
        member = None
        if spec.cardinality == "many" and not which:
            members = {k[3] for k in vocab.keys if k[0] == entity and k[1] == attribute and k[3]}
            hits = sorted((m for m in members if contains(q, phrase(m))), key=len, reverse=True)
            if not hits:  # "flash attention" for FLASH_ATTN_EXT: the member sharing most of the asked words
                asked = asked_all - {stem(w) for w in words(vocab.subjects.get(entity, (None, entity))[1])}
                asked -= {stem(w) for w in words(spec.label)}
                scored = sorted(((len(asked & {stem(w) for w in words(m)}), m) for m in members), reverse=True)
                if scored and scored[0][0] > 0 and (len(scored) == 1 or scored[1][0] < scored[0][0]):
                    hits = [scored[0][1]]
            member = hits[0] if hits else None
        ranked = superlative is not None and spec.value_type == "number" and verb == "recall" and not which
        return Reading(Understood(
            verb="rank" if ranked else "which" if which else verb, entity=None if which else entity, attribute=attribute,
            context=_context(q, pack, attribute, None if which else entity, vocab), member=member, value=value,
            true_at=when, known_at=when if known else None,
            order=("desc" if _MOST.search(low) else "asc") if ranked else None,
            word=superlative.group(1) if ranked and superlative else None))

    if best is not None and best[1] is not None:
        return fact(best[1], best[2])

    if best is not None:  # an attribute without a subject: a fleet-wide question, or the only subject holding it
        attribute = best[2]
        held = sorted(vocab.values.get(attribute, set()), key=len, reverse=True)
        value: Any = next((v for v in held if contains(q, phrase(v))), None)
        if value is None and held and set(held) <= {"true", "false"}:
            value = "true"
        if value is not None and verb == "recall" and not superlative:
            return fact("", attribute, True if value == "true" else value, which=True)
        holders = sorted({k[0] for k in vocab.keys if k[1] == attribute})
        if len(holders) == 1:
            return fact(holders[0], attribute)
        keys = [k for k in vocab.keys if k[1] == attribute]
        return Reading(None, _rank(q, keys, pack, vocab)[:8], missing="subject")

    if subjects:  # a subject without an attribute: its only fact, or its facts to choose from
        entity = subjects[0]
        held = sorted({k[1] for k in vocab.keys if k[0] == entity})
        if len(held) == 1:
            return fact(entity, held[0])
        keys = [k for k in vocab.keys if k[0] == entity]
        return Reading(None, _rank(q, keys, pack, vocab)[:8], missing="attribute")

    return Reading(None, _rank(q, vocab.keys, pack, vocab)[:6])


def _rank(q: str, keys: list[tuple[str, str, dict[str, str], str]], pack: DomainPack,
          vocab: Vocabulary) -> list[tuple[str, str, dict[str, str], str]]:
    """Facts ordered by how many of the question's words their subject, attribute and context share."""
    asked = {stem(w) for w in q.split()} - STOP

    def overlap(key: tuple[str, str, dict[str, str], str]) -> float:
        entity, attribute, ctx, member = key
        spec = pack.attributes.get(attribute)
        text = " ".join([vocab.subjects.get(entity, (None, entity))[1], entity, spec.label if spec else attribute,
                         attribute, *ctx.values(), member])
        return len(asked & {stem(w) for w in words(text)})

    scored = [(overlap(k), k) for k in keys]
    return [k for s, k in sorted(scored, key=lambda x: (-x[0], x[1][0], x[1][1])) if s > 0 or len(keys) <= 8]


# ------------------------------------------------------------- the model
FORM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verb", "subject", "attribute", "context", "value", "time"],
    "properties": {
        "verb": {"enum": ["recall", "why", "history", "which"]},
        "subject": {"type": ["string", "null"]},
        "attribute": {"type": ["string", "null"]},
        "context": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["name", "value"],
            "properties": {"name": {"type": "string"}, "value": {"type": "string"}}}},
        "value": {"type": ["string", "null"]},
        "time": {"type": ["string", "null"]},
    },
}


def model_understand(llm: JsonModel, question: str, pack: DomainPack, vocab: Vocabulary, now: datetime,
                     candidates: list[tuple[str, str, dict[str, str], str]]) -> Understood | None:
    """Ask the local model to fill in the form; keep its answer only if every name in it exists."""
    attributes = "\n".join(f"- {name}: {spec.label or name} ({spec.entity_type or 'any subject'}"
                           f"{', context ' + ', '.join(spec.scope_dims) if spec.scope_dims else ''}). {spec.description}"
                           for name, spec in pack.attributes.items())
    seen = list(dict.fromkeys(k[0] for k in candidates))[:30] or list(vocab.subjects)[:30]
    subjects = "\n".join(f"- {e}: {vocab.subjects[e][1]} ({vocab.subjects[e][0] or 'subject'})" for e in seen
                         if e in vocab.subjects)
    system = ("You map a question about a memory onto one lookup. verb: recall (what holds), why (the evidence "
              "behind it), history (how it changed), which (which subjects hold a value). Use only the listed "
              "attribute and subject ids; null when the question names none. time: the time phrase as written, "
              "or null for now.")
    user = f"Attributes:\n{attributes}\n\nSubjects:\n{subjects}\n\nQuestion: {question}"
    try:
        form = llm.complete_json(system, user, FORM, max_tokens=200).data
    except LLMError:
        return None
    attribute, subject = form.get("attribute"), form.get("subject")
    if attribute not in pack.attributes or (form["verb"] != "which" and subject not in vocab.subjects):
        return None
    when = resolve(form["time"], now) if form.get("time") else None
    spec = pack.attribute(attribute)
    context = {c["name"]: c["value"] for c in form.get("context", []) if c["name"] in spec.scope_dims}
    return Understood(verb=form["verb"], entity=subject if form["verb"] != "which" else None, attribute=attribute,
                      context=context, value=form.get("value"), true_at=when if when and when < now else None,
                      via="model")
