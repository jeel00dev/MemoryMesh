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

const NAMES: Record<string, string> = {
  "runtime.default_python": "Default Python",
  "runtime.installed_python": "Installed Python",
  "runtime.python_eol": "End-of-life Python",
  "build.wheel_tag": "Wheel tag",
};
export function attr(attribute: string): string {
  if (NAMES[attribute]) return NAMES[attribute];
  const words = (attribute.split(".").pop() ?? attribute).replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
export const ctx = (c: Context) => Object.values(c).join(" · ");
export function value(v: unknown): string {
  if (v === true) return "Yes";
  if (v === false) return "No";
  if (v === null || v === undefined) return "—";
  return String(v);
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
  return firstSentence(reason)
    .replace(/\s*\([^)]*\)/g, "")
    .replace(/,? from (deploy_receipt|runtime_probe|inventory_scan|ticket|chat|wiki)\b.*$/, "")
    .replace(/;.*$/, "")
    .replace(/(\d{1,2} [A-Z][a-z]{2}) \d{4}/g, "$1")
    .replace(/\b(deploy_receipt|runtime_probe|inventory_scan)\b/g, (k) => KIND_WORDS[k] ?? k)
    .replace(/\b[a-z]+\.[a-z_]+\b/g, (name) => attr(name))
    .trim();
}

const DAYMONTH = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short" });
/** "30 Nov, 08:00": compact but unambiguous across weeks. */
export function stamp(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const d = new Date(value);
  return `${DAYMONTH.format(d)}, ${TIME.format(d)}`;
}
