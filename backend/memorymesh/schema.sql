-- MemoryMesh canonical store (PostgreSQL 15+).
--
-- observation : immutable evidence log (what arrived, from whom, when)
-- claim       : typed assertions extracted from observations, with their current status
-- decision    : the explained outcome of every claim (append-only audit trail)
-- belief      : bitemporal projection of accepted state. `valid` is when a value held
--               in the world; `known` is when MemoryMesh held that belief. Rows are
--               never edited except to close `known` when a belief is revised.

CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE IF NOT EXISTS tenant (
    id               text PRIMARY KEY,
    pack             text NOT NULL,
    last_recorded_at timestamptz,
    created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS source (
    tenant text NOT NULL REFERENCES tenant (id),
    id     text NOT NULL,
    kind   text NOT NULL,
    name   text NOT NULL,
    PRIMARY KEY (tenant, id)
);

CREATE TABLE IF NOT EXISTS entity (
    tenant text NOT NULL REFERENCES tenant (id),
    id     text NOT NULL,
    type   text,
    name   text,
    PRIMARY KEY (tenant, id)
);

CREATE TABLE IF NOT EXISTS entity_alias (
    tenant    text NOT NULL,
    alias     text NOT NULL,
    entity_id text NOT NULL,
    PRIMARY KEY (tenant, alias),
    FOREIGN KEY (tenant, entity_id) REFERENCES entity (tenant, id)
);

CREATE TABLE IF NOT EXISTS observation (
    tenant       text NOT NULL,
    id           text NOT NULL,
    source_id    text NOT NULL,
    external_id  text,
    content      text,
    payload      jsonb NOT NULL DEFAULT '{}',
    content_hash text NOT NULL,
    reported_at  timestamptz,
    recorded_at  timestamptz NOT NULL,
    quotes       text,
    amends       text,
    retracts     text,
    PRIMARY KEY (tenant, id),
    FOREIGN KEY (tenant, source_id) REFERENCES source (tenant, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS observation_external
    ON observation (tenant, source_id, external_id) WHERE external_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS observation_hash ON observation (tenant, source_id, content_hash);
CREATE INDEX IF NOT EXISTS observation_amends ON observation (tenant, amends) WHERE amends IS NOT NULL;
CREATE INDEX IF NOT EXISTS observation_retracts ON observation (tenant, retracts) WHERE retracts IS NOT NULL;
CREATE INDEX IF NOT EXISTS observation_time ON observation (tenant, recorded_at);

CREATE TABLE IF NOT EXISTS claim (
    tenant             text NOT NULL,
    id                 text NOT NULL,
    observation_id     text NOT NULL,
    source_id          text NOT NULL,
    source_kind        text NOT NULL,
    entity_id          text NOT NULL,
    attribute          text NOT NULL,
    scope              jsonb NOT NULL DEFAULT '{}',
    scope_key          text NOT NULL,
    member             text NOT NULL DEFAULT '',
    value              jsonb,
    modality           text NOT NULL,
    valid_from         timestamptz,
    valid_to           timestamptz,
    start_exact        boolean NOT NULL,
    authority          integer NOT NULL,
    recorded_at        timestamptz NOT NULL,
    quotes_observation text,
    amends_observation text,
    superseded_by      text,
    retracted_by       text,
    evidence           text,
    extractor          text NOT NULL DEFAULT 'structured',
    status             text NOT NULL,
    status_reason      text NOT NULL DEFAULT '',
    PRIMARY KEY (tenant, id),
    FOREIGN KEY (tenant, observation_id) REFERENCES observation (tenant, id)
);
CREATE INDEX IF NOT EXISTS claim_key ON claim (tenant, entity_id, attribute, scope_key, member);
CREATE INDEX IF NOT EXISTS claim_observation ON claim (tenant, observation_id);

CREATE TABLE IF NOT EXISTS decision (
    tenant         text NOT NULL,
    seq            bigserial,
    observation_id text NOT NULL,
    claim_id       text,
    action         text NOT NULL,
    rule           text NOT NULL,
    reason         text NOT NULL,
    policy_version text NOT NULL,
    entity_id      text,
    attribute      text,
    scope          jsonb,
    member         text,
    affected       jsonb NOT NULL DEFAULT '[]',
    effects        jsonb NOT NULL DEFAULT '[]',
    decided_at     timestamptz NOT NULL,
    PRIMARY KEY (tenant, seq)
);
CREATE INDEX IF NOT EXISTS decision_observation ON decision (tenant, observation_id);

CREATE TABLE IF NOT EXISTS belief (
    tenant         text NOT NULL,
    id             bigserial,
    entity_id      text NOT NULL,
    attribute      text NOT NULL,
    scope          jsonb NOT NULL,
    scope_key      text NOT NULL,
    member         text NOT NULL DEFAULT '',
    status         text NOT NULL CHECK (status IN ('accepted', 'disputed')),
    value          jsonb,
    alternatives   jsonb NOT NULL DEFAULT '[]',
    support        text[] NOT NULL DEFAULT '{}',
    corroboration  text[] NOT NULL DEFAULT '{}',
    start_exact    boolean NOT NULL,
    earliest_start timestamptz,
    derived        boolean NOT NULL DEFAULT false,
    justification  jsonb NOT NULL DEFAULT '[]',
    signature      text NOT NULL,
    valid          tstzrange NOT NULL,
    known          tstzrange NOT NULL,
    PRIMARY KEY (tenant, id),
    -- Invariant: one key never holds two beliefs for the same valid time and known time.
    CONSTRAINT belief_no_overlap EXCLUDE USING gist (
        tenant WITH =, entity_id WITH =, attribute WITH =, scope_key WITH =, member WITH =,
        valid WITH &&, known WITH &&
    )
);
-- Current-state queries across many entities ("which servers run 3.10 in prod now?").
CREATE INDEX IF NOT EXISTS belief_current ON belief (tenant, attribute, scope_key) WHERE upper_inf(known);

-- Model outputs keyed by (extractor, prompt version, policy, source kind, text): replays are free and identical.
CREATE TABLE IF NOT EXISTS extraction_cache (
    key               text PRIMARY KEY,
    model             text NOT NULL,
    prompt_version    text NOT NULL,
    output            jsonb NOT NULL,
    prompt_tokens     integer,
    completion_tokens integer,
    latency_ms        double precision,
    created_at        timestamptz NOT NULL DEFAULT now()
);
