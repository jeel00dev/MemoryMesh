"""A memory as a file: export everything needed to rebuild it, import it by replaying its evidence in order (the
decisions come out the same), or delete it."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from .engine import EntityDef
from .inputs import ClaimIn, ObservationIn
from .interface import MeshError, check_name

if TYPE_CHECKING:
    from .engine import Engine
    from .policy import DomainPack
    from .store import Store

EXPORT_FORMAT = "memorymesh.export"


class Transfer:
    """Mixed into MeshService, whose store and engine it uses."""

    store: Store
    engine: Engine
    packs: dict[str, DomainPack]

    if TYPE_CHECKING:
        def _pack(self, tenant: str) -> DomainPack: ...

    def delete(self, tenant: str) -> dict[str, Any]:
        """Delete a memory and everything in it."""
        self._pack(tenant)
        counts = self.store.counts(tenant)
        self.store.drop_tenant(tenant)
        self.engine.forget(tenant)
        return {"deleted": tenant, **counts}

    def export(self, tenant: str) -> dict[str, Any]:
        """Everything needed to rebuild this memory: its sources, subjects and every piece of evidence in the order
        it was recorded, with the typed facts it carried (as read, for messages the local model read)."""
        pack = self._pack(tenant)
        extractors = self.store.observation_extractors(tenant)
        aliases: dict[str, list[str]] = {}
        for alias, entity in self.store.aliases(tenant):
            aliases.setdefault(entity, []).append(alias)
        return {
            "format": EXPORT_FORMAT, "version": 1, "exported_at": datetime.now(UTC), "memory": tenant,
            "domain": pack.pack, "policy": pack.policy_version, "counts": self.store.counts(tenant),
            "sources": [{"id": s["id"], "kind": s["kind"], "name": s["name"]} for s in self.store.sources(tenant)],
            "subjects": [{"id": e["id"], "type": e["type"], "name": e["name"], "aliases": aliases.get(e["id"], [])}
                         for e in self.store.entities(tenant)],
            "observations": [{
                "id": o["id"], "source": o["source_id"], "external_id": o["external_id"], "text": o["content"],
                "reported_at": o["reported_at"], "recorded_at": o["recorded_at"], "quotes": o["quotes"],
                "amends": o["amends"], "retracts": o["retracts"], "extractor": extractors.get(o["id"], "structured"),
                "claims": o["payload"].get("claims", []),
            } for o in self.store.observations(tenant)],
        }

    def import_memory(self, tenant: str, doc: dict[str, Any], replace: bool = False) -> dict[str, Any]:
        """Rebuild an exported memory under `tenant` by replaying its evidence in order. Decisions are a pure
        function of the evidence and the policy, so the result matches the original."""
        check_name(tenant)
        if doc.get("format") != EXPORT_FORMAT or doc.get("version") != 1:
            raise MeshError("bad_export", "this is not a MemoryMesh export (version 1)",
                            "Export a memory with GET /v1/memories/{memory}/export.", 422)
        domain = doc.get("domain")
        if domain not in self.packs:
            raise MeshError("unknown_domain", f"no domain pack {domain!r}", f"Packs: {', '.join(sorted(self.packs))}.", 422)
        if self.store.tenant(tenant) is not None and not replace:
            raise MeshError("exists", f"a memory named {tenant!r} exists", "Choose another name, or pass replace=true.", 409)
        sources = {s["id"]: (s["kind"], s.get("name") or s["id"]) for s in doc.get("sources", [])}
        subjects = {e["id"]: EntityDef(type=e.get("type"), name=e.get("name"), aliases=list(e.get("aliases") or []))
                    for e in doc.get("subjects", [])}
        self.engine.create_tenant(tenant, domain, sources, subjects, replace=replace)
        try:
            for o in doc.get("observations", []):
                self.engine.ingest(tenant, ObservationIn(
                    id=o["id"], source=o["source"], external_id=o.get("external_id"), text=o.get("text"),
                    recorded_at=o["recorded_at"], reported_at=o.get("reported_at"), quotes=o.get("quotes"),
                    amends=o.get("amends"), retracts=o.get("retracts"), extractor=o.get("extractor") or "structured",
                    claims=[ClaimIn.model_validate(c) for c in o.get("claims", [])]))
        except Exception:
            self.store.drop_tenant(tenant)  # no half-built memory
            self.engine.forget(tenant)
            raise
        return {"memory": tenant, "domain": domain, **self.store.counts(tenant)}
