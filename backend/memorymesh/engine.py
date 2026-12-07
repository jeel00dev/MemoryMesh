"""The write path: evidence in, explained decisions out.

One observation is processed in one transaction:

1. append it to the observation log (idempotent: retries and exact duplicates are no-ops);
2. turn each claim into a typed key, checking it against the domain pack;
3. recompute the timeline of every affected key, resuming from the last stored
   checkpoint that the new evidence cannot reach, so a write costs what it changes
   rather than the length of the key's history;
4. classify what each claim changed, with the rule that fired and a reason;
5. write claim statuses, evidence links, bitemporal beliefs, checkpoints, derived
   conclusions and decisions.

Writes take a lock on the tenant (its recorded time only moves forward) and on
each affected key. `Engine(..., incremental=False)` recomputes every key from all
of its claims: the reference that tests/test_incremental.py compares against.
"""

from __future__ import annotations

import difflib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from .adjudicate import classify, fmt_time, show_interval, status_changes
from .derive import derive
from .extract import Extraction, Extractor, slugify
from .inputs import ClaimIn, ObservationIn
from .model import (
    Action,
    Claim,
    ClaimStatus,
    Decision,
    Interval,
    Key,
    StatusChange,
    Timeline,
)
from .policy import AttributeSpec, DomainPack, PolicyError
from .store import Store
from .timeline import Seed, compute

_ROLE = {ClaimStatus.ACCEPTED: "support", ClaimStatus.DISPUTED: "support", ClaimStatus.CORROBORATING: "corroboration"}


class ClockError(ValueError):
    """Raised when evidence would be recorded before evidence already recorded."""


@dataclass
class IngestResult:
    observation_id: str
    recorded_at: datetime
    decisions: list[Decision] = field(default_factory=list)
    duplicate_of: str | None = None


@dataclass
class EntityDef:
    type: str | None = None
    name: str | None = None
    aliases: list[str] = field(default_factory=list)


def _check_type(spec: AttributeSpec, value: Any, attribute: str) -> None:
    ok = {
        "string": isinstance(value, str),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
    }[spec.value_type]
    if not ok:
        hint = ""
        if spec.value_type == "string" and isinstance(value, float):
            hint = " (quote version numbers in YAML: 3.10 would be read as the number 3.1)"
        raise PolicyError(f"{attribute} expects a {spec.value_type}, got {value!r}{hint}")


def _describe(intervals: list[Interval]) -> str:
    if not intervals:
        return "no justified conclusion"
    return "; ".join(f"{show_interval(iv)} {fmt_time(iv.start)} → {fmt_time(iv.end)}"
                     for iv in sorted(intervals, key=lambda iv: iv.start))


def _scope_label(scope: dict[str, str]) -> str:
    return ", ".join(f"{k}={v}" for k, v in scope.items()) or "no context"


