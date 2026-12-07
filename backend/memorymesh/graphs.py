"""The memory as graphs: every claim as a node with its state (the memory map), sources and subjects and what links
them (the graph), and one subject's evidence, facts and conclusions (its lineage)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from .adjudicate import show_value
from .interface import MeshError
from .model import parse_scope_key

if TYPE_CHECKING:
    from .policy import DomainPack
    from .store import Store

# What a claim that is not part of a current fact is, in the memory map's words.
MAP_STATES = {"plan": "planned", "unverified": "pending", "rejected": "rejected", "overruled": "overruled",
              "superseded": "corrected", "retracted": "withdrawn", "needs_scope": "needs_context",
              "hypothetical": "hypothetical", "disputed": "disputed"}


class Graphs:
    """Mixed into MeshService, whose store it uses."""

    store: Store

    if TYPE_CHECKING:
        def _pack(self, tenant: str) -> DomainPack: ...

    def memory_map(self, tenant: str) -> dict[str, Any]:
        """Every memory as a node: the facts held now (saved or disputed), each with the sources that support it, and
        every other claim with its state: planned, pending, needs context, hypothetical, rejected, overruled,
        corrected, withdrawn, a side of a dispute, or a past value that held before the current one. A claim points
        at the fact of its key when there is one; a corrected claim also at the fact its correction is about."""
        pack = self._pack(tenant)
        now = datetime.now(UTC)
        entities = {e["id"]: e for e in self.store.entities(tenant)}
        current = {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r
                   for r in self.store.current_beliefs_at(tenant, now) if not r["derived"]}
        claims = self.store.map_claims(tenant)

        def fid(k: tuple[str, str, str, str]) -> str:
            return "|".join(k)

        facts: dict[str, dict[str, Any]] = {}
        for k, b in current.items():
            facts[fid(k)] = {"id": fid(k), "entity": k[0], "attribute": k[1], "context": parse_scope_key(k[2]),
                             **({"member": k[3]} if k[3] else {}), "status": b["status"], "value": b["value"],
                             "alternatives": b["alternatives"], "since": b["since"], "sources": [], "support": 0,
                             "first_recorded": None, "last_recorded": None}
        keys_of_observation: dict[str, list[str]] = {}
        for c in claims:
            keys_of_observation.setdefault(c["observation_id"], []).append(
                fid((c["entity_id"], c["attribute"], c["scope_key"], c["member"])))
        items: list[dict[str, Any]] = []
        for c in claims:
            k = (c["entity_id"], c["attribute"], c["scope_key"], c["member"])
            f = facts.get(fid(k))
            status = c["status"]
            if f and status in ("accepted", "corroborating") and f["status"] == "accepted" and c["value"] == f["value"]:
                f["support"] += 1  # backs the fact as it stands: a source of it, not a node of its own
                if c["source_id"] not in f["sources"]:
                    f["sources"].append(c["source_id"])
                f["first_recorded"] = f["first_recorded"] or c["recorded_at"]
                f["last_recorded"] = c["recorded_at"]
                continue
            if status in ("accepted", "corroborating"):
                state = "disputed" if f and f["status"] == "disputed" else "past"
            else:
                state = MAP_STATES.get(status, status)
            if state == "disputed" and f and f["status"] == "disputed" and c["source_id"] not in f["sources"]:
                f["sources"].append(c["source_id"])  # a side of the dispute the fact is in now
            corrected_to = None
            if c["superseded_by"]:
                corrected_to = next((x for x in keys_of_observation.get(c["superseded_by"], []) if x in facts), None)
            text = c["evidence"] or c["content"] or ""
            items.append({
                "id": c["id"], "fact": fid(k) if f else None, "entity": c["entity_id"], "attribute": c["attribute"],
                "context": parse_scope_key(c["scope_key"]), **({"member": c["member"]} if c["member"] else {}),
                "state": state, "value": c["value"], "source": c["source_id"], "observation": c["observation_id"],
                "recorded_at": c["recorded_at"], "valid_from": c["valid_from"], "reason": c["status_reason"],
                "text": text,
                **({"corrected_to": corrected_to} if corrected_to and corrected_to != fid(k) else {}),
            })
        observed = self.store.observations_per_source(tenant)
        sources = [{"id": s["id"], "name": s["name"], "kind": s["kind"], "authority": pack.source_kinds[s["kind"]].authority,
                    "observations": observed.get(s["id"], 0)} for s in self.store.sources(tenant)]
        used = {f["entity"] for f in facts.values()} | {i["entity"] for i in items}
        subjects = [{"entity": e, "name": (entities.get(e) or {}).get("name") or e, "type": (entities.get(e) or {}).get("type")}
                    for e in sorted(used)]
        return {"sources": sources, "subjects": subjects, "facts": list(facts.values()), "items": items}

    def graph(self, tenant: str, links: bool = True, relations: bool = True) -> dict[str, Any]:
        """The whole memory as a graph. `links`: how many claims each source made about each subject, by status
        (provenance). `relations`: how subjects point to each other in what the memory holds now, from attributes
        whose values are subjects (an owner, an API called, a library in the build). `lineage` expands one subject
        into its evidence, facts and conclusions."""
        pack = self._pack(tenant)
        entities = {e["id"]: e for e in self.store.entities(tenant)}
        out_relations = self._relations(tenant, pack, entities) if relations else []
        if not links:
            sources = [{"id": s["id"], "name": s["name"], "kind": s["kind"],
                        "authority": pack.source_kinds[s["kind"]].authority} for s in self.store.sources(tenant)]
            subjects = [{"entity": e, "name": r["name"] or e, "type": r["type"]} for e, r in sorted(entities.items())]
            return {"sources": sources, "subjects": subjects, "links": [], "relations": out_relations}
        links: dict[tuple[str, str], dict[str, Any]] = {}
        for r in self.store.source_subject_links(tenant):
            link = links.setdefault((r["source_id"], r["entity_id"]), {
                "source": r["source_id"], "entity": r["entity_id"], "claims": 0, "statuses": {},
                "last_recorded": r["last_recorded"]})
            link["claims"] += r["claims"]
            link["statuses"][r["status"]] = r["claims"]
            link["last_recorded"] = max(link["last_recorded"], r["last_recorded"])
        sources = [{"id": s["id"], "name": s["name"], "kind": s["kind"],
                    "authority": pack.source_kinds[s["kind"]].authority} for s in self.store.sources(tenant)]
        subjects = [{"entity": e, "name": (entities.get(e) or {}).get("name") or e, "type": (entities.get(e) or {}).get("type")}
                    for e in sorted({e for _, e in links} | {x for r in out_relations for x in (r["from"], r["to"])})]
        return {"sources": sources, "subjects": subjects, "links": list(links.values()), "relations": out_relations}

    def _relations(self, tenant: str, pack: DomainPack, entities: dict[str, Any]) -> list[dict[str, Any]]:
        """Subject → subject links in the current beliefs: values and members of `ref` attributes, and scope values
        of `scope_refs` dimensions. One relation per (from, to, attribute), with the contexts it holds in."""
        specs = {name: spec for name, spec in pack.attributes.items() if spec.ref or spec.scope_refs}
        if not specs:
            return []
        found: dict[tuple[str, str, str], dict[str, Any]] = {}
        for b in self.store.current_beliefs_at(tenant, datetime.now(UTC)):
            spec = specs.get(b["attribute"])
            if spec is None or b["status"] != "accepted":
                continue
            scope = parse_scope_key(b["scope_key"])
            targets: list[tuple[str, Any]] = []
            if spec.ref:
                if spec.cardinality == "many":
                    if b["value"] is True and b["member"]:
                        targets.append((b["member"], None))
                elif isinstance(b["value"], str):
                    targets.append((b["value"], None))
            for dim in spec.scope_refs:
                if scope.get(dim):
                    targets.append((scope[dim], b["value"]))
            for target, shown in targets:
                if target not in entities or target == b["entity_id"]:
                    continue
                rel = found.setdefault((b["entity_id"], target, b["attribute"]), {
                    "from": b["entity_id"], "to": target, "attribute": b["attribute"], "relation": spec.relation or "link",
                    "contexts": []})
                context = {k: v for k, v in scope.items() if k not in spec.scope_refs}
                if context and context not in rel["contexts"]:
                    rel["contexts"].append(context)
                if shown is not None and not isinstance(shown, bool):
                    rel["value"] = shown
        return list(found.values())

    def lineage(self, tenant: str, entity: str) -> dict[str, Any]:
        pack = self._pack(tenant)
        entity = self.store.resolve_entity(tenant, entity)
        data = self.store.entity_lineage(tenant, entity)
        if not data["claims"]:
            raise MeshError("unknown_subject", f"nothing is known about {entity!r}", status=404)
        current = {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r
                   for r in self.store.current_beliefs_at(tenant, datetime.now(UTC)) if r["entity_id"] == entity}

        def fact_id(attribute: str, scope_key: str, member: str) -> str:
            return f"fact:{attribute}|{scope_key}|{member}"

        def fact_node(attribute: str, scope_key: str, member: str) -> dict[str, Any]:
            b = current.get((entity, attribute, scope_key, member))
            return {"id": fact_id(attribute, scope_key, member), "attribute": attribute,
                    "context": parse_scope_key(scope_key), **({"member": member} if member else {}),
                    "status": b["status"] if b else "unknown", "value": b["value"] if b else None,
                    "shown": show_value(b["value"]) if b and b["status"] == "accepted" else None,
                    "alternatives": b["alternatives"] if b else []}

        facts: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []
        for c in data["claims"]:
            if c["status"] == "needs_scope":
                continue
            fid = fact_id(c["attribute"], c["scope_key"], c["member"])
            facts.setdefault(fid, fact_node(c["attribute"], c["scope_key"], c["member"]))
            edges.append({"from": f"obs:{c['observation_id']}", "to": fid, "kind": "states", "status": c["status"],
                          "claim": c["id"], "value": c["value"]})
        conclusions = {}
        for d in data["derived"]:
            node = fact_node(d["attribute"], d["scope_key"], d["member"])
            conclusions[node["id"]] = node
            for rule in pack.derivations_to(d["attribute"]):
                edges.append({"from": fact_id(rule.premise, d["scope_key"], d["member"]), "to": node["id"],
                              "kind": "derives", "rule": rule.id})
        used_sources = set()
        observations = []
        for o in data["observations"]:
            used_sources.add(o["source_id"])
            observations.append({"id": f"obs:{o['id']}", "observation": o["id"], "source": o["source_id"],
                                 "text": o["content"], "recorded_at": o["recorded_at"]})
            edges.append({"from": f"src:{o['source_id']}", "to": f"obs:{o['id']}", "kind": "said"})
            for link in ("quotes", "amends", "retracts"):
                if o[link]:
                    edges.append({"from": f"obs:{o['id']}", "to": f"obs:{o[link]}", "kind": link})
        sources = [{"id": f"src:{s['id']}", "source": s["id"], "name": s["name"], "kind": s["kind"],
                    "authority": pack.source_kinds[s["kind"]].authority}
                   for s in data["sources"] if s["id"] in used_sources]
        return {"entity": entity, "sources": sources, "observations": observations,
                "facts": list(facts.values()), "conclusions": list(conclusions.values()), "edges": edges}
