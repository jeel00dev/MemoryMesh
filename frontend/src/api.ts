// Typed client for the MemoryMesh HTTP API (same origin; `npm run dev` proxies /v1).

export type Context = Record<string, string>;
export type FactRef = { entity: string; attribute: string; context: Context; member?: string };

export type EvidenceRef = {
  claim: string; observation: string; source: string; source_name: string; source_kind: string;
  authority: number; status: string; recorded_at: string; true_from: string | null; text: string | null;
};

export type Plan = { value: unknown; effective: string | null; observation: string; source_name: string; state: string };

export type Answer = {
  fact: FactRef; true_at: string; known_at: string; status: "accepted" | "disputed" | "unknown";
  value: unknown; shown: string | null; alternatives: { value: unknown; evidence: EvidenceRef[] }[];
  since: string | null; until: string | null; exact: boolean | null; changed_after: string | null;
  evidence: EvidenceRef[]; copies_and_weak: EvidenceRef[]; strength: string; independent_sources: number;
  derived: boolean; plans: Plan[]; explanation: string;
  /** For attributes that should be confirmed every so often: last independent confirmation, and stale from when. */
  confirmed?: string | null; confirm_every?: string; stale?: string | null;
};

export type Decision = {
  seq: number; at: string; observation: string; source: string | null; source_kind: string | null;
  text: string | null; action: string; rule: string; reason: string; claim: string | null;
  /** The value the claim stated, and how (observed, reported, planned, hypothetical). */
  value?: unknown; kind?: string;
  fact: FactRef | null; effects: string[]; policy: string;
};

export type Trail = { answer: Answer; decisions: Decision[]; derived_from: FactRef[] };

export type Belief = {
  status: "accepted" | "disputed"; value: unknown; shown: string | null; alternatives: unknown[];
  from: string; to: string | null; known_from: string; known_to: string | null;
  exact: boolean; changed_after: string | null; derived: boolean;
};

export type Exhibit = {
  claim: string; observation: string; source: string; source_name: string; source_kind: string;
  authority: number; value: unknown; kind: string; true_from: string | null; true_to: string | null;
  exact: boolean; recorded_at: string; status: string; reason: string; text: string | null;
  quotes: string | null; amends: string | null; superseded_by: string | null; retracted_by: string | null;
};

export type History = {
  fact: FactRef; description: string; derived: boolean; derived_from: FactRef[]; clock: string | null;
  beliefs: Belief[]; evidence: Exhibit[]; decisions: Decision[];
  /** The fact's story in a few sentences, written by rules: plain text, and parts (text, values, sources, dates). */
  story?: { text: string; parts: { t?: string; v?: string; s?: string; d?: string }[] };
};

export type CatalogFact = {
  attribute: string; context: Context; member?: string; derived: boolean; status: string;
  /** Why there is no answer although there is evidence. */
  pending?: "unverified" | "disputed" | "plan" | "hypothetical";
  value: unknown; shown: string | null; alternatives: unknown[]; since: string | null;
  evidence: number; last_recorded: string | null;
  /** For attributes that should be confirmed every so often: when this value last was, and from when it is stale. */
  confirmed?: string | null; confirm_every?: string; stale?: string | null;
};

export type Catalog = {
  /** The moment this catalog describes, as known then (time travel); null for now. */
  tenant: string; at: string | null; clock: string | null;
  counts: { observations: number; claims: number; decisions: number; subjects: number };
  domain: { pack: string; version: string; description: string; map?: MapSpec };
  sources: { id: string; name: string; kind: string; authority: number }[];
  attributes: { name: string; label: string; entity_type: string | null; description: string; cardinality: string; context: string[];
                required_context: string[]; derived: boolean; derived_from: string[];
                ref?: string | null; scope_refs?: Record<string, string>; relation?: string | null;
                thresholds: { counts: number; first_value: number; change: number }; confirm_every?: string }[];
  subjects: { entity: string; name: string; type: string | null; facts: CatalogFact[] }[];
  questions: { claim: string; observation: string; entity: string; attribute: string; value: unknown;
               source: string; text: string | null; question: string; recorded_at: string;
               /** The context the report gave, and the dimensions it left out. */
               context: Context; missing: string[] }[];
};

/** How `ask` read a question: the verb it ran and its arguments, with display names. */
export type AskReading = {
  verb: "recall" | "why" | "history" | "which" | "rank"; via: "words" | "model"; entity: string | null; name: string | null;
  /** rank: highest first or lowest first, and the question's own word for it ("fastest"). */
  order?: "desc" | "asc"; word?: string;
  attribute: string; label: string; context: Context; member?: string; value?: unknown;
  true_at: string | null; known_at: string | null;
};
export type Suggestion = FactRef & { name: string; label: string };
export type Asked = {
  question: string; text: string; understood: AskReading | null; verb?: AskReading["verb"];
  missing?: "subject" | "attribute" | null; suggestions?: Suggestion[];
  /** Set by the interface when the server could not be reached at all. */
  offline?: boolean;
  result?: { answers?: Answer[]; trails?: Trail[]; note?: string; beliefs?: Belief[];
             subjects?: { entity: string; context: Context; since: string | null }[] };
};
/** What changed between two moments, each as known then. */
export type ChangeKind = "new" | "changed" | "disputed" | "settled" | "ended" | "stale" | "question" | "answered";
export type FactState = { status: "accepted" | "disputed"; value: unknown; shown: string | null; alternatives: unknown[]; since: string | null };
export type Change = { kind: ChangeKind; at: string | null; fact: FactRef; name: string; label: string;
                       before: FactState | null; after: FactState | null; question?: string; confirmed?: string | null };
