"""Domain packs: the per-domain policy MemoryMesh applies when evidence conflicts.

A pack declares the attributes the domain tracks, how authoritative each kind of
source is for them, and the rules that derive conclusions from them. The engine
itself is domain-agnostic: switching domain means switching pack, not code.
"""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class PolicyError(ValueError):
    pass


class SourceKind(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority: int = Field(ge=0, le=100)
    description: str = ""


class AttributeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = ""  # how people read the attribute's name; defaults to its last segment
    description: str = ""
    entity_type: str | None = None
    cardinality: Literal["one", "many"] = "one"
    value_type: Literal["string", "number", "boolean"] = "string"
    scope_dims: list[str] = []  # context qualifiers this attribute may carry
    required_scope: list[str] = []  # qualifiers without which a claim is ambiguous
    # Authority thresholds (0-100):
    min_authority: int = 0  # below: never counts as support; can only corroborate or be rejected
    establish_min: int = 0  # needed to establish a first value for a key
    change_min: int = 0  # needed to change or override an accepted value
    conflict_window_seconds: int = 0  # claims this close in effective time are simultaneous
    authority: dict[str, int] = {}  # per-attribute overrides by source kind
    derived: bool = False  # produced by derivation rules, never ingested directly

    @model_validator(mode="after")
    def _check(self) -> AttributeSpec:
        missing = set(self.required_scope) - set(self.scope_dims)
        if missing:
            raise PolicyError(f"required_scope {sorted(missing)} must also be listed in scope_dims")
        return self


class Derivation(BaseModel):
    """Derive `target` from `premise` on the same entity and scope.

    `map` takes the premise value (as a string) to the derived value. Premise
    values absent from the map justify no conclusion.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    description: str = ""
    target: str
    premise: str
    map: dict[str, Any]


class ExtractionExample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_kind: str
    text: str
    facts: list[dict[str, Any]]


class ExtractionSpec(BaseModel):
    """How free text in this domain maps onto the pack's attributes (used by the language model)."""

    model_config = ConfigDict(extra="forbid")

    entity_hint: str = "the name of the thing the fact is about, exactly as written"
    scope_values: dict[str, dict[str, list[str]]] = {}  # dimension -> canonical value -> synonyms
    value_hints: dict[str, str] = {}  # attribute -> what the value looks like
    hints: list[str] = []
    examples: list[ExtractionExample] = []


class DomainPack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack: str
    version: str
    description: str = ""
    source_kinds: dict[str, SourceKind]
    attributes: dict[str, AttributeSpec]
    derivations: list[Derivation] = []
    extraction: ExtractionSpec = ExtractionSpec()

    @model_validator(mode="after")
    def _check(self) -> DomainPack:
        for d in self.derivations:
            if d.premise not in self.attributes:
                raise PolicyError(f"derivation {d.id}: unknown premise attribute {d.premise}")
            target = self.attributes.get(d.target)
            if target is None or not target.derived:
                raise PolicyError(f"derivation {d.id}: target {d.target} must be declared with derived: true")
            if self.attributes[d.premise].scope_dims != target.scope_dims:
                raise PolicyError(f"derivation {d.id}: premise and target must share scope_dims")
        # Derivations must form a DAG so that recomputation terminates.
        graph: dict[str, set[str]] = {}
        for d in self.derivations:
            graph.setdefault(d.premise, set()).add(d.target)
        visiting: set[str] = set()
        done: set[str] = set()

        def visit(node: str) -> None:
            if node in done:
                return
            if node in visiting:
                raise PolicyError(f"derivation cycle through {node}")
            visiting.add(node)
            for nxt in graph.get(node, ()):
                visit(nxt)
            visiting.discard(node)
            done.add(node)

        for node in list(graph):
            visit(node)
        return self

    @property
    def policy_version(self) -> str:
        return f"{self.pack}@{self.version}"

    def attribute(self, name: str) -> AttributeSpec:
        spec = self.attributes.get(name)
        if spec is None:
            raise PolicyError(f"attribute {name!r} is not declared in pack {self.pack}")
        return spec

    def authority_of(self, source_kind: str, attribute: str) -> int:
        spec = self.attribute(attribute)
        if source_kind in spec.authority:
            return spec.authority[source_kind]
        kind = self.source_kinds.get(source_kind)
        if kind is None:
            raise PolicyError(f"source kind {source_kind!r} is not declared in pack {self.pack}")
        return kind.authority

    @cached_property
    def _from(self) -> dict[str, list[Derivation]]:
        out: dict[str, list[Derivation]] = {}
        for d in self.derivations:
            out.setdefault(d.premise, []).append(d)
        return out

    @cached_property
    def _to(self) -> dict[str, list[Derivation]]:
        out: dict[str, list[Derivation]] = {}
        for d in self.derivations:
            out.setdefault(d.target, []).append(d)
        return out

    def derivations_from(self, attribute: str) -> list[Derivation]:
        return self._from.get(attribute, [])

    def derivations_to(self, attribute: str) -> list[Derivation]:
        return self._to.get(attribute, [])


def load_pack(path: str | Path) -> DomainPack:
    data = yaml.safe_load(Path(path).read_text())
    return DomainPack.model_validate(data)


def load_packs(directory: str | Path) -> dict[str, DomainPack]:
    packs: dict[str, DomainPack] = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        pack = load_pack(path)
        if pack.pack in packs:
            raise PolicyError(f"duplicate pack name {pack.pack} in {path}")
        packs[pack.pack] = pack
    return packs
