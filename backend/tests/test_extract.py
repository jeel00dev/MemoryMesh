"""Extraction guards, tested with a scripted model (no model server needed)."""

from __future__ import annotations

from datetime import datetime, timezone

from memorymesh.extract import Extractor
from memorymesh.llm import Completion
from memorymesh.model import Modality
from memorymesh.store import Store, connect

TEXT = "Deploy receipt #4471: production on server A migrated to Python 3.12, effective 5 March."
REF = datetime(2026, 3, 7, 10, tzinfo=timezone.utc)


class ScriptedModel:
    model = "scripted"

    def __init__(self, facts):
        self.facts = facts
        self.calls = 0

    def complete_json(self, system, user, schema, max_tokens=700):
        self.calls += 1
        return Completion({"facts": self.facts}, self.model, 900, 60, 0, 12.0)


def fact(**overrides):
    base = {"quote": "production on server A migrated to Python 3.12", "entity": "server A",
            "attribute": "runtime.default_python", "value": "Python 3.12", "env": "prod", "present": True,
            "modality": "observed", "when": "5 March", "when_kind": "effective"}
    return base | overrides


def test_guards_keep_grounded_facts_and_drop_the_rest(packs):
    model = ScriptedModel([
        fact(),
        fact(quote="server A runs Python 3.9", value="3.9"),  # not in the message
        fact(attribute="build.wheel_tag", value="cp312"),  # derived: never extracted
        fact(),  # duplicate
    ])
    out = Extractor(model, packs["fleet-ops"]).extract(TEXT, source_kind="deploy_receipt", reference=REF)
    (claim,) = out.claims
    assert (claim.entity, claim.value, claim.scope, claim.modality) == ("server-a", "3.12", {"env": "prod"},
                                                                         Modality.OBSERVED)
    assert claim.valid_from == datetime(2026, 3, 5, tzinfo=timezone.utc) and claim.start_exact is True
    assert claim.evidence == "production on server A migrated to Python 3.12"
    assert [d.reason for d in out.dropped] == [
        "quote does not occur in the message", "not an attribute this domain records", "repeats a fact already listed",
    ]


def test_grounding_ignores_punctuation_but_never_stitches_words():
    from memorymesh.extract import _words, grounded

    message = _words("Receipt #8123 for edge-5: production switched to Python 3.12; staging stays on 3.11.")
    assert grounded("edge-5 production switched to Python 3.12", message)
    assert grounded("Staging stays on 3.11", message)
    assert not grounded("edge-5 production switched to Python 3.11", message)  # words from two places
    assert not grounded("edge-5 switched to Python 3.12", message)  # a word skipped
    assert not grounded("", message)


def test_observation_time_is_not_treated_as_an_effective_start(packs):
    model = ScriptedModel([fact(quote="server A production reports Python 3.11", value="3.11",
                                when="12:00", when_kind="observed")])
    text = "Probe eu-1, 12:00: server A production reports Python 3.11."
    (claim,) = Extractor(model, packs["fleet-ops"]).extract(
        text, source_kind="runtime_probe", reference=datetime(2026, 3, 10, 12, 1, tzinfo=timezone.utc)).claims
    assert claim.valid_from == datetime(2026, 3, 10, 12, tzinfo=timezone.utc) and claim.start_exact is False


def test_cached_extractions_never_call_the_model_twice(dsn, packs):
    with connect(dsn) as conn:
        model = ScriptedModel([fact()])
        extractor = Extractor(model, packs["fleet-ops"], cache=Store(conn))
        text = TEXT + f" (run {datetime.now().timestamp()})"  # unique text: a cold cache for this test
        first = extractor.extract(text, source_kind="deploy_receipt", reference=REF)
        second = extractor.extract(text, source_kind="deploy_receipt", reference=REF)
    assert model.calls == 1 and not first.cached and second.cached
    assert [c.model_dump() for c in first.claims] == [c.model_dump() for c in second.claims]