export type Changes = { since: string; until: string; counts: Partial<Record<ChangeKind, number>>; changes: Change[] };
/** The memory's life for the time scrubber. */
export type TimelinePoint = { at: string; facts: number; disputed: number; evidence: number; changes: number };
export type Moment = { at: string; action: string; name: string; label: string; fact: FactRef; value: string | null };
export type Timeline = { start: string | null; end: string; step: string | null; points: TimelinePoint[]; moments: Moment[] };

export type Remembered = { queued: boolean; inbox?: string; decisions?: Decision[]; observation?: string; status?: string; note?: string };
export type SettleBody = { entity?: string; attribute?: string; context?: Context; member?: string; value?: unknown;
                           claim?: string; note?: string };

/** Evidence this window sent itself: live updates about it are not news. */
export const own = { observations: new Set<string>(), inbox: new Set<string>() };
const mine = (r: Remembered) => {
  if (r.observation) own.observations.add(r.observation);
  if (r.inbox) own.inbox.add(r.inbox);
  return r;
};

export type Message = {
  inbox: string; source: string; text: string; status: "queued" | "waiting" | "reading" | "done" | "failed";
  received_at: string; updated_at: string; note: string | null; observation: string | null;
};

export type LineageFact = {
  id: string; attribute: string; context: Context; member?: string; status: string;
  value: unknown; shown: string | null; alternatives: unknown[];
};
export type Lineage = {
  entity: string;
  sources: { id: string; source: string; name: string; kind: string; authority: number }[];
  observations: { id: string; observation: string; source: string; text: string | null; recorded_at: string }[];
  facts: LineageFact[];
  conclusions: LineageFact[];
  edges: { from: string; to: string; kind: "said" | "states" | "derives" | "quotes" | "amends" | "retracts";
           status?: string; rule?: string; claim?: string; value?: unknown }[];
};

export type ActivityDay = {
  day: string; evidence: number; decisions: Record<string, number>;
  /** observations per source, claims per kind of subject */
  sources?: Record<string, number>; kinds?: Record<string, number>;
};

/** The memory map: facts held now with their sources, and every other claim with the state it is in. */
export type MapState = "planned" | "pending" | "needs_context" | "hypothetical" | "rejected" | "overruled" | "corrected"
  | "withdrawn" | "disputed" | "past";
export type MapFact = {
  id: string; entity: string; attribute: string; context: Record<string, string>; member?: string;
  status: "accepted" | "disputed"; value: unknown; alternatives: unknown[]; since: string | null;
  sources: string[]; support: number; first_recorded: string | null; last_recorded: string | null;
};
export type MapItem = {
  id: string; fact: string | null; entity: string; attribute: string; context: Record<string, string>; member?: string;
  state: MapState; value: unknown; source: string; observation: string; recorded_at: string; valid_from: string | null;
  reason: string; text: string; corrected_to?: string;
};
export type MemoryMap = {
  sources: { id: string; name: string; kind: string; authority: number; observations: number }[];
  subjects: { entity: string; name: string; type: string | null }[];
  facts: MapFact[]; items: MapItem[];
};

export type LedgerPage = { decisions: Decision[]; counts: Record<string, number>; inbox: Message[] };

export type Relation = { from: string; to: string; attribute: string; relation: string; contexts: Context[]; value?: unknown };

export type MemoryGraph = {
  sources: { id: string; name: string; kind: string; authority: number }[];
  subjects: { entity: string; name: string; type: string | null }[];
  links: { source: string; entity: string; claims: number; statuses: Record<string, number>; last_recorded: string }[];
  /** Subject → subject links in what the memory holds now (owners, APIs called, libraries in a build, ...). */
  relations: Relation[];
};

export type MapSpec = { frame_type: string | null; frame_by: Record<string, string[] | "prefix">; columns: string[]; shared: string[];
                        headline: Record<string, string[]>; groups?: Record<string, string[]>;
                        /** what the map's nodes are by default: subjects, or every memory (facts and claims in other states) */
                        nodes?: "subjects" | "memories" };

export type Which = { attribute: string; value: unknown; context: Context; true_at: string; known_at: string;
                      subjects: { entity: string; context: Context; since: string }[] };

export class ApiError extends Error {
  code: string;
  hint?: string;
  constructor(code: string, message: string, hint?: string) {
    super(message);
    this.code = code;
    this.hint = hint;
  }
}