class Engine:
    def __init__(self, store: Store, packs: dict[str, DomainPack], incremental: bool = True):
        self.store = store
        self.packs = packs
        self.incremental = incremental
        self._tenant_packs: dict[str, DomainPack] = {}
        self._sources: dict[tuple[str, str], dict[str, Any]] = {}

    # ----------------------------------------------------------------- setup
    def pack_for(self, tenant: str) -> DomainPack:
        pack = self._tenant_packs.get(tenant)
        if pack is None:
            row = self.store.tenant(tenant)
            if row is None:
                raise KeyError(f"unknown tenant {tenant!r}")
            pack = self._tenant_packs[tenant] = self.packs[row["pack"]]
        return pack

    def forget(self, tenant: str) -> None:
        """Drop what this engine cached about a memory (after deleting it)."""
        self._tenant_packs.pop(tenant, None)
        self._sources = {k: v for k, v in self._sources.items() if k[0] != tenant}

    def create_tenant(self, tenant: str, pack: str, sources: dict[str, tuple[str, str]],
                      entities: dict[str, EntityDef] | None = None, replace: bool = False) -> None:
        if pack not in self.packs:
            raise PolicyError(f"unknown pack {pack!r}; available: {sorted(self.packs)}")
        domain = self.packs[pack]
        for source_id, (kind, _) in sources.items():
            if kind not in domain.source_kinds:
                raise PolicyError(f"source {source_id}: kind {kind!r} is not declared in pack {pack}")
        self._tenant_packs.pop(tenant, None)
        self._sources = {k: v for k, v in self._sources.items() if k[0] != tenant}
        if replace:
            self.store.drop_tenant(tenant)
        with self.store.transaction() as tx:
            tx.create_tenant(tenant, pack)
            for source_id, (kind, name) in sources.items():
                tx.upsert_source(tenant, source_id, kind, name)
            for entity_id, entity in (entities or {}).items():
                tx.upsert_entity(tenant, entity_id, entity.type, entity.name)
                for alias in entity.aliases:
                    tx.add_alias(tenant, alias, entity_id)

    def _source(self, tx: Store, tenant: str, source_id: str) -> dict[str, Any]:
        source = self._sources.get((tenant, source_id))
        if source is None:
            source = tx.source(tenant, source_id)
            if source is None:
                raise KeyError(f"unknown source {source_id!r} for tenant {tenant!r}")
            self._sources[(tenant, source_id)] = source
        return source

    # ---------------------------------------------------------------- ingest
    def ingest(self, tenant: str, obs: ObservationIn) -> IngestResult:
        pack = self.pack_for(tenant)
        with self.store.transaction() as tx:
            tenant_row = tx.lock_tenant(tenant)
            recorded_at = obs.recorded_at or datetime.now(UTC)
            source = self._source(tx, tenant, obs.source)
            # A retry is recognised before the clock check: re-delivering old evidence is harmless.
            duplicate = tx.find_duplicate(tenant, obs.id, source["id"], obs.external_id, obs.content_hash())
            if duplicate:
                return IngestResult(duplicate, recorded_at, duplicate_of=duplicate)
            last = tenant_row["last_recorded_at"]
            if last is not None and recorded_at < last:
                raise ClockError(
                    f"recorded_at {recorded_at.isoformat()} is earlier than evidence already recorded at "
                    f"{last.isoformat()}; MemoryMesh never rewrites what it already knew. Backdate the "
                    f"effective time (valid_from) instead."
                )

            obs_id = obs.id or f"obs-{uuid.uuid4().hex[:10]}"
            tx.insert_observation(tenant, {
                "id": obs_id, "source_id": source["id"], "external_id": obs.external_id, "content": obs.text,
                "payload": obs.model_dump(mode="json", include={"claims"}), "content_hash": obs.content_hash(),
                "reported_at": obs.reported_at, "recorded_at": recorded_at, "quotes": obs.quotes,
                "amends": obs.amends, "retracts": obs.retracts,
            })

            new = [self._normalize(tx, tenant, pack, source, obs, obs_id, i, ci, recorded_at)
                   for i, ci in enumerate(obs.claims, 1)]
            # An amendment or retraction of this observation may have arrived first.
            amender, retractor = tx.follow_ups(tenant, obs_id, source["id"]) if new else (None, None)
            for claim, _, _ in new:
                claim.superseded_by, claim.retracted_by = amender, retractor

            amended = tx.claims_of_observation(tenant, obs.amends, source["id"]) if obs.amends else []
            retracted = tx.claims_of_observation(tenant, obs.retracts, source["id"]) if obs.retracts else []

            keyed = [claim for claim, _, missing in new if not missing]
            keys = sorted({c.key for c in keyed} | {c.key for c in amended} | {c.key for c in retracted})
            tx.lock_keys(tenant, keys)
            # Each key is recomputed from the last checkpoint this observation cannot reach.
            reach: dict[Key, datetime | None] = {}
            for c in [*keyed, *amended, *retracted]:
                t = self._reach(tx, tenant, c)
                reach[c.key] = None if (t is None or reach.get(c.key, t) is None) else min(reach.get(c.key, t), t)
            seeds = {k: self._seed(tx, tenant, pack, k, reach[k]) for k in keys}
            claims_by_key = {k: self._load(tx, tenant, pack, k, seeds[k]) for k in keys}
            stored_status = {c.id: c.status for cs in claims_by_key.values() for c in cs}
            before = {k: compute(k, cs, pack.attribute(k.attribute), seeds[k]) for k, cs in claims_by_key.items()}

            # Apply the amendment or retraction, in the database and in the loaded claim sets.
            for targets, column in ((amended, "superseded_by"), (retracted, "retracted_by")):
                if targets:
                    tx.mark(tenant, [c.id for c in targets], column, obs_id)
                    ids = {c.id for c in targets}
                    for cs in claims_by_key.values():
                        for c in cs:
                            if c.id in ids:
                                setattr(c, column, obs_id)

            latest: dict[Key, Timeline] = dict(before)
            decisions: list[Decision] = []
            for claim, scope, missing in new:
                spec = pack.attribute(claim.key.attribute)
                if missing:
                    claim.status, claim.status_reason = ClaimStatus.NEEDS_SCOPE, f"missing {', '.join(missing)}"
                    tx.insert_claim(tenant, claim, scope)
                    decisions.append(Decision(
                        Action.DEFER, "D-DEFER-SCOPE",
                        f"Ambiguous context: {claim.key.attribute} depends on {' and '.join(missing)}, which this "
                        f"evidence does not state. Which {' and '.join(missing)} does it apply to? Kept aside; "
                        f"nothing changed.",
                        claim.id, obs_id, claim.key,
                    ))
                    continue
                tx.insert_claim(tenant, claim, scope)
                key_claims = claims_by_key[claim.key]
                key_claims.append(claim)
                after = compute(claim.key, key_claims, spec, seeds[claim.key])
                previous = latest[claim.key]
                # Other contexts (or members) only matter when this key had no history yet.
                needs_context = spec.cardinality == "many" or previous.empty
                decisions.append(classify(
                    claim, previous, after, spec, {c.id: c for c in key_claims},
                    neighbours=self._neighbours(tx, tenant, claim, spec) if needs_context else None,
                    superseded=amended,
                ))
                latest[claim.key] = after

            if obs.amends and not amended:
                for d in decisions:
                    d.reason += (f" This amends {obs.amends}, which has not arrived yet; it will count as "
                                 f"superseded when it does.")

            # Keys reached only through an amendment or a retraction.
            follow_on: list[StatusChange] = []
            touched = {c.key for c in keyed}
            for k in keys:
                if k in touched:
                    continue
                latest[k] = compute(k, claims_by_key[k], pack.attribute(k.attribute), seeds[k])
                follow_on += status_changes(None, before[k], latest[k], {c.id: c for c in claims_by_key[k]})
            if obs.retracts and not obs.claims:
                decisions.append(Decision(
                    Action.MODIFY, "D-MODIFY-RETRACTION",
                    f"{source['name']} withdrew {obs.retracts}. Its claims no longer count; affected state and "
                    f"dependent conclusions were recomputed. The withdrawn evidence stays on record.",
                    None, obs_id, retracted[0].key if retracted else None, follow_on,
                ))
            elif follow_on and decisions:
                decisions[0].affected.extend(follow_on)

            by_id = {c.id: c for cs in claims_by_key.values() for c in cs}
            for k in keys:
                final = latest[k]
                changed = {cid: s for cid, s in final.statuses.items() if stored_status.get(cid) != s[0]}
                tx.update_statuses(tenant, changed)
                self._link(tx, tenant, k, final, by_id, recorded_at)
                tx.replace_checkpoints(tenant, k, final.resumed_after, final.checkpoints, pack.policy_version)
                closed, opened = tx.materialize(tenant, k, final.intervals, recorded_at, since=final.since)
                if closed or opened:
                    effects = self._rederive(tx, tenant, pack, k, recorded_at, final.since)
                    owner = next((d for d in decisions if d.key == k), decisions[0] if decisions else None)
                    if owner is not None:
                        owner.effects.extend(effects)
            for d in decisions:
                tx.insert_decision(tenant, d, pack.policy_version, recorded_at)
            tx.set_clock(tenant, recorded_at)
        return IngestResult(obs_id, recorded_at, decisions)

    # --------------------------------------------------------------- helpers
    def _normalize(self, tx: Store, tenant: str, pack: DomainPack, source: dict[str, Any], obs: ObservationIn,
                   obs_id: str, index: int, ci: ClaimIn, recorded_at: datetime
                   ) -> tuple[Claim, dict[str, str], list[str]]:
        spec = pack.attribute(ci.attribute)
        if spec.derived:
            raise PolicyError(f"{ci.attribute} is derived by rules and cannot be asserted directly")
        unknown = sorted(set(ci.scope) - set(spec.scope_dims))
        if unknown:
            raise PolicyError(f"{ci.attribute} does not take context {unknown}; allowed: {spec.scope_dims}")
        missing = [d for d in spec.required_scope if d not in ci.scope]
        _check_type(spec, ci.value, ci.attribute)
        entity, exists = tx.lookup_entity(tenant, ci.entity)
        if not exists:
            tx.upsert_entity(tenant, entity, spec.entity_type, None)
        member, value = (str(ci.value), ci.present) if spec.cardinality == "many" else ("", ci.value)
        claim = Claim(
            id=f"{obs_id}#{index}",
            observation_id=obs_id,
            source_id=source["id"],
            source_kind=source["kind"],
            key=Key.make(entity, ci.attribute, ci.scope, member),
            value=value,
            modality=ci.modality,
            valid_from=ci.valid_from or obs.reported_at or recorded_at,
            valid_to=ci.valid_to,
            start_exact=ci.start_exact if ci.start_exact is not None else ci.valid_from is not None,
            authority=pack.authority_of(source["kind"], ci.attribute),
            recorded_at=recorded_at,
            quotes_observation=obs.quotes,
            amends_observation=obs.amends,
            evidence=ci.evidence,
            extractor=obs.extractor,
        )
        return claim, dict(ci.scope), missing

    # ------------------------------------------------------------- free text
    def resolve_mention(self, tenant: str, mention: str) -> str:
        """Map a name as written ("Server A", "srv-a") to an entity id; unknown names become new ids."""
        entity, exists = self.store.lookup_entity(tenant, mention)
        if exists:
            return entity
        slug = slugify(mention)
        entity, exists = self.store.lookup_entity(tenant, slug)
        if exists:
            return entity
        by_slug = {slugify(name): entity_id for name, entity_id in self.store.entity_names(tenant)}
        close = difflib.get_close_matches(slug, list(by_slug), n=1, cutoff=0.88)
        return by_slug[close[0]] if close else slug

    def ingest_text(self, tenant: str, extractor: Extractor, *, source: str, text: str,
                    recorded_at: datetime | None = None, reported_at: datetime | None = None, id: str | None = None,
                    external_id: str | None = None, quotes: str | None = None, amends: str | None = None,
                    retracts: str | None = None) -> tuple[IngestResult, Extraction]:
        """Extract claims from free text with the local model, then ingest them like any other evidence."""
        if extractor.pack.pack != self.pack_for(tenant).pack:
            raise PolicyError(f"extractor uses pack {extractor.pack.pack}, tenant uses {self.pack_for(tenant).pack}")
        kind = self._source(self.store, tenant, source)["kind"]
        reference = reported_at or recorded_at or datetime.now(UTC)
        extraction = extractor.extract(text, source_kind=kind, reference=reference,
                                       resolve=lambda mention: self.resolve_mention(tenant, mention))
        observation = ObservationIn(
            id=id, source=source, external_id=external_id, text=text, recorded_at=recorded_at,
            reported_at=reported_at, quotes=quotes, amends=amends, retracts=retracts, claims=extraction.claims,
            extractor=extraction.extractor,
        )
        return self.ingest(tenant, observation), extraction

    def _neighbours(self, tx: Store, tenant: str, claim: Claim, spec: AttributeSpec) -> list[tuple[str, Any]]:
        """Values of the same entity and attribute in other contexts (or other members) at the claim's time."""
        if claim.anchor is None:
            return []
        out: list[tuple[str, Any]] = []
        for row in tx.beliefs_at(tenant, claim.key.entity, claim.key.attribute, claim.anchor, claim.recorded_at):
            if row["status"] != "accepted":
                continue
            if spec.cardinality == "many":
                if row["scope_key"] == claim.key.scope_key and row["member"] != claim.key.member and row["value"] is True:
                    out.append((row["member"], row["member"]))
            elif row["scope_key"] != claim.key.scope_key:
                out.append((_scope_label(row["scope"]), row["value"]))
        return out

    def _rederive(self, tx: Store, tenant: str, pack: DomainPack, premise: Key, recorded_at: datetime,
                  since: datetime | None) -> list[str]:
        """Recompute conclusions that read `premise`, whose beliefs changed from `since` on.

        Only conclusions that this change can reach are recomputed. A conclusion with a
        single rule is recomputed from the start of the derived belief that covers (or
        ends at) `since`, because that belief may now extend or merge; otherwise, and in
        full mode, the whole derived timeline is recomputed. Chains are followed.
        """
        effects: list[str] = []
        queue: list[tuple[Key, datetime | None]] = [(premise, since)]
        while queue:
            changed, changed_since = queue.pop(0)
            if changed.member:
                continue  # map rules read single-valued premises only
            for target_attr in dict.fromkeys(d.target for d in pack.derivations_from(changed.attribute)):
                target = Key(changed.entity, target_attr, changed.scope_key)
                rules = pack.derivations_to(target_attr)
                start = None
                if self.incremental and changed_since is not None and len(rules) == 1:
                    start = tx.derived_start_before(tenant, target, changed_since) or changed_since
                inputs = [(rule, pk, tx.current_intervals(tenant, pk, since=start))
                          for rule in rules for pk in [Key(changed.entity, rule.premise, changed.scope_key)]]
                closed, opened = tx.materialize(tenant, target, derive(inputs), recorded_at, derived=True,
                                                since=start)
                if closed or opened:
                    was, now = _describe(closed), _describe(opened)
                    effects.append(f"{target.label()}: {was}  ⟶  {now}" if was != now else
                                   f"{target.label()}: still {now}, now justified by the revised premise")
                    queue.append((target, start))
        return effects

    # ------------------------------------------------------- incremental state
    def _reach(self, tx: Store, tenant: str, claim: Claim) -> datetime | None:
        """Earliest effective time this claim can affect: its anchor, or that of what it quotes."""
        t = claim.anchor
        if claim.quotes_observation and t is not None:
            quoted = [c.anchor for c in tx.claims_of_observations(tenant, claim.key, {claim.quotes_observation})]
            if any(a is None for a in quoted):
                return None
            t = min([t, *quoted])  # type: ignore[type-var]
        return t

    def _seed(self, tx: Store, tenant: str, pack: DomainPack, key: Key, reach: datetime | None) -> Seed | None:
        """The checkpoint of the last group that evidence anchored at `reach` cannot join or change."""
        if not self.incremental or reach is None:
            return None
        window = timedelta(seconds=pack.attribute(key.attribute).conflict_window_seconds)
        return tx.checkpoint_before(tenant, key, reach - window, pack.policy_version)

    def _load(self, tx: Store, tenant: str, pack: DomainPack, key: Key, seed: Seed | None) -> list[Claim]:
        """Claims a sweep resuming from `seed` needs, plus the origins that copies among them quote."""
        after = seed.after(pack.attribute(key.attribute).conflict_window_seconds) if seed else None
        claims = tx.claims_for_key(tenant, key, after)
        have = {c.id for c in claims}
        fetched = {c.observation_id for c in claims}
        wanted = {c.quotes_observation for c in claims if c.quotes_observation} - fetched
        while wanted:
            more = [c for c in tx.claims_of_observations(tenant, key, wanted) if c.id not in have]
            claims += more
            have |= {c.id for c in more}
            fetched |= wanted
            wanted = {c.quotes_observation for c in more if c.quotes_observation} - fetched
        return claims

    @staticmethod
    def _link(tx: Store, tenant: str, key: Key, final: Timeline, claims: dict[str, Claim],
              recorded_at: datetime) -> None:
        """Record which reprocessed claims support or corroborate the key, and where in valid time."""
        wanted: dict[str, tuple[str, Any, datetime]] = {}
        for cid, (status, _) in final.statuses.items():
            role = _ROLE.get(status)
            claim = claims.get(cid)
            if role and claim is not None and claim.anchor is not None:
                wanted[cid] = (role, claim.value, final.positions.get(cid, claim.anchor))
        current = tx.open_links(tenant, list(final.statuses))
        ended = [cid for cid in final.statuses if cid in current and current[cid] != wanted.get(cid)]
        started = [(cid, *wanted[cid]) for cid in final.statuses if cid in wanted and current.get(cid) != wanted[cid]]
        tx.set_links(tenant, key, ended, started, recorded_at)
