"""PostgreSQL access for MemoryMesh. All SQL lives here."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import resources
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg.types.range import Range

from .model import (
    Alternative,
    Claim,
    ClaimStatus,
    Decision,
    Interval,
    Key,
    Modality,
    parse_scope_key,
)
from .timeline import Seed

DEFAULT_DSN = "postgresql://memorymesh:memorymesh@127.0.0.1:5433/memorymesh"
SCHEMA_VERSION = "2"
_END = "coalesce(upper(valid), 'infinity'::timestamptz)"  # matches the belief_current_end index
_KEY = "tenant = %s AND entity_id = %s AND attribute = %s AND scope_key = %s AND member = %s"
_FEW = 64  # current beliefs one write usually touches, read in index order

_TABLES_BY_DEPENDENCY = ("inbox", "checkpoint", "evidence", "belief", "decision", "claim", "observation",
                         "entity_alias", "entity", "source", "tenant")


class SchemaError(RuntimeError):
    pass


def connect(dsn: str | None = None) -> psycopg.Connection:
    conn = psycopg.connect(dsn or os.environ.get("MEMORYMESH_DSN", DEFAULT_DSN), row_factory=dict_row,
                           autocommit=True)
    conn.execute("SET TIME ZONE 'UTC'")
    return conn


def _claim(row: dict[str, Any]) -> Claim:
    return Claim(
        id=row["id"],
        observation_id=row["observation_id"],
        source_id=row["source_id"],
        source_kind=row["source_kind"],
        key=Key(row["entity_id"], row["attribute"], row["scope_key"], row["member"]),
        value=row["value"],
        modality=Modality(row["modality"]),
        valid_from=row["valid_from"],
        valid_to=row["valid_to"],
        start_exact=row["start_exact"],
        authority=row["authority"],
        recorded_at=row["recorded_at"],
        quotes_observation=row["quotes_observation"],
        amends_observation=row["amends_observation"],
        superseded_by=row["superseded_by"],
        retracted_by=row["retracted_by"],
        evidence=row["evidence"],
        status=ClaimStatus(row["status"]) if row["status"] != "pending" else None,
        status_reason=row["status_reason"],
        extractor=row["extractor"],
    )


def interval_from_row(row: dict[str, Any]) -> Interval:
    """A stored belief as an interval. Its evidence lives in the evidence table, not here."""
    return Interval(
        start=row["valid"].lower,
        end=row["valid"].upper,
        status=row["status"],
        value=row["value"],
        alternatives=[Alternative(v) for v in row["alternatives"]],
        start_exact=row["start_exact"],
        earliest_start=row["earliest_start"],
        justification=row["justification"],
    )


class Store:
    def __init__(self, conn: psycopg.Connection):
        self.conn = conn

    # ---------------------------------------------------------------- setup
    @contextmanager
    def transaction(self) -> Iterator[Store]:
        with self.conn.transaction():
            yield self

    def init_schema(self, reset: bool = False) -> None:
        """Create the schema. `reset` drops every engine table first (the extraction cache is kept)."""
        with self.transaction():
            if reset:
                for table in (*_TABLES_BY_DEPENDENCY, "meta"):
                    self.conn.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
            row = self.conn.execute(
                "SELECT to_regclass('belief') IS NOT NULL AS belief, to_regclass('meta') IS NOT NULL AS meta"
            ).fetchone()
            if row["belief"]:
                version = None
                if row["meta"]:
                    found = self.conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
                    version = found["value"] if found else None
                if version != SCHEMA_VERSION:
                    raise SchemaError(
                        f"the database holds schema version {version or 1}; this code needs {SCHEMA_VERSION}. "
                        f"Run `mm init --reset` (drops stored memories, keeps the extraction cache; scenarios can "
                        f"be replayed)."
                    )
            self.conn.execute(resources.files("memorymesh").joinpath("schema.sql").read_text())
            self.conn.execute(
                """INSERT INTO meta (key, value) VALUES ('schema_version', %s)
                   ON CONFLICT (key) DO UPDATE SET value = excluded.value""", (SCHEMA_VERSION,))

    def drop_tenant(self, tenant: str) -> None:
        with self.transaction():
            for table in _TABLES_BY_DEPENDENCY:
                column = "id" if table == "tenant" else "tenant"
                self.conn.execute(f"DELETE FROM {table} WHERE {column} = %s", (tenant,))

    def create_tenant(self, tenant: str, pack: str) -> None:
        self.conn.execute("INSERT INTO tenant (id, pack) VALUES (%s, %s)", (tenant, pack))

    def tenant(self, tenant: str) -> dict[str, Any] | None:
        return self.conn.execute("SELECT * FROM tenant WHERE id = %s", (tenant,)).fetchone()

    def tenants(self) -> list[dict[str, Any]]:
        return self.conn.execute("SELECT * FROM tenant ORDER BY id").fetchall()

    def lock_tenant(self, tenant: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM tenant WHERE id = %s FOR UPDATE", (tenant,)).fetchone()
        if row is None:
            raise KeyError(f"unknown tenant {tenant!r}")
        return row

    def set_clock(self, tenant: str, recorded_at: datetime) -> None:
        self.conn.execute("UPDATE tenant SET last_recorded_at = %s WHERE id = %s", (recorded_at, tenant))

    def lock_keys(self, tenant: str, keys: list[Key]) -> None:
        # Serialises writers per key; writers of different keys proceed in parallel. Locks are
        # taken in sorted order (unnest preserves array order) so concurrent writers cannot deadlock.
        if not keys:
            return
        names = sorted(f"{tenant}|{k.entity}|{k.attribute}|{k.scope_key}|{k.member}" for k in keys)
        self.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(k, 0)) FROM unnest(%s::text[]) AS k",
                          (names,)).fetchall()

    # -------------------------------------------------- sources and entities
    def upsert_source(self, tenant: str, source_id: str, kind: str, name: str) -> None:
        self.conn.execute(
            """INSERT INTO source (tenant, id, kind, name) VALUES (%s, %s, %s, %s)
               ON CONFLICT (tenant, id) DO UPDATE SET kind = excluded.kind, name = excluded.name""",
            (tenant, source_id, kind, name),
        )

    def source(self, tenant: str, source_id: str) -> dict[str, Any] | None:
        return self.conn.execute("SELECT * FROM source WHERE tenant = %s AND id = %s", (tenant, source_id)).fetchone()

    def upsert_entity(self, tenant: str, entity_id: str, type_: str | None, name: str | None) -> None:
        self.conn.execute(
            """INSERT INTO entity (tenant, id, type, name) VALUES (%s, %s, %s, %s)
               ON CONFLICT (tenant, id) DO UPDATE
               SET type = COALESCE(excluded.type, entity.type), name = COALESCE(excluded.name, entity.name)""",
            (tenant, entity_id, type_, name),
        )

    def add_alias(self, tenant: str, alias: str, entity_id: str) -> None:
        self.conn.execute(
            """INSERT INTO entity_alias (tenant, alias, entity_id) VALUES (%s, %s, %s)
               ON CONFLICT (tenant, alias) DO UPDATE SET entity_id = excluded.entity_id""",
            (tenant, alias.lower(), entity_id),
        )

    def lookup_entity(self, tenant: str, name: str) -> tuple[str, bool]:
        """Resolve a name or alias to an entity id; the flag says whether the entity already exists."""
        row = self.conn.execute(
            """SELECT (SELECT id FROM entity WHERE tenant = %(t)s AND id = %(n)s) AS direct,
                      (SELECT entity_id FROM entity_alias WHERE tenant = %(t)s AND alias = lower(%(n)s)) AS alias""",
            {"t": tenant, "n": name},
        ).fetchone()
        if row["direct"]:
            return row["direct"], True
        if row["alias"]:
            return row["alias"], True
        return name, False

    def resolve_entity(self, tenant: str, name: str) -> str:
        return self.lookup_entity(tenant, name)[0]

    def entity_names(self, tenant: str) -> list[tuple[str, str]]:
        """Every (name, entity id) pair: ids, display names and aliases."""
        rows = self.conn.execute(
            """SELECT id AS name, id FROM entity WHERE tenant = %(t)s
               UNION SELECT name, id FROM entity WHERE tenant = %(t)s AND name IS NOT NULL
               UNION SELECT alias, entity_id FROM entity_alias WHERE tenant = %(t)s""",
            {"t": tenant},
        ).fetchall()
        return [(r["name"], r["id"]) for r in rows]

    # ------------------------------------------------------ extraction cache
    def get_extraction(self, key: str) -> dict[str, Any] | None:
        return self.conn.execute("SELECT * FROM extraction_cache WHERE key = %s", (key,)).fetchone()

    def put_extraction(self, key: str, model: str, prompt_version: str, output: dict[str, Any],
                       prompt_tokens: int, completion_tokens: int, latency_ms: float) -> None:
        self.conn.execute(
            """INSERT INTO extraction_cache (key, model, prompt_version, output, prompt_tokens, completion_tokens,
                                             latency_ms)
               VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (key) DO NOTHING""",
            (key, model, prompt_version, Jsonb(output), prompt_tokens, completion_tokens, latency_ms),
        )

    # ---------------------------------------------------------- observations
    def find_duplicate(self, tenant: str, obs_id: str | None, source_id: str, external_id: str | None,
                       content_hash: str) -> str | None:
        """Same observation id, same producer event id, or identical content from the same source."""
        row = self.conn.execute(
            """SELECT id FROM observation WHERE tenant = %(t)s
               AND (id = %(id)s OR (source_id = %(s)s AND (external_id = %(x)s OR content_hash = %(h)s)))
               ORDER BY (id = %(id)s) DESC NULLS LAST LIMIT 1""",
            {"t": tenant, "id": obs_id, "s": source_id, "x": external_id, "h": content_hash},
        ).fetchone()
        return row["id"] if row else None

    def insert_observation(self, tenant: str, row: dict[str, Any]) -> None:
        self.conn.execute(
            """INSERT INTO observation (tenant, id, source_id, external_id, content, payload, content_hash,
                                        reported_at, recorded_at, quotes, amends, retracts)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (tenant, row["id"], row["source_id"], row.get("external_id"), row.get("content"),
             Jsonb(row.get("payload", {})), row["content_hash"], row.get("reported_at"), row["recorded_at"],
             row.get("quotes"), row.get("amends"), row.get("retracts")),
        )

    def observation(self, tenant: str, obs_id: str) -> dict[str, Any] | None:
        return self.conn.execute(
            """SELECT o.*, s.kind AS source_kind, s.name AS source_name FROM observation o
               JOIN source s ON s.tenant = o.tenant AND s.id = o.source_id
               WHERE o.tenant = %s AND o.id = %s""",
            (tenant, obs_id),
        ).fetchone()

    def observations(self, tenant: str) -> list[dict[str, Any]]:
        return self.conn.execute(
            """SELECT o.*, s.kind AS source_kind, s.name AS source_name FROM observation o
               JOIN source s ON s.tenant = o.tenant AND s.id = o.source_id
               WHERE o.tenant = %s ORDER BY o.recorded_at, o.id""",
            (tenant,),
        ).fetchall()

    def follow_ups(self, tenant: str, target: str, source_id: str) -> tuple[str | None, str | None]:
        """Observations that already amend or retract `target` (evidence that arrived out of order)."""
        rows = self.conn.execute(
            """SELECT id, amends, retracts FROM observation WHERE tenant = %(t)s AND source_id = %(s)s
               AND (amends = %(o)s OR retracts = %(o)s) ORDER BY recorded_at""",
            {"t": tenant, "s": source_id, "o": target},
        ).fetchall()
        amender = next((r["id"] for r in rows if r["amends"] == target), None)
        retractor = next((r["id"] for r in rows if r["retracts"] == target), None)
        return amender, retractor

    # ---------------------------------------------------------------- claims
    def insert_claim(self, tenant: str, c: Claim, scope: dict[str, str]) -> None:
        self.conn.execute(
            """INSERT INTO claim (tenant, id, observation_id, source_id, source_kind, entity_id, attribute, scope,
                                  scope_key, member, value, modality, valid_from, valid_to, start_exact, authority,
                                  recorded_at, quotes_observation, amends_observation, superseded_by, retracted_by,
                                  evidence, extractor, status, status_reason)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                       %s)""",
            (tenant, c.id, c.observation_id, c.source_id, c.source_kind, c.key.entity, c.key.attribute, Jsonb(scope),
             c.key.scope_key, c.key.member, Jsonb(c.value), c.modality.value, c.valid_from, c.valid_to,
             c.start_exact, c.authority, c.recorded_at, c.quotes_observation, c.amends_observation,
             c.superseded_by, c.retracted_by, c.evidence, c.extractor, c.status.value if c.status else "pending",
             c.status_reason or ""),
        )

    def claims_for_key(self, tenant: str, key: Key, after: datetime | None = None) -> list[Claim]:
        """Claims of `key`; with `after`, those a sweep resuming after that instant must reprocess.

        That is every claim anchored later, plus earlier copies whose origin is anchored later.
        The caller adds the origins that copies quote (`claims_of_observations`).
        """
        params = {"t": tenant, "e": key.entity, "a": key.attribute, "s": key.scope_key, "m": key.member,
                  "after": after}
        same_key = "c.tenant = %(t)s AND c.entity_id = %(e)s AND c.attribute = %(a)s AND c.scope_key = %(s)s " \
                   "AND c.member = %(m)s AND c.status <> 'needs_scope'"
        if after is None:
            sql = f"SELECT c.* FROM claim c WHERE {same_key} ORDER BY c.id"
        else:
            sql = f"""SELECT c.* FROM claim c WHERE {same_key} AND c.valid_from > %(after)s
                      UNION ALL
                      SELECT c.* FROM claim c WHERE {same_key} AND c.valid_from <= %(after)s
                      AND c.quotes_observation IS NOT NULL AND EXISTS (
                          SELECT 1 FROM claim o WHERE o.tenant = c.tenant AND o.observation_id = c.quotes_observation
                          AND o.entity_id = c.entity_id AND o.attribute = c.attribute AND o.scope_key = c.scope_key
                          AND o.member = c.member AND o.valid_from > %(after)s)"""
        return [_claim(r) for r in self.conn.execute(sql, params).fetchall()]

    def claims_of_observations(self, tenant: str, key: Key, observation_ids: set[str]) -> list[Claim]:
        """Claims of `key` made by the given observations (the origins that copies quote)."""
        if not observation_ids:
            return []
        rows = self.conn.execute(
            """SELECT * FROM claim WHERE tenant = %s AND entity_id = %s AND attribute = %s AND scope_key = %s
               AND member = %s AND observation_id = ANY(%s) AND status <> 'needs_scope'""",
            (tenant, key.entity, key.attribute, key.scope_key, key.member, sorted(observation_ids)),
        ).fetchall()
        return [_claim(r) for r in rows]

    def claims_of_observation(self, tenant: str, obs_id: str, source_id: str | None = None) -> list[Claim]:
        sql = "SELECT * FROM claim WHERE tenant = %s AND observation_id = %s"
        params: list[Any] = [tenant, obs_id]
        if source_id is not None:
            sql += " AND source_id = %s"
            params.append(source_id)
        return [_claim(r) for r in self.conn.execute(sql + " ORDER BY id", params).fetchall()]

    def claim_rows(self, tenant: str, claim_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not claim_ids:
            return {}
        rows = self.conn.execute(
            """SELECT c.*, o.content AS observation_text, s.name AS source_name
               FROM claim c
               JOIN observation o ON o.tenant = c.tenant AND o.id = c.observation_id
               JOIN source s ON s.tenant = c.tenant AND s.id = c.source_id
               WHERE c.tenant = %s AND c.id = ANY(%s)""",
            (tenant, claim_ids),
        ).fetchall()
        return {r["id"]: r for r in rows}

    def plans_for_key(self, tenant: str, key: Key, known_by: datetime) -> list[dict[str, Any]]:
        return self.conn.execute(
            """SELECT c.*, s.name AS source_name FROM claim c
               JOIN source s ON s.tenant = c.tenant AND s.id = c.source_id
               WHERE c.tenant = %s AND c.entity_id = %s AND c.attribute = %s AND c.scope_key = %s
               AND c.member = %s AND c.modality = 'planned' AND c.recorded_at <= %s
               AND c.retracted_by IS NULL AND c.superseded_by IS NULL ORDER BY c.valid_from""",
            (tenant, key.entity, key.attribute, key.scope_key, key.member, known_by),
        ).fetchall()

    def mark(self, tenant: str, claim_ids: list[str], column: str, by: str) -> None:
        assert column in ("superseded_by", "retracted_by")
        self.conn.execute(f"UPDATE claim SET {column} = %s WHERE tenant = %s AND id = ANY(%s)",
                          (by, tenant, claim_ids))

    def update_statuses(self, tenant: str, statuses: dict[str, tuple[ClaimStatus, str]]) -> None:
        with self.conn.cursor() as cur:
            cur.executemany(
                "UPDATE claim SET status = %s, status_reason = %s WHERE tenant = %s AND id = %s",
                [(s.value, reason, tenant, cid) for cid, (s, reason) in statuses.items()],
            )

    def set_claim_status(self, tenant: str, claim_id: str, status: ClaimStatus, reason: str) -> None:
        self.update_statuses(tenant, {claim_id: (status, reason)})

    # ------------------------------------------------------------- decisions
    def insert_decision(self, tenant: str, d: Decision, policy_version: str, decided_at: datetime) -> None:
        key = d.key
        self.conn.execute(
            """INSERT INTO decision (tenant, observation_id, claim_id, action, rule, reason, policy_version,
                                     entity_id, attribute, scope, member, affected, effects, decided_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (tenant, d.observation_id, d.claim_id, d.action.value, d.rule, d.reason, policy_version,
             key.entity if key else None, key.attribute if key else None, Jsonb(key.scope) if key else None,
             key.member if key else None, Jsonb([a.as_dict() for a in d.affected]), Jsonb(d.effects), decided_at),
        )

    def decisions(self, tenant: str, observation_id: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM decision WHERE tenant = %s"
        params: list[Any] = [tenant]
        if observation_id:
            sql += " AND observation_id = %s"
            params.append(observation_id)
        return self.conn.execute(sql + " ORDER BY seq", params).fetchall()

    # --------------------------------------------------------------- beliefs
    def _current(self, tenant: str, key: Key, since: datetime | None, columns: str = "*") -> list[dict[str, Any]]:
        """Current beliefs of `key` overlapping [since, ∞), in valid-time order.

        Reading in index order with a limit makes the planner use belief_current_end even
        for a key with a long history, where its row estimates for range conditions would
        otherwise favour reading every current row of the attribute. Usually one or two
        beliefs qualify; only a far-reaching change needs the unlimited second read.
        """
        sql = f"SELECT {columns} FROM belief WHERE {_KEY} AND upper_inf(known)"
        params: list[Any] = [tenant, key.entity, key.attribute, key.scope_key, key.member]
        if since is not None:
            sql += f" AND {_END} > %s"
            params.append(since)
        rows = self.conn.execute(f"{sql} ORDER BY {_END} LIMIT {_FEW}", params).fetchall()
        if len(rows) == _FEW:
            rows = self.conn.execute(f"{sql} ORDER BY {_END}", params).fetchall()
        return sorted(rows, key=lambda r: r["valid"].lower)

    def current_intervals(self, tenant: str, key: Key, since: datetime | None = None) -> list[Interval]:
        """Current beliefs of `key`; with `since`, only those overlapping [since, ∞)."""
        return [interval_from_row(r) for r in self._current(tenant, key, since)]

    def derived_start_before(self, tenant: str, key: Key, t: datetime) -> datetime | None:
        """Start of the current belief that covers or ends exactly at `t` (it may merge with what follows)."""
        # Current beliefs never overlap, so the first one ending at or after `t` is the one that covers
        # or ends at `t`, if it starts before `t`.
        row = self.conn.execute(
            f"""SELECT lower(valid) AS start FROM belief WHERE {_KEY} AND upper_inf(known) AND {_END} >= %s
                ORDER BY {_END} LIMIT 1""",
            (tenant, key.entity, key.attribute, key.scope_key, key.member, t),
        ).fetchone()
        return row["start"] if row and row["start"] < t else None

    def materialize(self, tenant: str, key: Key, intervals: list[Interval], known_from: datetime,
                    derived: bool = False, since: datetime | None = None) -> tuple[list[Interval], list[Interval]]:
        """Make `intervals` the current belief for `key` from `known_from` on.

        With `since`, `intervals` describe valid time from `since` on and only current
        beliefs overlapping [since, ∞) are compared. Returns (closed, opened). Beliefs
        that stop holding get their `known` range closed rather than deleted, so every
        earlier state stays queryable.
        """
        rows = self._current(tenant, key, since, columns="belief.*, lower(known) AS known_from")
        current = {r["signature"]: r for r in rows}
        wanted = {iv.signature(): iv for iv in intervals}
        closed: list[Interval] = []
        opened: list[Interval] = []
        for sig, row in current.items():
            if sig in wanted:
                continue
            closed.append(interval_from_row(row))
            if row["known_from"] == known_from:  # never visible to any reader: drop it
                self.conn.execute("DELETE FROM belief WHERE tenant = %s AND id = %s", (tenant, row["id"]))
            else:
                self.conn.execute(
                    "UPDATE belief SET known = tstzrange(lower(known), %s, '[)') WHERE tenant = %s AND id = %s",
                    (known_from, tenant, row["id"]),
                )
        scope = parse_scope_key(key.scope_key)
        for sig, iv in wanted.items():
            if sig in current:
                continue
            opened.append(iv)
            self.conn.execute(
                """INSERT INTO belief (tenant, entity_id, attribute, scope, scope_key, member, status, value,
                                       alternatives, start_exact, earliest_start, derived, justification, signature,
                                       valid, known)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::tstzrange, %s::tstzrange)""",
                (tenant, key.entity, key.attribute, Jsonb(scope), key.scope_key, key.member, iv.status,
                 Jsonb(iv.value) if iv.status == "accepted" else None, Jsonb([a.value for a in iv.alternatives]),
                 iv.start_exact, iv.earliest_start, derived, Jsonb(iv.justification),
                 sig, Range(iv.start, iv.end, "[)"), Range(known_from, None, "[)")),
            )
        return closed, opened

    # ----------------------------------------------------------- checkpoints
    def checkpoint_before(self, tenant: str, key: Key, t: datetime, policy: str) -> Seed | None:
        """State after the last group of `key` that starts before `t`, if computed under `policy`."""
        row = self.conn.execute(
            """SELECT group_at, state, policy FROM checkpoint WHERE tenant = %s AND entity_id = %s
               AND attribute = %s AND scope_key = %s AND member = %s AND group_at < %s
               ORDER BY group_at DESC LIMIT 1""",
            (tenant, key.entity, key.attribute, key.scope_key, key.member, t),
        ).fetchone()
        return Seed(row["group_at"], row["state"]) if row and row["policy"] == policy else None

    def replace_checkpoints(self, tenant: str, key: Key, after: datetime | None,
                            checkpoints: list[tuple[datetime, dict[str, Any]]], policy: str) -> None:
        """Replace the checkpoints of groups later than `after` (all of them when `after` is None)."""
        same_key = (tenant, key.entity, key.attribute, key.scope_key, key.member)
        if after is None:
            self.conn.execute("""DELETE FROM checkpoint WHERE tenant = %s AND entity_id = %s AND attribute = %s
                                 AND scope_key = %s AND member = %s""", same_key)
        else:
            self.conn.execute("""DELETE FROM checkpoint WHERE tenant = %s AND entity_id = %s AND attribute = %s
                                 AND scope_key = %s AND member = %s AND group_at > %s""", (*same_key, after))
        if checkpoints:
            with self.conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO checkpoint (tenant, entity_id, attribute, scope_key, member, group_at, state,
                                               policy)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    [(tenant, key.entity, key.attribute, key.scope_key, key.member, at, Jsonb(state), policy)
                     for at, state in checkpoints],
                )

    # -------------------------------------------------------------- evidence
    def open_links(self, tenant: str, claim_ids: list[str]) -> dict[str, tuple[str, Any, datetime]]:
        """Current (role, value, at) of each claim that supports or corroborates something now."""
        if not claim_ids:
            return {}
        rows = self.conn.execute(
            """SELECT claim_id, role, value, at FROM evidence WHERE tenant = %s AND claim_id = ANY(%s)
               AND upper_inf(known)""",
            (tenant, claim_ids),
        ).fetchall()
        return {r["claim_id"]: (r["role"], r["value"], r["at"]) for r in rows}

    def set_links(self, tenant: str, key: Key, ended: list[str],
                  started: list[tuple[str, str, Any, datetime]], known_from: datetime) -> None:
        """End the current links of `ended` claims and add `started` (claim, role, value, at) links."""
        if ended:
            self.conn.execute(
                """DELETE FROM evidence WHERE tenant = %s AND claim_id = ANY(%s) AND upper_inf(known)
                   AND lower(known) = %s""",  # never visible to any reader
                (tenant, ended, known_from),
            )
            self.conn.execute(
                """UPDATE evidence SET known = tstzrange(lower(known), %s, '[)') WHERE tenant = %s
                   AND claim_id = ANY(%s) AND upper_inf(known)""",
                (known_from, tenant, ended),
            )
        if started:
            with self.conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO evidence (tenant, entity_id, attribute, scope_key, member, claim_id, role, value,
                                             at, known)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, tstzrange(%s, NULL, '[)'))""",
                    [(tenant, key.entity, key.attribute, key.scope_key, key.member, cid, role, Jsonb(value), at,
                      known_from) for cid, role, value, at in started],
                )

    def evidence_in(self, tenant: str, key: Key, valid: Range, known_by: datetime) -> list[dict[str, Any]]:
        """Links of `key` that count within `valid`, as known at `known_by`, oldest first."""
        return self.conn.execute(
            """SELECT claim_id, role, value, at FROM evidence WHERE tenant = %s AND entity_id = %s
               AND attribute = %s AND scope_key = %s AND member = %s AND %s::tstzrange @> at
               AND known @> %s::timestamptz ORDER BY at, claim_id""",
            (tenant, key.entity, key.attribute, key.scope_key, key.member, valid, known_by),
        ).fetchall()

    def belief_at(self, tenant: str, key: Key, valid_at: datetime, known_by: datetime,
                  current: bool = False) -> dict[str, Any] | None:
        """The belief of `key` at `valid_at` as known at `known_by`.

        `current` says that `known_by` is at or after the tenant's latest recorded time, so the
        current beliefs are exactly those known then: a B-tree lookup instead of a 2-D range search.
        """
        same_key = (tenant, key.entity, key.attribute, key.scope_key, key.member)
        if current:
            row = self.conn.execute(
                f"SELECT * FROM belief WHERE {_KEY} AND upper_inf(known) AND {_END} > %s ORDER BY {_END} LIMIT 1",
                (*same_key, valid_at),
            ).fetchone()
            return row if row and row["valid"].lower <= valid_at else None
        return self.conn.execute(
            f"SELECT * FROM belief WHERE {_KEY} AND valid @> %s::timestamptz AND known @> %s::timestamptz",
            (*same_key, valid_at, known_by),
        ).fetchone()

    def beliefs_at(self, tenant: str, entity: str, attribute: str, valid_at: datetime,
                   known_by: datetime) -> list[dict[str, Any]]:
        """Every scope and member of (entity, attribute) at one instant."""
        return self.conn.execute(
            """SELECT * FROM belief WHERE tenant = %s AND entity_id = %s AND attribute = %s
               AND valid @> %s::timestamptz AND known @> %s::timestamptz ORDER BY scope_key, member""",
            (tenant, entity, attribute, valid_at, known_by),
        ).fetchall()

    def known_keys(self, tenant: str, entity: str, attribute: str) -> list[Key]:
        rows = self.conn.execute(
            """SELECT DISTINCT scope_key, member FROM claim WHERE tenant = %s AND entity_id = %s AND attribute = %s
               AND status <> 'needs_scope' ORDER BY scope_key, member""",
            (tenant, entity, attribute),
        ).fetchall()
        return [Key(entity, attribute, r["scope_key"], r["member"]) for r in rows]

    def timeline_rows(self, tenant: str, key: Key, known_by: datetime) -> list[dict[str, Any]]:
        return self.conn.execute(
            """SELECT * FROM belief WHERE tenant = %s AND entity_id = %s AND attribute = %s AND scope_key = %s
               AND member = %s AND known @> %s::timestamptz ORDER BY lower(valid)""",
            (tenant, key.entity, key.attribute, key.scope_key, key.member, known_by),
        ).fetchall()

    def evolution_rows(self, tenant: str, key: Key, valid_at: datetime) -> list[dict[str, Any]]:
        return self.conn.execute(
            """SELECT * FROM belief WHERE tenant = %s AND entity_id = %s AND attribute = %s AND scope_key = %s
               AND member = %s AND valid @> %s::timestamptz ORDER BY lower(known)""",
            (tenant, key.entity, key.attribute, key.scope_key, key.member, valid_at),
        ).fetchall()

    def find(self, tenant: str, attribute: str, value: Any, scope_key: str | None, valid_at: datetime,
             known_by: datetime, current: bool = False) -> list[dict[str, Any]]:
        sql = """SELECT * FROM belief WHERE tenant = %s AND attribute = %s AND status = 'accepted'
                 AND value = %s AND valid @> %s::timestamptz"""
        # With the latest knowledge, current beliefs are exactly those known (belief_current index).
        sql += " AND upper_inf(known)" if current else " AND known @> %s::timestamptz"
        params: list[Any] = [tenant, attribute, Jsonb(value), valid_at] + ([] if current else [known_by])
        if scope_key is not None:
            sql += " AND scope_key = %s"
            params.append(scope_key)
        return self.conn.execute(sql + " ORDER BY entity_id, scope_key", params).fetchall()

    # ----------------------------------------------------- views for callers
    def aliases(self, tenant: str) -> list[tuple[str, str]]:
        rows = self.conn.execute("SELECT alias, entity_id FROM entity_alias WHERE tenant = %s ORDER BY alias",
                                 (tenant,)).fetchall()
        return [(r["alias"], r["entity_id"]) for r in rows]

    def observation_extractors(self, tenant: str) -> dict[str, str]:
        """How each observation's claims were obtained: 'structured', or the model that read the text."""
        rows = self.conn.execute(
            "SELECT observation_id, min(extractor) AS extractor FROM claim WHERE tenant = %s GROUP BY observation_id",
            (tenant,)).fetchall()
        return {r["observation_id"]: r["extractor"] for r in rows}

    def entities(self, tenant: str) -> list[dict[str, Any]]:
        return self.conn.execute("SELECT id, type, name FROM entity WHERE tenant = %s ORDER BY id", (tenant,)).fetchall()

    def sources(self, tenant: str) -> list[dict[str, Any]]:
        return self.conn.execute("SELECT id, kind, name FROM source WHERE tenant = %s ORDER BY id", (tenant,)).fetchall()

    # ------------------------------------------------ as known at a moment
    # The default reads use the latest knowledge and the current-belief indexes. These answer "what did the
    # memory hold at K, as it knew it at K" for time travel; claim statuses are the latest ones (a claim's status
    # is not versioned), which matters only for the reason a fact had no answer.
    def beliefs_known_at(self, tenant: str, at: datetime) -> list[dict[str, Any]]:
        return self.conn.execute(
            """SELECT entity_id, attribute, scope_key, member, status, value, alternatives, derived,
                      lower(valid) AS since, upper(valid) AS until, start_exact,
                      lower(known) AS learned, upper(known) AS forgotten
               FROM belief WHERE tenant = %(t)s AND known @> %(k)s::timestamptz AND valid @> %(k)s::timestamptz""",
            {"t": tenant, "k": at},
        ).fetchall()

    def confirmations(self, tenant: str, at: datetime) -> dict[tuple[str, str, str, str], datetime]:
        """When each held value was last confirmed by independent support (not a copy or a weak source), as known
        at `at`: the latest arrival among the support of the interval holding at `at`."""
        rows = self.conn.execute(
            """SELECT b.entity_id, b.attribute, b.scope_key, b.member, max(c.recorded_at) AS confirmed
               FROM belief b
               JOIN evidence e ON e.tenant = b.tenant AND e.entity_id = b.entity_id AND e.attribute = b.attribute
                    AND e.scope_key = b.scope_key AND e.member = b.member AND e.role = 'support'
                    AND e.known @> %(k)s::timestamptz AND e.at >= lower(b.valid) AND e.at <= %(k)s
               JOIN claim c ON c.tenant = e.tenant AND c.id = e.claim_id AND c.recorded_at <= %(k)s
               WHERE b.tenant = %(t)s AND b.status = 'accepted'
                 AND b.known @> %(k)s::timestamptz AND b.valid @> %(k)s::timestamptz
               GROUP BY b.entity_id, b.attribute, b.scope_key, b.member""",
            {"t": tenant, "k": at},
        ).fetchall()
        return {(r["entity_id"], r["attribute"], r["scope_key"], r["member"]): r["confirmed"] for r in rows}

    def timeline(self, tenant: str, start: datetime, end: datetime, step: str = "1 week") -> list[dict[str, Any]]:
        """For each step from `start` to `end`: facts held and disputed then (as known then), evidence that arrived
        in the step, and the decisions that changed something."""
        return self.conn.execute(
            """WITH steps AS (SELECT k FROM generate_series(%(s)s::timestamptz, %(e)s::timestamptz, %(step)s::interval) AS k)
               SELECT k AS at,
                      (SELECT count(*) FILTER (WHERE b.status = 'accepted') FROM belief b WHERE b.tenant = %(t)s
                         AND b.known @> k AND b.valid @> k) AS facts,
                      (SELECT count(*) FILTER (WHERE b.status = 'disputed') FROM belief b WHERE b.tenant = %(t)s
                         AND b.known @> k AND b.valid @> k) AS disputed,
                      (SELECT count(*) FROM observation o WHERE o.tenant = %(t)s
                         AND o.recorded_at > k - %(step)s::interval AND o.recorded_at <= k) AS evidence,
                      (SELECT count(*) FROM decision d WHERE d.tenant = %(t)s AND d.action IN ('replace', 'modify')
                         AND d.decided_at > k - %(step)s::interval AND d.decided_at <= k) AS changes
               FROM steps ORDER BY k""",
            {"t": tenant, "s": start, "e": end, "step": step},
        ).fetchall()

    def moments(self, tenant: str, limit: int = 40) -> list[dict[str, Any]]:
        """Decisions that changed what the memory holds (changes and corrections), newest first: the marks on a
        timeline worth stopping at."""
        return self.conn.execute(
            """SELECT d.decided_at AS at, d.action, d.entity_id, d.attribute, d.scope, d.member, c.value, c.member AS claim_member
               FROM decision d LEFT JOIN claim c ON c.tenant = d.tenant AND c.id = d.claim_id
               WHERE d.tenant = %s AND d.action IN ('replace', 'modify') AND d.entity_id IS NOT NULL
               ORDER BY d.decided_at DESC, d.seq DESC LIMIT %s""",
            (tenant, limit),
        ).fetchall()

    def fact_stats(self, tenant: str, at: datetime | None = None) -> list[dict[str, Any]]:
        """Every asserted key with its amount of evidence and latest arrival (up to `at`: what had arrived by then,
        and what was not yet corrected or withdrawn then)."""
        return self.conn.execute(
            """SELECT c.entity_id, c.attribute, c.scope_key, c.member, count(*) AS evidence,
                      max(c.recorded_at) AS last_recorded,
                      count(*) FILTER (WHERE (c.superseded_by IS NULL OR sup.recorded_at > %(k)s)
                                         AND (c.retracted_by IS NULL OR ret.recorded_at > %(k)s)) AS live,
                      array_agg(DISTINCT c.status) AS statuses
               FROM claim c
               LEFT JOIN observation sup ON sup.tenant = c.tenant AND sup.id = c.superseded_by
               LEFT JOIN observation ret ON ret.tenant = c.tenant AND ret.id = c.retracted_by
               WHERE c.tenant = %(t)s AND c.status <> 'needs_scope' AND c.recorded_at <= %(k)s
               GROUP BY c.entity_id, c.attribute, c.scope_key, c.member""",
            {"t": tenant, "k": at or datetime.max.replace(tzinfo=UTC)},
        ).fetchall()

    def activity_by_day(self, tenant: str) -> dict[str, list[dict[str, Any]]]:
        """Decisions per UTC day and action, and evidence per UTC day."""
        decisions = self.conn.execute(
            """SELECT (decided_at AT TIME ZONE 'UTC')::date AS day, action, count(*) AS n
               FROM decision WHERE tenant = %s GROUP BY 1, 2 ORDER BY 1, 2""",
            (tenant,),
        ).fetchall()
        evidence = self.conn.execute(
            """SELECT (recorded_at AT TIME ZONE 'UTC')::date AS day, source_id, count(*) AS n
               FROM observation WHERE tenant = %s GROUP BY 1, 2 ORDER BY 1, 2""",
            (tenant,),
        ).fetchall()
        kinds = self.conn.execute(
            """SELECT (c.recorded_at AT TIME ZONE 'UTC')::date AS day, coalesce(e.type, '') AS type, count(*) AS n
               FROM claim c LEFT JOIN entity e ON e.tenant = c.tenant AND e.id = c.entity_id
               WHERE c.tenant = %s GROUP BY 1, 2 ORDER BY 1, 2""",
            (tenant,),
        ).fetchall()
        return {"decisions": decisions, "evidence": evidence, "kinds": kinds}

    def observations_per_source(self, tenant: str) -> dict[str, int]:
        rows = self.conn.execute("SELECT source_id, count(*) AS n FROM observation WHERE tenant = %s GROUP BY 1", (tenant,))
        return {r["source_id"]: r["n"] for r in rows.fetchall()}

    def map_claims(self, tenant: str) -> list[dict[str, Any]]:
        """Every claim with what its observation said: the nodes of the memory map."""
        return self.conn.execute(
            """SELECT c.id, c.observation_id, c.source_id, c.entity_id, c.attribute, c.scope, c.scope_key, c.member,
                      c.value, c.modality, c.valid_from, c.recorded_at, c.status, c.status_reason, c.evidence,
                      c.superseded_by, c.retracted_by, o.content
               FROM claim c JOIN observation o ON o.tenant = c.tenant AND o.id = c.observation_id
               WHERE c.tenant = %s ORDER BY c.recorded_at, c.id""",
            (tenant,),
        ).fetchall()

    def source_subject_links(self, tenant: str) -> list[dict[str, Any]]:
        """Claims per source, subject and status: the edges of the whole-memory graph."""
        return self.conn.execute(
            """SELECT source_id, entity_id, status, count(*) AS claims, max(recorded_at) AS last_recorded
               FROM claim WHERE tenant = %s GROUP BY source_id, entity_id, status ORDER BY source_id, entity_id, status""",
            (tenant,),
        ).fetchall()

    def current_beliefs_at(self, tenant: str, valid_at: datetime) -> list[dict[str, Any]]:
        """Current beliefs of every key at one instant (latest knowledge)."""
        return self.conn.execute(
            """SELECT entity_id, attribute, scope_key, member, status, value, alternatives, derived,
                      lower(valid) AS since, upper(valid) AS until, start_exact
               FROM belief WHERE tenant = %s AND upper_inf(known) AND valid @> %s::timestamptz""",
            (tenant, valid_at),
        ).fetchall()

    def open_questions(self, tenant: str, at: datetime | None = None) -> list[dict[str, Any]]:
        """Claims set aside because their context is missing (open at `at`: asked by then, not yet answered)."""
        return self.conn.execute(
            """SELECT c.id, c.observation_id, c.entity_id, c.attribute, c.value, c.scope, c.status_reason, c.recorded_at,
                      o.content, s.name AS source_name
               FROM claim c JOIN observation o ON o.tenant = c.tenant AND o.id = c.observation_id
               JOIN source s ON s.tenant = c.tenant AND s.id = c.source_id
               LEFT JOIN observation sup ON sup.tenant = c.tenant AND sup.id = c.superseded_by
               LEFT JOIN observation ret ON ret.tenant = c.tenant AND ret.id = c.retracted_by
               WHERE c.tenant = %(t)s AND c.status = 'needs_scope' AND c.recorded_at <= %(k)s
                 AND (c.superseded_by IS NULL OR sup.recorded_at > %(k)s)
                 AND (c.retracted_by IS NULL OR ret.recorded_at > %(k)s)
               ORDER BY c.recorded_at DESC""",
            {"t": tenant, "k": at or datetime.max.replace(tzinfo=UTC)},
        ).fetchall()

    def counts(self, tenant: str, at: datetime | None = None) -> dict[str, int]:
        if at is None:
            return self.conn.execute(
                """SELECT (SELECT count(*) FROM observation WHERE tenant = %(t)s) AS observations,
                          (SELECT count(*) FROM claim WHERE tenant = %(t)s) AS claims,
                          (SELECT count(*) FROM decision WHERE tenant = %(t)s) AS decisions,
                          (SELECT count(*) FROM entity WHERE tenant = %(t)s) AS subjects""",
                {"t": tenant},
            ).fetchone()
        return self.conn.execute(
            """SELECT (SELECT count(*) FROM observation WHERE tenant = %(t)s AND recorded_at <= %(k)s) AS observations,
                      (SELECT count(*) FROM claim WHERE tenant = %(t)s AND recorded_at <= %(k)s) AS claims,
                      (SELECT count(*) FROM decision WHERE tenant = %(t)s AND decided_at <= %(k)s) AS decisions,
                      (SELECT count(DISTINCT entity_id) FROM claim WHERE tenant = %(t)s AND recorded_at <= %(k)s) AS subjects""",
            {"t": tenant, "k": at},
        ).fetchone()

    def beliefs_of_key(self, tenant: str, key: Key) -> list[dict[str, Any]]:
        """Every belief version of `key`, on both time axes."""
        return self.conn.execute(
            f"SELECT * FROM belief WHERE {_KEY} ORDER BY lower(known), lower(valid)",
            (tenant, key.entity, key.attribute, key.scope_key, key.member),
        ).fetchall()

    def evidence_of_key(self, tenant: str, key: Key) -> list[dict[str, Any]]:
        """Every claim of `key` with its observation and source."""
        return self.conn.execute(
            """SELECT c.*, o.content AS observation_text, o.quotes, o.amends, o.retracts, s.name AS source_name
               FROM claim c JOIN observation o ON o.tenant = c.tenant AND o.id = c.observation_id
               JOIN source s ON s.tenant = c.tenant AND s.id = c.source_id
               WHERE c.tenant = %s AND c.entity_id = %s AND c.attribute = %s AND c.scope_key = %s AND c.member = %s
               ORDER BY c.recorded_at, c.id""",
            (tenant, key.entity, key.attribute, key.scope_key, key.member),
        ).fetchall()

    def decisions_of_key(self, tenant: str, key: Key, known_by: datetime | None = None) -> list[dict[str, Any]]:
        """Decisions about `key`, oldest first; with `known_by`, only those taken by then."""
        return self.conn.execute(
            """SELECT d.*, o.content AS observation_text, s.name AS source_name, s.kind AS source_kind,
                      c.value AS claim_value, c.modality AS claim_kind
               FROM decision d JOIN observation o ON o.tenant = d.tenant AND o.id = d.observation_id
               JOIN source s ON s.tenant = o.tenant AND s.id = o.source_id
               LEFT JOIN claim c ON c.tenant = d.tenant AND c.id = d.claim_id
               WHERE d.tenant = %s AND d.entity_id = %s AND d.attribute = %s AND d.scope = %s
               AND coalesce(d.member, '') = %s AND (%s::timestamptz IS NULL OR d.decided_at <= %s) ORDER BY d.seq""",
            (tenant, key.entity, key.attribute, Jsonb(key.scope), key.member, known_by, known_by),
        ).fetchall()

    def ledger(self, tenant: str, after: int | None = None, limit: int = 50, *, before: int | None = None,
               actions: list[str] | None = None, entity: str | None = None, text: str | None = None,
               until: datetime | None = None) -> list[dict[str, Any]]:
        """Decisions with their evidence text, newest first. `before` pages back; `actions`, `entity` and `text`
        (words matched against subject, attribute, source and reason) filter; `until` keeps what was decided by then."""
        words = [f"%{w}%" for w in (text or "").split()]
        return self.conn.execute(
            """SELECT d.*, o.content AS observation_text, o.source_id, s.name AS source_name, s.kind AS source_kind,
                      c.value AS claim_value, c.modality AS claim_kind
               FROM decision d JOIN observation o ON o.tenant = d.tenant AND o.id = d.observation_id
               JOIN source s ON s.tenant = o.tenant AND s.id = o.source_id
               LEFT JOIN claim c ON c.tenant = d.tenant AND c.id = d.claim_id
               WHERE d.tenant = %(t)s AND (%(after)s::bigint IS NULL OR d.seq > %(after)s)
                 AND (%(before)s::bigint IS NULL OR d.seq < %(before)s)
                 AND (%(actions)s::text[] IS NULL OR d.action = ANY(%(actions)s::text[]))
                 AND (%(entity)s::text IS NULL OR d.entity_id = %(entity)s)
                 AND (%(until)s::timestamptz IS NULL OR d.decided_at <= %(until)s)
                 AND (SELECT bool_and(concat_ws(' ', d.entity_id, d.attribute, s.name, d.reason) ILIKE w)
                      FROM unnest(%(words)s::text[]) AS w) IS NOT FALSE
               ORDER BY d.seq DESC LIMIT %(limit)s""",
            {"t": tenant, "after": after, "before": before, "actions": actions, "entity": entity,
             "words": words, "limit": limit, "until": until},
        ).fetchall()

    def decision_counts(self, tenant: str, until: datetime | None = None) -> dict[str, int]:
        """Decisions per action, over the whole memory (or up to `until`)."""
        rows = self.conn.execute(
            """SELECT action, count(*) AS n FROM decision
               WHERE tenant = %s AND (%s::timestamptz IS NULL OR decided_at <= %s) GROUP BY action""",
            (tenant, until, until)).fetchall()
        return {r["action"]: r["n"] for r in rows}

    def entity_lineage(self, tenant: str, entity: str) -> dict[str, list[dict[str, Any]]]:
        """Claims about an entity, the observations behind them (and those amending or withdrawing
        them), their sources, and the derived beliefs of the entity."""
        claims = self.conn.execute(
            "SELECT * FROM claim WHERE tenant = %s AND entity_id = %s ORDER BY recorded_at, id", (tenant, entity),
        ).fetchall()
        obs_ids = sorted({c["observation_id"] for c in claims})
        observations = self.conn.execute(
            """SELECT o.id, o.source_id, o.content, o.recorded_at, o.quotes, o.amends, o.retracts FROM observation o
               WHERE o.tenant = %(t)s AND (o.id = ANY(%(ids)s) OR o.amends = ANY(%(ids)s) OR o.retracts = ANY(%(ids)s))
               ORDER BY o.recorded_at, o.id""",
            {"t": tenant, "ids": obs_ids},
        ).fetchall()
        derived = self.conn.execute(
            """SELECT DISTINCT attribute, scope_key, member FROM belief
               WHERE tenant = %s AND entity_id = %s AND derived AND upper_inf(known)""",
            (tenant, entity),
        ).fetchall()
        return {"claims": claims, "observations": observations, "sources": self.sources(tenant), "derived": derived}

    # ----------------------------------------------------------------- inbox
    def inbox_add(self, tenant: str, item_id: str, source: str, text: str, reported_at: datetime | None,
                  links: dict[str, str] | None = None) -> dict:
        return self.conn.execute(
            """INSERT INTO inbox (tenant, id, source, text, reported_at, links) VALUES (%s, %s, %s, %s, %s, %s)
               RETURNING *""",
            (tenant, item_id, source, text, reported_at, Jsonb(links or {})),
        ).fetchone()

    def inbox_item(self, tenant: str, item_id: str) -> dict[str, Any] | None:
        return self.conn.execute("SELECT * FROM inbox WHERE tenant = %s AND id = %s", (tenant, item_id)).fetchone()

    def inbox_recent(self, tenant: str, since: datetime | None = None, limit: int = 20) -> list[dict[str, Any]]:
        return self.conn.execute(
            """SELECT * FROM inbox WHERE tenant = %s AND (%s::timestamptz IS NULL OR updated_at > %s)
               ORDER BY received_at DESC LIMIT %s""",
            (tenant, since, since, limit),
        ).fetchall()

    def inbox_claim_next(self) -> dict[str, Any] | None:
        """Take the oldest waiting message of any tenant for reading (inside a transaction)."""
        return self.conn.execute(
            """SELECT * FROM inbox WHERE status IN ('queued', 'waiting') ORDER BY received_at
               FOR UPDATE SKIP LOCKED LIMIT 1"""
        ).fetchone()

    def inbox_set(self, tenant: str, item_id: str, status: str, note: str | None = None,
                  observation_id: str | None = None, facts: Any = None, dropped: Any = None) -> None:
        self.conn.execute(
            """UPDATE inbox SET status = %s, note = %s, observation_id = coalesce(%s, observation_id),
                      facts = coalesce(%s, facts), dropped = coalesce(%s, dropped), updated_at = now()
               WHERE tenant = %s AND id = %s""",
            (status, note, observation_id, Jsonb(facts) if facts is not None else None,
             Jsonb(dropped) if dropped is not None else None, tenant, item_id),
        )

    def inbox_waiting(self, note: str) -> int:
        """Mark queued messages as waiting for the model."""
        return self.conn.execute(
            "UPDATE inbox SET status = 'waiting', note = %s, updated_at = now() WHERE status = 'queued'", (note,)
        ).rowcount