export const contextParam = (c: Context) => Object.entries(c).map(([k, v]) => `${k}:${v}`).join(",");

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  // no answer at all (the server is down): one clear error, apart from the server's own
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init }).catch((e: Error) => {
    if (e.name === "AbortError") throw e;
    throw new ApiError("offline", "Can't reach MemoryMesh.", "Start it with uv run mm serve in backend/.");
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const e = body?.error ?? { code: "http", message: body?.detail ? JSON.stringify(body.detail) : response.statusText };
    throw new ApiError(e.code, e.message, e.hint);
  }
  return body as T;
}

function query(params: Record<string, string | undefined | null>) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, v);
  return q.toString();
}

const factParams = (f: FactRef) => ({
  entity: f.entity, attribute: f.attribute, context: contextParam(f.context), member: f.member,
});

export const api = {
  health: () => call<{ ok: boolean; version: string; local_model: string }>("/v1/health"),
  memories: () => call<{ memories: { tenant: string; domain: string; observations: number }[]; domains: string[] }>("/v1/memories"),
  loadDemo: (m: string, scenario?: string) =>
    call<{ observations: number; checks_failed: string[] }>(`/v1/memories/${m}/demo${scenario ? `?scenario=${scenario}` : ""}`, { method: "POST" }),
  /** What the memory holds now, or at the moment `at` as it was known then. */
  catalog: (m: string, at?: string | null) => call<Catalog>(`/v1/${m}/catalog${at ? `?${query({ at })}` : ""}`),
  changes: (m: string, since: string, until?: string | null) => call<Changes>(`/v1/${m}/changes?${query({ since, until })}`),
  timeline: (m: string) => call<Timeline>(`/v1/${m}/timeline`),
  history: (m: string, f: FactRef) => call<History>(`/v1/${m}/history?${query(factParams(f))}`),
  // knownAt undefined means the latest knowledge (the database keeps microseconds; browsers keep milliseconds).
  why: (m: string, f: FactRef, trueAt: string, knownAt?: string) =>
    call<{ trails: Trail[] }>(`/v1/${m}/why?${query({ ...factParams(f), true_at: trueAt, known_at: knownAt })}`),
  which: (m: string, attribute: string, value: string, context: Context, trueAt?: string, knownAt?: string) =>
    call<Which>(`/v1/${m}/which?${query({ attribute, value, context: contextParam(context), true_at: trueAt, known_at: knownAt })}`),
  lineage: (m: string, entity: string) => call<Lineage>(`/v1/${m}/lineage?${query({ entity })}`),
  graph: (m: string, o: { links?: boolean; relations?: boolean } = {}) =>
    call<MemoryGraph>(`/v1/${m}/graph?${query({ links: o.links === false ? "false" : undefined, relations: o.relations === false ? "false" : undefined })}`),
  activity: (m: string, days = 30) => call<{ days: ActivityDay[] }>(`/v1/${m}/activity?days=${days}`),
  memoryMap: (m: string) => call<MemoryMap>(`/v1/${m}/map`),
  /** Decisions newest first: page back with `before`, filter by actions, subject or words. */
  ledger: (m: string, o: { limit?: number; before?: number; actions?: string[]; entity?: string; q?: string; until?: string | null } = {}) =>
    call<LedgerPage>(`/v1/${m}/ledger?${query({ limit: String(o.limit ?? 60), before: o.before !== undefined ? String(o.before) : undefined,
                                               action: o.actions?.join(","), entity: o.entity, q: o.q, until: o.until })}`),
  remember: (m: string, body: unknown) =>
    call<Remembered>(`/v1/${m}/remember`, { method: "POST", body: JSON.stringify(body) }).then(mine),
  /** A question in plain words, read into one of the verbs and answered. */
  ask: (m: string, q: string, signal?: AbortSignal) => call<Asked>(`/v1/${m}/ask?${query({ q })}`, { signal }),
  /** What you checked: a value that settles a fact, or the context an open question was missing. */
  settle: (m: string, body: SettleBody) =>
    call<Remembered>(`/v1/${m}/settle`, { method: "POST", body: JSON.stringify(body) }).then(mine),
  deleteMemory: (m: string) =>
    call<{ deleted: string; observations: number; claims: number }>(`/v1/memories/${encodeURIComponent(m)}`, { method: "DELETE" }),
  exportMemory: (m: string) => call<{ memory: string; counts: { observations: number } } & Record<string, unknown>>(
    `/v1/memories/${encodeURIComponent(m)}/export`),
  importMemory: (m: string, doc: unknown) =>
    call<{ memory: string; observations: number; claims: number; subjects: number }>(
      `/v1/memories/${encodeURIComponent(m)}/import`, { method: "POST", body: JSON.stringify(doc) }),
};

/** Live decisions and message updates; returns a function that closes the stream. `state` hears when the stream
 *  drops and when it is back (the browser reconnects on its own). */
export function listen(m: string, on: { decision: (d: Decision) => void; message: (msg: Message) => void; state?: (up: boolean) => void }) {
  const source = new EventSource(`/v1/${m}/events`);
  source.onopen = () => on.state?.(true);
  source.onerror = () => on.state?.(false);
  source.addEventListener("decision", (e) => on.decision(JSON.parse((e as MessageEvent).data)));
  source.addEventListener("message", (e) => on.message(JSON.parse((e as MessageEvent).data)));
  return () => source.close();
}
