// Formatting and vocabulary shared by every view. Times are shown in UTC, as the API speaks them.
import type { Context, FactRef } from "../api";

const DAY = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });
const TIME = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

export const ms = (iso: string | null | undefined) => (iso ? Date.parse(iso) : NaN);
export const iso = (t: number) => new Date(t).toISOString();

/** "Wed 2 Dec, 09:00" (or "Wed 2 Dec" at midnight). */
export function when(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const d = new Date(value);
  const t = TIME.format(d);
  return t === "00:00" ? DAY.format(d) : `${DAY.format(d)}, ${t}`;
}
export const dayOf = (t: number) => DAY.format(new Date(t));
export const timeOf = (t: number) => TIME.format(new Date(t));

/** "3 min ago", "2 h ago", "Wed 2 Dec" for anything older than a day. */
export function ago(value: string | null | undefined, now = Date.now()): string {
  const t = ms(value);
  if (!Number.isFinite(t)) return "—";
  const s = Math.max(0, (now - t) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return DAY.format(new Date(t));
}

// Attribute labels come from the memory's domain pack (catalog.attributes[].label).
const LABELS = new Map<string, string>();
export function setLabels(attributes: { name: string; label: string }[]) {
  LABELS.clear();
  for (const a of attributes) if (a.label) LABELS.set(a.name, a.label);
}
export function attr(attribute: string): string {
  const known = LABELS.get(attribute);
  if (known) return known;
  const words = (attribute.split(".").pop() ?? attribute).replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** A subject type as a group heading: "Operators", "Bugs". */
const TYPES: Record<string, [string, string]> = {
  op: ["Operator", "Operators"], bug: ["Bug", "Bugs"], issue: ["Issue", "Issues"], campaign: ["Campaign", "Campaigns"],
  patch: ["Patch", "Patches"], build: ["Build", "Builds"], environment: ["Environment", "Environments"],
  repository: ["Repository", "Repositories"], server: ["Server", "Servers"], team: ["Team", "Teams"], person: ["Person", "People"],
  service: ["Service", "Services"], api: ["API", "APIs"], datastore: ["Datastore", "Datastores"], topic: ["Topic", "Topics"],
  library: ["Library", "Libraries"], advisory: ["Advisory", "Advisories"], image: ["Base image", "Base images"],
  cluster: ["Cluster", "Clusters"], region: ["Region", "Regions"], flag: ["Feature flag", "Feature flags"],
  alert: ["Alert rule", "Alert rules"], incident: ["Incident", "Incidents"],
  area: ["Area", "Areas"], model: ["Model", "Models"], project: ["Project", "Projects"], local: ["Local build", "Local builds"],
};
export function typeLabel(type: string | null | undefined, plural = true): string {
  if (!type) return plural ? "Other" : "Subject";
  const known = TYPES[type];
  if (known) return known[plural ? 1 : 0];
  const word = type.charAt(0).toUpperCase() + type.slice(1).replace(/_/g, " ");
  return plural ? `${word}s` : word;
}
/** The order type groups appear in: the things people act on first, bulk records last. */
export const TYPE_ORDER = ["server", "team", "service", "api", "incident", "advisory", "flag", "alert", "datastore", "topic", "cluster",
                           "region", "image", "library", "person", "bug", "issue", "patch", "build", "environment", "repository", "campaign", "op"];
export const typeRank = (t: string | null | undefined) => {
  const i = TYPE_ORDER.indexOf(t ?? "");
  return i < 0 ? TYPE_ORDER.length : i;
};

/** 4,696 */
export const num = (n: number) => n.toLocaleString("en-US");
/** 4.7k above ten thousand, else the full number. */
export const compact = (n: number) => (n >= 10000 ? `${(n / 1000).toFixed(n >= 100000 ? 0 : 1)}k` : num(n));
// Names of subjects, so a context whose value is a subject (a campaign, a library) reads as its name.
const NAMES_OF = new Map<string, string>();
export function setNames(subjects: { entity: string; name: string }[]) {
  NAMES_OF.clear();
  for (const s of subjects) if (s.name && s.name !== s.entity) NAMES_OF.set(s.entity, s.name);
}
export const nameOf = (entity: string) => NAMES_OF.get(entity) ?? entity;
export const ctx = (c: Context) => Object.values(c).map((v) => NAMES_OF.get(v) ?? v).join(" · ");
export function value(v: unknown): string {
  if (v === true) return "Yes";
  if (v === false) return "No";
  if (v === null || v === undefined) return "—";
  return String(v);
}
/** What a claim stated, as people read it: "3.12", or for a member of a many-valued fact "3.10 removed". */
export function stated(v: unknown, member?: string): string {
  if (member) return v === false ? `${member} removed` : member;
  return value(v);
}
export const factId = (f: FactRef) => `${f.entity}|${f.attribute}|${JSON.stringify(f.context)}|${f.member ?? ""}`;
export const sameFact = (a: FactRef | null, b: FactRef | null) => !!a && !!b && factId(a) === factId(b);

export type Tone = "ok" | "warn" | "bad" | "accent" | "mute";

/** How a claim's status reads: label and tone. */
export const STATUS: Record<string, { label: string; tone: Tone }> = {
  accepted: { label: "Supports", tone: "accent" },
  corroborating: { label: "Repeats", tone: "mute" },
  disputed: { label: "Disputed", tone: "bad" },
  overruled: { label: "Overruled", tone: "mute" },
  rejected: { label: "Rejected", tone: "mute" },
  unverified: { label: "Unverified", tone: "mute" },
  superseded: { label: "Corrected", tone: "mute" },
  retracted: { label: "Withdrawn", tone: "mute" },
  plan: { label: "Plan", tone: "warn" },
  hypothetical: { label: "Hypothetical", tone: "mute" },
  needs_scope: { label: "Needs context", tone: "warn" },
};

/** How a decision reads: verb and tone. */
export const ACTION: Record<string, { label: string; tone: Tone }> = {
  record: { label: "Recorded", tone: "accent" },
  corroborate: { label: "Confirmed", tone: "ok" },
  replace: { label: "Changed", tone: "accent" },
  modify: { label: "Corrected", tone: "accent" },
  coexist: { label: "Kept alongside", tone: "mute" },
  reject: { label: "Rejected", tone: "mute" },
  defer: { label: "Needs attention", tone: "warn" },
};

/** The first sentence of a decision reason, for one-line summaries. */
export const firstSentence = (text: string) => {
  const end = text.search(/\.(\s|$)/);
  return end > 0 ? text.slice(0, end) : text;
};

const WEEKDAY = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short" });
/** "Fri 17:30": compact, for lists inside one week. */
export function short(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const d = new Date(value);
  return `${WEEKDAY.format(d)} ${TIME.format(d)}`;
}
/** Midnight UTC of the day containing t. */
export const dayStart = (t: number) => Math.floor(t / 86400000) * 86400000;

const KIND_WORDS: Record<string, string> = { deploy_receipt: "deploy receipt", runtime_probe: "runtime probe", inventory_scan: "inventory scan" };
/** A decision reason cut to its gist: first sentence, no asides, no years, no internal ids. "3.9 → 3.12". */
export function summary(reason: string): string {
  // the engine's stock phrasings, said shortly (the value itself is shown next to them)
  if (/^First evidence for this key\b/.test(reason)) return "First value for this fact";
  const added = reason.match(/^Records (.+) as (present|absent) from /);
  if (added) return added[2] === "present" ? `Added ${added[1]}` : `Recorded ${added[1]} as absent`;
  if (/^Fills in .+ for a period that had no accepted value/.test(reason)) return "Filled in a period with no value";
  return firstSentence(reason)
    .replace(/\s*\([^)]*\)/g, "")
    .replace(/,? from (deploy_receipt|runtime_probe|inventory_scan|ticket|chat|wiki)\b.*$/, "")
    .replace(/;.*$/, "")
    .replace(/(\d{1,2} [A-Z][a-z]{2}) \d{4}/g, "$1")
    .replace(/\b(deploy_receipt|runtime_probe|inventory_scan)\b/g, (k) => KIND_WORDS[k] ?? k)
    .replace(/\b[a-z]+\.[a-z_]+\b/g, (name) => (LABELS.has(name) ? attr(name) : name))
    .trim();
}

const DAYMONTH = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short" });
/** "30 Nov, 08:00": compact but unambiguous across weeks. */
export function stamp(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const d = new Date(value);
  return `${DAYMONTH.format(d)}, ${TIME.format(d)}`;
}
