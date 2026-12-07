// Overview: what holds, what changed, what needs a person — in reading order.
//   1. Four tiles with one anatomy (label, number, note, a sparkline of the same days): the F-pattern's first line.
//   2. A month of days, one bar each, stacked by source, outcome or kind of subject; hover a segment for that day's stack.
//   3. The year: lifetime numbers and streaks over one square per day. Clicking a day shows its month in the chart.
//   4. Two equal cards: what needs attention, what changed last.
//   5. Two equal cards: where knowledge comes from, what it is about.
// Colour carries meaning only where something needs a person (amber, red); everything else stays neutral.
import NumberFlow from "@number-flow/react";
import { ArrowRight, ArrowRightLeft, ChartColumnStacked, ChevronLeft, ChevronRight, CircleCheck, CircleHelp, CircleSlash, Clock3, Flag, GitCommitVertical, Grid3x3, Hourglass, Plus, Scale, Table2, TriangleAlert } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState, type CSSProperties, type ReactNode, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { api, type ActivityDay, type Catalog, type Change, type ChangeKind, type Changes, type FactRef, type FactState, type MemoryGraph } from "../api";
import { ACTION, attr, compact, ctx, ms, num, short, typeLabel, typeRank, value, when, type Tone } from "../lib/format";
import { useMesh, type SettleTarget } from "../lib/mesh";
import { every } from "../components/Freshness";
import { kindLabel, SourceIcon } from "../ui/brand";
import { Button, Empty, pressable, Segmented, Tip, useCountUp } from "../ui/kit";

/* ---------------------------------------------------------------- series */
// Every decision falls in one of three groups: green for what changed, purple for what was confirmed, orange for what
// was set aside.
export const SERIES = [
  { id: "changed", label: "Changed", actions: ["record", "replace", "modify"], color: "var(--cat-1)" },
  { id: "kept", label: "Confirmed", actions: ["corroborate", "coexist"], color: "var(--cat-2)" },
  { id: "held", label: "Rejected or paused", actions: ["reject", "defer"], color: "var(--cat-3)" },
] as const;
const sumOf = (d: ActivityDay, actions: readonly string[]) => actions.reduce((n, a) => n + (d.decisions[a] ?? 0), 0);

/* ------------------------------------------------------------- attention */
export type Attention = { id: string; tone: Tone; icon: typeof Flag; kind: string; title: string; detail: string; meta: string; fact?: FactRef; quote?: string | null; t?: string | null;
                          /** What a person can do about it here: settle a dispute, confirm a report, answer a question. */
                          settle?: { label: string; target: SettleTarget } };

/** Everything that waits for a person: disputes, open questions, unverified reports, and conclusions that raise a flag. */
export function attentionOf(catalog: Catalog): Attention[] {
  const disputes: Attention[] = [], questions: Attention[] = [], unverified: Attention[] = [], stale: Attention[] = [], flags: Attention[] = [];
  const names = new Map(catalog.subjects.map((s) => [s.entity, s.name]));
  for (const q of catalog.questions) {
    const title = `${names.get(q.entity) ?? q.entity} · ${attr(q.attribute)}`;
    questions.push({ id: `q-${q.claim}`, tone: "warn", icon: CircleHelp, kind: "Question", title,
                     detail: `Says “${value(q.value)}”. ${q.question}`, quote: q.text, meta: short(q.recorded_at), t: q.recorded_at,
                     settle: { label: "Answer", target: { kind: "question", claim: q.claim, title, attribute: q.attribute, value: q.value,
                                                          source: q.source, text: q.text, question: q.question,
                                                          context: q.context ?? {}, missing: q.missing ?? [] } } });
  }
  const specs = new Map(catalog.attributes.map((a) => [a.name, a]));
  for (const s of catalog.subjects) {
    for (const f of s.facts) {
      const ref = { entity: s.entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) };
      const where = `${Object.keys(f.context).length ? ` · ${ctx(f.context)}` : ""}${f.member ? ` · ${f.member}` : ""}`;
      const id = `${s.entity}-${f.attribute}-${ctx(f.context)}-${f.member ?? ""}`;
      if (f.status === "disputed") {
        const title = `${s.name} · ${attr(f.attribute)}${where}`;
        disputes.push({ id: `d-${id}`, tone: "bad", icon: TriangleAlert, kind: "Dispute", title,
                        detail: f.member ? "Sources of equal weight disagree on whether it holds" : `Sources disagree: ${f.alternatives.map(value).join(" or ")}`,
                        meta: short(f.last_recorded), fact: ref, t: f.last_recorded,
                        settle: f.derived ? undefined : { label: "Settle", target: { kind: "fact", fact: ref, title } } });
      } else if (f.status === "unknown" && f.pending === "unverified") {
        const title = `${s.name} · ${attr(f.attribute)}${where}`;
        unverified.push({ id: `u-${id}`, tone: "warn", icon: Hourglass, kind: "Unverified", title,
                          detail: "Only weak evidence: nothing strong enough has confirmed it",
                          meta: short(f.last_recorded), fact: ref, t: f.last_recorded,
                          settle: { label: "Confirm", target: { kind: "fact", fact: ref, title } } });
      } else if (f.stale && f.confirm_every) {
        const title = `${s.name} · ${attr(f.attribute)}${where}`;
        stale.push({ id: `s-${id}`, tone: "warn", icon: Clock3, kind: "Stale", title,
                     detail: `${f.member ? "Holds" : value(f.value)}, last confirmed ${f.confirmed ? DAY_MON.format(ms(f.confirmed)) : "long ago"}; expected ${every(f.confirm_every).words}`,
                     meta: DAY_MON.format(ms(f.stale)), fact: ref, t: f.stale,
                     settle: f.derived ? undefined : { label: "Re-check", target: { kind: "fact", fact: ref, title, recheck: { confirmed: f.confirmed ?? null, every: f.confirm_every, value: f.member ? true : f.value } } } });
      }
      if (f.derived && f.value === true) {
        const premise = specs.get(f.attribute)?.derived_from[0];
        const basis = premise && s.facts.find((p) => p.attribute === premise && ctx(p.context) === ctx(f.context));
        flags.push({ id: `f-${id}`, tone: "warn", icon: Flag, kind: "Flag",
                     title: `${s.name}${where}`, detail: `${attr(f.attribute)}${basis ? `: ${value(basis.value)}` : ""}`,
                     meta: f.since ? short(f.since) : "", fact: ref, t: f.since });
      }
    }
  }
  const newest = (a: Attention, b: Attention) => (b.t ?? "").localeCompare(a.t ?? "");
  return [...disputes.sort(newest), ...questions.sort(newest), ...unverified.sort(newest), ...stale.sort(newest), ...flags.sort(newest)];
}

/* ------------------------------------------------------------------ page */
export function OverviewPage() {
  const { catalog, route, version, asOf } = useMesh();
  const [all, setDays] = useState<ActivityDay[] | null>(null);
  const [graph, setGraph] = useState<MemoryGraph | null>(null);
  const memory = route.memory;

  const [month, setMonth] = useState<string | null>(null);
  useEffect(() => {
    if (!memory) return;
    let live = true;
    setMonth(null);
    api.activity(memory, 800).then((r) => live && setDays(r.days)).catch(() => live && setDays([]));
    api.graph(memory, { relations: false }).then((g) => live && setGraph(g)).catch(() => live && setGraph(null));
    return () => { live = false; };
  }, [memory, version]);

  // Time travel: only what had arrived by the moment shown, and the chart follows the moment's month.
  const days = useMemo(() => (all && asOf !== null ? all.filter((d) => tOf(d.day) <= asOf) : all), [all, asOf]);
  useEffect(() => { setMonth(asOf === null ? null : monthOf(new Date(asOf).toISOString())); }, [asOf]);
  const items = useMemo(() => (catalog ? attentionOf(catalog) : []), [catalog]);
  const series = useMemo(() => calendar(days ?? []), [days]);
  if (!catalog || !days || !all) return <Loading />;
  // months from the first with evidence to this one (or the moment shown); the chart opens on the latest with any
  const thisMonth = monthOf(new Date(asOf ?? Date.now()).toISOString());
  const first = all.length ? monthOf(all[0].day) : thisMonth;
  const latest = days.filter(active).at(-1)?.day;
  const shown = month ?? (latest ? monthOf(latest) : thisMonth);
  const last = shown > thisMonth ? shown : thisMonth;

  return (
    <div className="overview">
      <Tiles catalog={catalog} series={series} attention={items} graph={graph} />
      <MonthCard days={days} sources={graph?.sources ?? catalog.sources} month={shown} first={first} last={last} onMonth={setMonth} until={asOf} />
      <YearCard days={days} graph={graph} month={shown} onMonth={setMonth} until={asOf} />
      <div className="ov-pair">
        <AttentionCard items={items} />
        <ChangesCard key={memory} catalog={catalog} />
      </div>
      <div className="ov-pair">
        <SourcesCard graph={graph} />
        <SubjectsCard catalog={catalog} attention={items} />
      </div>
    </div>
  );
}

/** Every calendar day from the first active day to the last, so quiet days show as gaps (the last 31 at most). */
function calendar(days: ActivityDay[]): { t: number; day: ActivityDay }[] {
  if (!days.length) return [];
  const byDay = new Map(days.map((d) => [d.day, d]));
  const out: { t: number; day: ActivityDay }[] = [];
  for (let t = ms(`${days[0].day}T00:00:00Z`); t <= ms(`${days[days.length - 1].day}T00:00:00Z`); t += 86400000) {
    const key = new Date(t).toISOString().slice(0, 10);
    out.push({ t, day: byDay.get(key) ?? { day: key, evidence: 0, decisions: {} } });
  }
  return out.slice(-31);
}

/* ----------------------------------------------------------------- tiles */
function Tiles({ catalog, series, attention, graph }: { catalog: Catalog; series: { t: number; day: ActivityDay }[]; attention: Attention[]; graph: MemoryGraph | null }) {
  const facts = catalog.subjects.flatMap((s) => s.facts).filter((f) => f.status !== "unknown");
  const derived = facts.filter((f) => f.derived).length;
  const total = (actions: readonly string[]) => series.reduce((n, d) => n + sumOf(d.day, actions), 0);
  const changes = total(SERIES[0].actions);
  const corrections = total(["modify"]);
  const byKind = new Map<string, number>();
  for (const a of attention) byKind.set(a.kind, (byKind.get(a.kind) ?? 0) + 1);
  const plural: Record<string, string> = { Dispute: "disputes", Question: "questions", Unverified: "unverified", Stale: "stale", Flag: "flags" };
  // the two kinds that most need a person first (disputes, then questions), and the rest as a count
  const ORDER = ["Dispute", "Question", "Stale", "Unverified", "Flag"];
  const sorted = [...byKind].sort(([a], [b]) => (ORDER.indexOf(a) + 99) % 99 - (ORDER.indexOf(b) + 99) % 99);
  const kinds = sorted.slice(0, 2).map(([k, n]) => `${n} ${n === 1 ? k.toLowerCase() : plural[k] ?? k.toLowerCase()}`);
  const rest = sorted.slice(2).reduce((n, [, c]) => n + c, 0);
  if (rest) kinds.push(`${num(rest)} more`);
  const types = new Set(catalog.subjects.map((s) => s.type)).size;
  return (
    <section className="tiles" aria-label="Summary" data-tour="tiles">
      <Tile label="Evidence" hue="--cat-2" value={catalog.counts.observations} points={series.map((d) => d.day.evidence)}
            note={`${num(catalog.counts.claims)} claims from ${graph?.sources.length ?? catalog.sources.length} sources`} />
      <Tile label="Facts" hue="--cat-1" value={facts.length} points={series.map((d) => d.day.decisions.record ?? 0)}
            note={`${num(catalog.subjects.length)} subjects${types > 1 ? ` of ${types} kinds` : ""}${derived ? ` · ${num(derived)} by rules` : ""}`} />
      <Tile label="Changes" hue="--cat-3" value={changes} points={series.map((d) => sumOf(d.day, SERIES[0].actions))}
            note={`${num(corrections)} correction${corrections === 1 ? "" : "s"} · ${num(total(SERIES[1].actions))} confirmations`} />
      <Tile label="Needs attention" hue="--cat-5" value={attention.length} tone={attention.length ? "warn" : undefined}
            points={series.map((d) => d.day.decisions.defer ?? 0)} note={kinds.join(" · ") || "Nothing waiting"} />
    </section>
  );
}

/** One of the five colours per tile, for its sparkline. */
function Tile({ label, value: v, note, points, tone, hue }: { label: string; value: number; note: string; points: number[]; tone?: Tone; hue: string }) {
  const shown = useCountUp(v);
  return (
    <div className="card tile">
      <div className="tile-label">{tone && <span className={`dot ${tone}`} style={{ background: `var(${hue})` }} />}{label}</div>
      <div className="tile-row">
        <div className="tile-value num">{num(shown)}</div>
        <Spark points={points} color={`var(${hue})`} />
      </div>
      <div className="tile-note truncate">{note}</div>
    </div>
  );
}

/** A day-by-day trace, as wide as the tile allows: the shape only, no axes, over a fill that fades to nothing. */
function Spark({ points, color }: { points: number[]; color: string }) {
  const id = useId();
  const W = 104, H = 34;
  if (points.length < 2 || points.every((p) => p === 0)) return <svg className="spark" width={W} height={H} aria-hidden="true" />;
  const max = Math.max(...points);
  const x = (i: number) => 2 + (i / (points.length - 1)) * (W - 4);
  const y = (p: number) => H - 3 - (p / max) * (H - 8);
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p).toFixed(1)}`).join(" ");
  return (
    <svg className="spark" width={W} height={H} aria-hidden="true">
      <defs>
        <linearGradient id={`${id}-fill`} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" style={{ stopColor: color, stopOpacity: 0.34 }} />
          <stop offset="1" style={{ stopColor: color, stopOpacity: 0 }} />
        </linearGradient>
      </defs>
      <path d={`${line} L${x(points.length - 1)},${H} L${x(0)},${H} Z`} fill={`url(#${id}-fill)`} />
      <path d={line} fill="none" stroke={color} strokeWidth={1.75} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(points.length - 1)} cy={y(points[points.length - 1])} r={2.5} fill={color} />
    </svg>
  );
}

/* -------------------------------------------------------------- activity */
function niceStep(max: number) {
  const raw = Math.max(1, max) / 4;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const n = raw / pow;
  return Math.max(1, (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * pow);
}

const roundTop = (x: number, y: number, w: number, h: number, r: number) =>
  `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;

const DAY_MS = 86400000;
const MONTH = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const MON = new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" });
const LONG_DAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const DAY_MON = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const WEEK_DAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", timeZone: "UTC" });
const keyOf = (t: number) => new Date(t).toISOString().slice(0, 10);
const tOf = (key: string) => Date.parse(`${key}T00:00:00Z`);
export const monthOf = (key: string) => key.slice(0, 7);
const monthName = (month: string) => MONTH.format(tOf(`${month}-01`));
export function shiftMonth(month: string, by: number) {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1 + by, 1)).toISOString().slice(0, 7);
}
function daysIn(month: string): string[] {
  const [y, m] = month.split("-").map(Number);
  const n = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return Array.from({ length: n }, (_, i) => `${month}-${String(i + 1).padStart(2, "0")}`);
}
const active = (d: ActivityDay) => d.evidence > 0 || Object.keys(d.decisions).length > 0;

/* A series of the month chart. Colours follow the series, never its rank: a source keeps its slot in every month.
   The colours are GitHub's, in a fixed order (green, purple, orange, blue, yellow, pink) that keeps neighbours apart. */
type Dim = "sources" | "outcome" | "kinds";
type Series = { id: string; label: string; color: string; of: (d: ActivityDay) => number; parts?: (d: ActivityDay) => [string, number][] };
const CAT = ["--cat-1", "--cat-2", "--cat-3", "--cat-4", "--cat-5", "--cat-6"];
const DIMS: { id: Dim; label: string; unit: string; one: string }[] = [
  { id: "sources", label: "Sources", unit: "pieces of evidence", one: "piece of evidence" },
  { id: "outcome", label: "Outcome", unit: "decisions", one: "decision" },
  { id: "kinds", label: "Subjects", unit: "claims", one: "claim" },
];

function seriesFor(dim: Dim, days: ActivityDay[], sources: { id: string; name: string }[]): Series[] {
  if (dim === "outcome") {
    return SERIES.map((x) => ({
      id: x.id, label: x.label, color: x.color, of: (d: ActivityDay) => sumOf(d, x.actions),
      parts: (d: ActivityDay) => x.actions.filter((a) => d.decisions[a]).map((a) => [ACTION[a]?.label ?? a, d.decisions[a]] as [string, number]),
    }));
  }
  const field = dim === "sources" ? "sources" : "kinds";
  const totals = new Map<string, number>();
  for (const d of days) for (const [k, n] of Object.entries(d[field] ?? {})) totals.set(k, (totals.get(k) ?? 0) + n);
  const ranked = [...totals.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([k]) => k);
  const label = (k: string) => (dim === "sources" ? sources.find((s) => s.id === k)?.name ?? k : typeLabel(k));
  // GitHub's six colours in their fixed order; a seventh series and beyond share grey (named when it is one)
  const named = ranked.slice(0, CAT.length), rest = ranked.slice(CAT.length);
  const out: Series[] = named.map((k, i) => ({ id: k, label: label(k), color: `var(${CAT[i]})`, of: (d: ActivityDay) => d[field]?.[k] ?? 0 }));
  if (rest.length) {
    out.push({
      id: "other", label: rest.length === 1 ? label(rest[0]) : `${rest.length} others`, color: "var(--cat-other)",
      of: (d: ActivityDay) => rest.reduce((n, k) => n + (d[field]?.[k] ?? 0), 0),
      parts: rest.length > 1 ? (d: ActivityDay) => rest.filter((k) => d[field]?.[k]).map((k) => [label(k), d[field]![k]] as [string, number]) : undefined,
    });
  }
  return out;
}

function useWidth(initial: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(initial);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

/** One bar per day of a calendar month, close together, stacked by source, by outcome or by kind of subject.
 *  Hover a segment: that day's whole stack, the hovered series first among equals. */
function MonthCard({ days, sources, month, first, last, onMonth, until }: {
  days: ActivityDay[]; sources: { id: string; name: string }[]; month: string; first: string; last: string; onMonth: (m: string) => void;
  /** Time travel: the moment shown; later days have not happened yet. */
  until: number | null;
}) {
  const [wrap, width] = useWidth(900);
  const [dim, setDim] = useState<Dim>("sources");
  const [asTable, setAsTable] = useState(false); // the same month as numbers: for exact counts and screen readers
  const [hover, setHover] = useState<{ i: number; id: string } | null>(null);
  const series = useMemo(() => seriesFor(dim, days, sources), [dim, days, sources]);
  const byDay = useMemo(() => new Map(days.map((d) => [d.day, d])), [days]);
  const keys = daysIn(month);
  const rows = keys.map((k) => byDay.get(k) ?? { day: k, evidence: 0, decisions: {} });
  const values = rows.map((d) => series.map((x) => x.of(d)));
  const totals = values.map((v) => v.reduce((a, b) => a + b, 0));
  const monthTotal = totals.reduce((a, b) => a + b, 0);
  const unit = DIMS.find((x) => x.id === dim)!.unit;
  const unitOf = (n: number) => (n === 1 ? DIMS.find((x) => x.id === dim)!.one : unit);

  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const [focus, setFocus] = useState<string | null>(null);   // a series pointed at in the legend
  const [pinned, setPinned] = useState<string | null>(null); // or clicked
  const counted = (id: string) => values.some((v) => v[series.findIndex((x) => x.id === id)] > 0);
  const lit = (pinned && counted(pinned) ? pinned : null) ?? focus; // a series with nothing this month cannot stay lit

  const H = 276, top = 20, bottom = 30, left = 40, right = 6;
  const plotH = H - top - bottom, plotW = Math.max(200, width - left - right);
  const base = top + plotH;
  // One day far above the rest (an import) would flatten every other: it is drawn broken, with its true total.
  const ranked = [...totals].sort((a, b) => b - a);
  const ceiling = ranked[1] > 0 && ranked[0] > 3 * ranked[1] ? ranked[1] * 1.3 : Infinity;
  const peak = Math.min(Math.max(...totals, 1), ceiling);
  const step = niceStep(peak);
  const max = Math.ceil(peak / step) * step;
  const y = (v: number) => base - (v / max) * plotH;
  const ticks: number[] = [];
  for (let v = 0; v <= max; v += step) ticks.push(v);
  const slot = plotW / keys.length;
  // bars a little narrower than their slot, so each day stands on its own
  const gap = Math.max(4, Math.min(14, Math.round(slot * 0.3)));
  const barW = Math.max(2, slot - gap);
  const x0 = (i: number) => left + i * slot + gap / 2;
  const radius = Math.max(2, Math.min(6, barW / 3));

  // stacked bottom-up in series order; a segment keeps 3px so one claim stays visible and hoverable
  const bars = rows.map((_, i) => {
    let acc = base;
    const squeeze = totals[i] > max ? (plotH - 6) / ((totals[i] / max) * plotH) : 1;
    const segs: { s: Series; n: number; y0: number; y1: number }[] = [];
    series.forEach((x, j) => {
      const n = values[i][j];
      if (!n) return;
      const h = Math.max(3, (n / max) * plotH * squeeze);
      segs.push({ s: x, n, y0: acc, y1: acc - h });
      acc -= h;
    });
    return segs;
  });
  // the series that have something this month, largest first (empty ones are left out of the legend and the table)
  const legend = series.map((x, j) => ({ ...x, j, total: values.reduce((n, v) => n + v[j], 0) }))
    .filter((x) => x.total > 0).sort((a, b) => b.total - a.total);
  const busiest = totals.indexOf(Math.max(...totals));

  // The chart is one stop for the keyboard: left and right move between days that have evidence, up and down along a
  // day's bar, Home and End to the first and last; the readout under the pointer follows (and is announced).
  const filled = bars.map((segs, i) => (segs.length ? i : -1)).filter((i) => i >= 0);
  const onChartKey = (e: ReactKeyboardEvent<SVGSVGElement>) => {
    if (!filled.length) return;
    const cur = hover ?? { i: filled[filled.length - 1], id: bars[filled[filled.length - 1]][0].s.id };
    const at = Math.max(0, filled.indexOf(cur.i));
    const stack = bars[cur.i];
    const j = Math.max(0, stack.findIndex((g) => g.s.id === cur.id));
    let i = cur.i, id = cur.id;
    switch (e.key) {
      case "ArrowRight": i = filled[Math.min(filled.length - 1, at + 1)]; break;
      case "ArrowLeft": i = filled[Math.max(0, at - 1)]; break;
      case "Home": i = filled[0]; break;
      case "End": i = filled[filled.length - 1]; break;
      case "ArrowUp": id = stack[Math.min(stack.length - 1, j + 1)].s.id; break;
      case "ArrowDown": id = stack[Math.max(0, j - 1)].s.id; break;
      case "Escape": setHover(null); return;
      default: return;
    }
    e.preventDefault();
    if (i !== cur.i) id = bars[i].find((g) => g.s.id === cur.id)?.s.id ?? bars[i][0].s.id; // the same source on the next day, if it has one
    setHover({ i, id });
  };
  const labelEvery = slot >= 22 ? 1 : slot >= 12 ? 2 : 5;
  const today = keyOf(until ?? Date.now());
  const momentAt = until !== null ? keys.indexOf(today) : -1;
  // the average per day, over the days of the month that have passed
  const avg = monthTotal / Math.max(1, keys.filter((k) => k <= today).length || keys.length);

  const tip = hover ? (() => {
    const i = hover.i;
    const stack = [...bars[i]].reverse();
    const right = x0(i) + barW + 14;
    const side = right + 280 > width ? x0(i) - 14 - 272 : right;
    const seg = bars[i].find((g) => g.s.id === hover.id);
    const mid = seg ? (seg.y0 + seg.y1) / 2 : top + plotH / 2;
    return { i, stack, left: Math.max(4, side), top: Math.max(4, Math.min(mid - 60, H - 40 - stack.length * 20)) };
  })() : null;

  return (
    <section className="card chart-card month-card">
      <div className="card-head">
        <h2>Activity</h2>
        <span className="sub"><b className="num">{num(monthTotal)}</b> {unitOf(monthTotal)} in {monthName(month)}
          {totals[busiest] > 0 && <> · busiest {DAY_MON.format(tOf(keys[busiest]))} with {num(totals[busiest])}</>}</span>
        <div className="grow" />
        <Segmented label="Stack the bars by">
          {DIMS.map((d) => (
            <button key={d.id} role="tab" aria-selected={dim === d.id} onClick={() => { setDim(d.id); setHover(null); setPinned(null); }}>{d.label}</button>
          ))}
        </Segmented>
        <div className="month-step" aria-label="Month">
          <button className="icon-btn" disabled={month <= first} onClick={() => onMonth(shiftMonth(month, -1))} aria-label="Previous month"><ChevronLeft size={16} /></button>
          <span className="month-name num">{monthName(month)}</span>
          <button className="icon-btn" disabled={month >= last} onClick={() => onMonth(shiftMonth(month, 1))} aria-label="Next month"><ChevronRight size={16} /></button>
        </div>
        <Tip content={asTable ? "Show as a chart" : "Show as a table"}>
          <button className="icon-btn view-toggle" aria-pressed={asTable} aria-label="Show as a table"
                  onClick={() => { setAsTable(!asTable); setHover(null); }}>
            {asTable ? <ChartColumnStacked size={16} /> : <Table2 size={16} />}
          </button>
        </Tip>
      </div>
      <div ref={wrap} className={`activity-chart${hover ? " hovering" : ""}${lit ? " focusing" : ""}`} onMouseLeave={() => setHover(null)}>
        {asTable ? <MonthTable keys={keys.filter((k) => k <= today)} values={values} totals={totals} columns={legend} busiest={busiest}
                               caption={`${num(monthTotal)} ${unit} in ${monthName(month)}, per day`} empty={`No ${unit} in ${monthName(month)}.`} /> : (<>
        {/* keyed by month and stacking, so the bars grow again when either changes */}
        <svg key={`${month}-${dim}`} width={width} height={H} role="group" tabIndex={0} onKeyDown={onChartKey}
             onFocus={() => { if (!hover && filled.length) setHover({ i: filled[filled.length - 1], id: bars[filled[filled.length - 1]][0].s.id }); }}
             onBlur={() => setHover(null)}
             aria-label={`${num(monthTotal)} ${unit} over the ${keys.length} days of ${monthName(month)}, by ${DIMS.find((d) => d.id === dim)!.label.toLowerCase()}. Arrow keys move between days and along a day's bar.`}>
          <defs>
            {/* each colour as itself at the top of a segment, settling a little into the card at its foot */}
            {series.map((x) => (
              <linearGradient key={x.id} id={`${uid}g${x.id}`} x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" style={{ stopColor: x.color }} />
                <stop offset="1" style={{ stopColor: `color-mix(in oklab, ${x.color} 74%, var(--card))` }} />
              </linearGradient>
            ))}
            {bars.map((segs, i) => {
              if (!segs.length) return null;
              const t = segs[segs.length - 1].y1;
              return <clipPath key={i} id={`${uid}c${i}`}><path d={roundTop(x0(i), t, barW, base - t, Math.min(radius, (base - t) / 2))} /></clipPath>;
            })}
          </defs>
          {ticks.map((v) => (
            <g key={v}>
              <line x1={left} x2={left + plotW} y1={y(v)} y2={y(v)} className={`grid${v === 0 ? " base" : ""}`} />
              <text x={left - 10} y={y(v) + 4} textAnchor="end" className="axis">{compact(v)}</text>
            </g>
          ))}
          {/* every day stands on a faint track; the hovered one lights up */}
          {rows.map((d, i) => (
            <rect key={`t${d.day}`} className={`track${hover?.i === i ? " on" : ""}${until !== null && keys[i] > today ? " future" : ""}`}
                  x={x0(i)} y={top} width={barW} height={plotH} rx={radius} />
          ))}
          {/* time travel: where the moment shown falls in this month */}
          {momentAt >= 0 && (
            <line className="moment-line" x1={x0(momentAt) + barW + gap / 2} x2={x0(momentAt) + barW + gap / 2} y1={top - 6} y2={base + 4} />
          )}
          {avg > 0 && (
            <g className="avg" aria-hidden="true">
              <line x1={left} x2={left + plotW} y1={y(avg)} y2={y(avg)} />
              <text x={left + plotW - 2} y={y(avg) - 6} textAnchor="end">avg {avg < 10 ? avg.toFixed(1) : num(Math.round(avg))} a day</text>
            </g>
          )}
          {rows.map((d, i) => bars[i].length > 0 && (
            <g key={`b${d.day}`} className={`bar${hover && hover.i !== i ? " dim" : ""}`} style={{ "--i": i } as CSSProperties}
               clipPath={`url(#${uid}c${i})`}>
              {bars[i].map((g, j) => {
                const topmost = j === bars[i].length - 1;
                const h = g.y0 - g.y1;
                // every segment softly rounded, a quiet gap of card between segments
                return (
                  <rect key={g.s.id} className={`seg${g.s.id === "other" ? " other" : ""}${lit && lit !== g.s.id ? " fade" : ""}${hover?.i === i && hover.id === g.s.id ? " on" : ""}`}
                        x={x0(i)} y={topmost ? g.y1 : g.y1 + 1.5} width={barW} height={Math.max(1, topmost ? h : h - 1.5)} rx={Math.min(2, barW / 4)}
                        fill={`url(#${uid}g${g.s.id})`} />
                );
              })}
              {/* a hairline of light along the top of the bar */}
              <rect className="cap" x={x0(i)} y={bars[i][bars[i].length - 1].y1} width={barW} height={1} />
            </g>
          ))}
          {rows.map((d, i) => (
            <g key={`l${d.day}`}>
              {totals[i] === 0 && keys[i] <= today && <rect x={x0(i)} y={base - 2} width={barW} height={2} rx={1} className="bar-empty" />}
              {totals[i] > max && (
                <path className="bar-break" aria-hidden="true" d={`M${x0(i) - 2},${top + 22} l${barW + 4},-6 M${x0(i) - 2},${top + 28} l${barW + 4},-6`} />
              )}
              {(i % labelEvery === 0) && (
                <text x={x0(i) + barW / 2} y={H - 9} textAnchor="middle" className={`axis${keys[i] === today ? " today" : ""}${hover?.i === i ? " on" : ""}`}>
                  {i === 0 ? `${MON.format(tOf(d.day))} 1` : Number(d.day.slice(8))}
                </text>
              )}
            </g>
          ))}
          {/* hit targets a little larger than the marks, above everything */}
          {rows.map((d, i) => bars[i].map((g) => {
            const h = g.y0 - g.y1;
            return (
              <rect key={`h${d.day}${g.s.id}`} className="hit" x={x0(i) - gap / 2} y={Math.min(g.y1, g.y0 - 8)} width={slot} height={Math.max(8, h)}
                    aria-hidden="true" onPointerEnter={() => setHover({ i, id: g.s.id })} />
            );
          }))}
        </svg>
        {tip && (
          <div className="chart-tip activity-tip" role="status" style={{ left: tip.left, top: tip.top }}>
            <div className="tip-head">{LONG_DAY.format(tOf(rows[tip.i].day))}</div>
            <div className="tip-big num">{num(totals[tip.i])}<span className="tip-share">{unitOf(totals[tip.i])}</span></div>
            <div className="tip-rows">
              {tip.stack.map((g) => (
                <div key={g.s.id} className={`tip-row${g.s.id === hover!.id ? " on" : ""}`}>
                  <i style={{ background: g.s.color }} /><span className="truncate">{g.s.label}</span>
                  <b className="num">{num(g.n)}</b><span className="tip-pct num">{Math.round((g.n / totals[tip.i]) * 100)}%</span>
                  {g.s.id === hover!.id && g.s.parts && g.s.parts(rows[tip.i]).length > 0 && (
                    <span className="tip-parts">{g.s.parts(rows[tip.i]).map(([k, n]) => `${k} ${num(n)}`).join(" · ")}</span>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
        </>)}
      </div>
      {!asTable && (
      <div className="month-legend" role="list" aria-label="Series: point at one to focus it, click to keep it focused">
        {legend.map((x) => (
          <button key={x.id} type="button" role="listitem" aria-pressed={pinned === x.id}
                  className={`month-legend-item${x.total ? "" : " zero"}${lit === x.id ? " lit" : ""}${lit && lit !== x.id ? " quiet" : ""}`}
                  onPointerEnter={() => setFocus(x.id)} onPointerLeave={() => setFocus(null)}
                  onClick={() => setPinned(pinned === x.id ? null : x.id)}>
            <i style={{ background: x.color }} />
            <span className="truncate">{x.label}</span>
            <b className="num">{num(x.total)}</b>
            <span className="faint num">{monthTotal ? `${Math.round((x.total / monthTotal) * 100)}%` : "—"}</span>
          </button>
        ))}
      </div>
      )}
    </section>
  );
}

/* ---------------------------------------------------------------- the year */
type Streak = { length: number; from: string; to: string };
function streaks(days: ActivityDay[], today: string): { current: Streak; longest: Streak; lastActive: string | null } {
  const on = days.filter(active).map((d) => d.day).sort();
  let longest: Streak = { length: 0, from: "", to: "" };
  let run: Streak = { length: 0, from: "", to: "" };
  let prev: string | null = null;
  for (const k of on) {
    run = prev && tOf(k) - tOf(prev) === DAY_MS ? { ...run, length: run.length + 1, to: k } : { length: 1, from: k, to: k };
    if (run.length > longest.length) longest = run;
    prev = k;
  }
  const lastActive = on.at(-1) ?? null;
  // a streak is current while its last day is today or yesterday
  const current = lastActive && tOf(today) - tOf(lastActive) <= DAY_MS ? run : { length: 0, from: "", to: "" };
  return { current, longest, lastActive };
}

/** A year of days, one square each (weeks left to right, Sunday on top), with the memory's lifetime numbers above it.
 *  Click a day to show its month in the chart above. */
function YearCard({ days, graph, month, onMonth, until }: {
  days: ActivityDay[]; graph: MemoryGraph | null; month: string; onMonth: (m: string) => void; until: number | null;
}) {
  const [wrap, width] = useWidth(900);
  const [hover, setHover] = useState<{ key: string; n: number; x: number; y: number } | null>(null);
  const [asTable, setAsTable] = useState(false);
  const today = keyOf(until ?? Date.now()); // time travel: the year ends at the moment shown
  const byDay = useMemo(() => new Map(days.map((d) => [d.day, d.evidence])), [days]);
  const lastDay = days.filter(active).at(-1)?.day ?? today;
  // end with this week while the memory was fed within the year; otherwise with its last active week
  const end = tOf(today) - tOf(lastDay) > 300 * DAY_MS ? tOf(lastDay) : tOf(today);
  const weeks = 53;
  const lastSaturday = end + (6 - new Date(end).getUTCDay()) * DAY_MS;
  const start = lastSaturday - (weeks * 7 - 1) * DAY_MS;
  const counts = [...byDay.values()].filter((n) => n > 0).sort((a, b) => a - b);
  const q = (p: number) => counts[Math.min(counts.length - 1, Math.floor(p * counts.length))] ?? 0;
  const cuts = [q(0.25), q(0.5), q(0.75)];
  const level = (n: number) => (n <= 0 ? 0 : n <= cuts[0] ? 1 : n <= cuts[1] ? 2 : n <= cuts[2] ? 3 : 4);

  const lifetime = days.reduce((n, d) => n + d.evidence, 0);
  const peak = days.reduce((b, d) => (d.evidence > b.evidence ? d : b), { day: "", evidence: 0, decisions: {} } as ActivityDay);
  const { current, longest, lastActive } = streaks(days, today);
  const discussed = useMemo(() => {
    if (!graph) return null;
    const per = new Map<string, number>();
    for (const l of graph.links) per.set(l.entity, (per.get(l.entity) ?? 0) + l.claims);
    const [entity, claims] = [...per.entries()].sort((a, b) => b[1] - a[1])[0] ?? [];
    return entity ? { name: graph.subjects.find((s) => s.entity === entity)?.name ?? entity, claims } : null;
  }, [graph]);
  const span = (s: Streak) => (s.length > 1 ? `${DAY_MON.format(tOf(s.from))} – ${DAY_MON.format(tOf(s.to))}` : s.from ? DAY_MON.format(tOf(s.from)) : "");

  const labelW = 30, gap = 3;
  const cell = Math.max(8, Math.min(20, Math.floor((width - labelW - (weeks - 1) * gap) / weeks)));
  const head = 24; // month names, then a mark under the month shown in the chart, then the grid
  const gridW = labelW + weeks * (cell + gap) - gap, gridH = head + 7 * (cell + gap) - gap;
  const columns = Array.from({ length: weeks }, (_, c) => Array.from({ length: 7 }, (_, r) => start + (c * 7 + r) * DAY_MS));
  const months: { c: number; label: string; month: string }[] = [];
  columns.forEach((col, c) => {
    const firstOfMonth = col.find((t) => new Date(t).getUTCDate() === 1);
    if (firstOfMonth !== undefined && (!months.length || c - months[months.length - 1].c >= 3)) months.push({ c, label: MON.format(firstOfMonth), month: monthOf(keyOf(firstOfMonth)) });
  });
  // the weeks that hold days of the month shown in the chart: one mark above them, instead of an outline on each day
  const shownCols = columns.map((col, c) => (col.some((t) => t <= end && monthOf(keyOf(t)) === month) ? c : -1)).filter((c) => c >= 0);

  return (
    <section className="card year-card">
      <div className="year-stats">
        <Stat label="Lifetime evidence" value={num(lifetime)} note={`${num(days.filter(active).length)} active days`} />
        <Stat label="Busiest day" value={num(peak.evidence)} note={peak.day ? LONG_DAY.format(tOf(peak.day)) : "—"} />
        <Stat label="Most discussed" value={discussed ? discussed.name : "—"} note={discussed ? `${num(discussed.claims)} claims` : ""} text />
        <Stat label="Current streak" value={`${num(current.length)} day${current.length === 1 ? "" : "s"}`}
              note={current.length ? `since ${DAY_MON.format(tOf(current.from))}` : lastActive ? `last active ${DAY_MON.format(tOf(lastActive))}` : "nothing yet"} />
        <Stat label="Longest streak" value={`${num(longest.length)} day${longest.length === 1 ? "" : "s"}`} note={span(longest)} />
      </div>
      <div ref={wrap} className="year-grid" onMouseLeave={() => setHover(null)}>
        {asTable ? <YearTable days={days} from={start} to={end} month={month} onMonth={onMonth} /> : (
        <svg width={gridW} height={gridH} role="img" aria-label={`Evidence per day over the ${weeks} weeks to ${LONG_DAY.format(end)}`}>
          {months.map((m) => <text key={m.c} x={labelW + m.c * (cell + gap)} y={11} className={`axis${m.month === month ? " on" : ""}`}>{m.label}</text>)}
          {shownCols.length > 0 && (
            <rect className="month-mark" x={labelW + shownCols[0] * (cell + gap)} y={15}
                  width={(shownCols[shownCols.length - 1] - shownCols[0] + 1) * (cell + gap) - gap} height={2} rx={1} />
          )}
          {["Mon", "Wed", "Fri"].map((d, i) => <text key={d} x={0} y={head + (1 + i * 2) * (cell + gap) + cell - 2} className="axis">{d}</text>)}
          {columns.map((col, c) => col.map((t, r) => {
            if (t > end) return null;
            const key = keyOf(t), n = byDay.get(key) ?? 0;
            const x = labelW + c * (cell + gap), yy = head + r * (cell + gap);
            return (
              <rect key={key} x={x} y={yy} width={cell} height={cell} rx={2.5} className={`heat l${level(n)}`}
                    onPointerEnter={() => setHover({ key, n, x, y: yy })} onClick={() => onMonth(monthOf(key))} />
            );
          }))}
          {/* the day under the pointer: a ring drawn inside its own square, so it never covers a neighbour */}
          {hover && <rect className="heat-ring" x={hover.x + 0.75} y={hover.y + 0.75} width={cell - 1.5} height={cell - 1.5} rx={2} />}
        </svg>
        )}
      </div>
      <div className="year-foot">
        {/* what the pointer is on reads here, below the grid, rather than in a box over it */}
        <span className="faint year-readout" role="status">
          {asTable ? "Choose a month to see it above"
            : hover ? <><b className="num">{hover.n ? num(hover.n) : "No"}</b> {hover.n === 1 ? "piece" : "pieces"} of evidence · {LONG_DAY.format(tOf(hover.key))}</>
            : "Click a day to see its month above"}
        </span>
        <div className="grow" />
        {!asTable && <>
          <span className="faint">Less</span>
          {[0, 1, 2, 3, 4].map((l) => <i key={l} className={`heat-key l${l}`} />)}
          <span className="faint">More</span>
        </>}
        <Tip content={asTable ? "Show as a grid" : "Show as a table"}>
          <button className="icon-btn view-toggle" aria-pressed={asTable} aria-label="Show the year as a table" onClick={() => { setAsTable(!asTable); setHover(null); }}>
            {asTable ? <Grid3x3 size={15} /> : <Table2 size={15} />}
          </button>
        </Tip>
      </div>
    </section>
  );
}

/** The month as numbers: a row per day, a column per series in the legend's order, totals at the foot. */
function MonthTable({ keys, values, totals, columns, busiest, caption, empty }: {
  keys: string[]; values: number[][]; totals: number[]; columns: { id: string; label: string; color: string; j: number; total: number }[];
  busiest: number; caption: string; empty: string;
}) {
  if (!columns.length) return <div className="data-empty">{empty}</div>;
  const all = (i: number) => totals[i];
  return (
    <div className="data-table-wrap">
      <table className="data-table">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Day</th>
            {columns.map((c) => <th key={c.id} scope="col"><i style={{ background: c.color }} />{c.label}</th>)}
            <th scope="col">Total</th>
          </tr>
        </thead>
        <tbody>
          {keys.map((k, i) => (
            <tr key={k} className={i === busiest && all(i) ? "peak" : all(i) ? undefined : "empty"}>
              <th scope="row">{WEEK_DAY.format(tOf(k))}</th>
              {columns.map((c) => <td key={c.id}>{values[i][c.j] ? num(values[i][c.j]) : <span className="z">–</span>}</td>)}
              <td className="sum">{all(i) ? num(all(i)) : <span className="z">–</span>}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Month</th>
            {columns.map((c) => <td key={c.id}>{num(c.total)}</td>)}
            <td className="sum">{num(columns.reduce((n, c) => n + c.total, 0))}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

/** The year as numbers: a row per month with its evidence, active days and busiest day. A month opens in the chart. */
function YearTable({ days, from, to, month, onMonth }: { days: ActivityDay[]; from: number; to: number; month: string; onMonth: (m: string) => void }) {
  const rows = useMemo(() => {
    const by = new Map<string, { month: string; evidence: number; active: number; peak: ActivityDay | null }>();
    for (let t = from; t <= to; t += DAY_MS) {
      const m = monthOf(keyOf(t));
      if (!by.has(m)) by.set(m, { month: m, evidence: 0, active: 0, peak: null });
    }
    for (const d of days) {
      const t = tOf(d.day);
      if (t < from || t > to) continue;
      const r = by.get(monthOf(d.day))!;
      r.evidence += d.evidence;
      if (active(d)) r.active += 1;
      if (d.evidence > (r.peak?.evidence ?? 0)) r.peak = d;
    }
    return [...by.values()];
  }, [days, from, to]);
  return (
    <div className="data-table-wrap year">
      <table className="data-table">
        <caption className="sr-only">Evidence per month, {DAY_MON.format(from)} to {LONG_DAY.format(to)}</caption>
        <thead>
          <tr><th scope="col">Month</th><th scope="col">Evidence</th><th scope="col">Active days</th><th scope="col">Busiest day</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.month} className={`${r.month === month ? "on" : ""}${r.evidence ? "" : " empty"}`}>
              <th scope="row"><button className="link-btn" onClick={() => onMonth(r.month)} aria-current={r.month === month || undefined}>{monthName(r.month)}</button></th>
              <td>{r.evidence ? num(r.evidence) : <span className="z">–</span>}</td>
              <td>{r.active ? num(r.active) : <span className="z">–</span>}</td>
              <td>{r.peak ? <>{DAY_MON.format(tOf(r.peak.day))} <span className="faint">· {num(r.peak.evidence)}</span></> : <span className="z">–</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Stat({ label, value: v, note, text }: { label: string; value: string; note: string; text?: boolean }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className={`stat-value${text ? " text" : " num"} truncate`}>{v}</div>
      <div className="stat-note truncate">{note}</div>
    </div>
  );
}

/* ---------------------------------------------------------- shared rows */
function ListCard({ title, count, action, children, empty, tour }: {
  title: string; count?: number; action?: ReactNode; children?: ReactNode; empty?: ReactNode; tour?: string;
}) {
  return (
    <section className="card list-card" data-tour={tour}>
      <div className="card-head">
        <h2>{title}</h2>
        {count !== undefined && count > 0 && <span className="count-pill num">{num(count)}</span>}
        <div className="grow" />
        {action}
      </div>
      <div className="list-body">{empty ?? children}</div>
    </section>
  );
}

function Line({ icon, tone, title, detail, meta, onOpen, action }: {
  icon: ReactNode; tone?: Tone; title: ReactNode; detail: ReactNode; meta: ReactNode; onOpen?: () => void;
  action?: { label: string; run: () => void };
}) {
  return (
    <div className={`line${onOpen ? " clickable" : ""}${action ? " has-action" : ""}`} {...(onOpen ? pressable(onOpen) : {})}>
      <span className={`line-icon ${tone ?? ""}`}>{icon}</span>
      <div className="line-main">
        <div className="line-title truncate">{title}</div>
        <div className="line-detail truncate">{detail}</div>
      </div>
      {action && (
        <Button size="sm" variant="secondary" className="line-action"
                onClick={(e) => { e.stopPropagation(); action.run(); }} onKeyDown={(e) => e.stopPropagation()}>
          {action.label}
        </Button>
      )}
      <div className="line-meta num">{meta}</div>
    </div>
  );
}

const more = (label: string, run: () => void) => <button className="link-btn" onClick={run}>{label} <ArrowRight size={14} /></button>;

/* ------------------------------------------------------------- attention */
function AttentionCard({ items }: { items: Attention[] }) {
  const { openFact, openFacts, setSettle, asOf } = useMesh();
  // one chip per kind, with its count: a quick filter when one kind (36 disputes) would hide the others
  const [kind, setKind] = useState<string | null>(null);
  const kinds = useMemo(() => {
    const n = new Map<string, number>();
    for (const i of items) n.set(i.kind, (n.get(i.kind) ?? 0) + 1);
    return [...n];
  }, [items]);
  const shown = kind ? items.filter((i) => i.kind === kind) : items;
  const tone: Record<string, string> = { Dispute: "bad", Question: "warn", Unverified: "warn", Stale: "warn", Flag: "warn" };
  const word: Record<string, (n: number) => string> = {
    Dispute: (n) => (n === 1 ? "dispute" : "disputes"), Question: (n) => (n === 1 ? "question" : "questions"),
    Unverified: () => "unverified", Stale: () => "stale", Flag: (n) => (n === 1 ? "flag" : "flags"),
  };
  return (
    <ListCard title="Needs attention" count={items.length} tour="attention"
              action={items.length > 6 ? more(`All ${num(items.length)}`, () => openFacts("attention")) : undefined}
              empty={items.length === 0 ? <Empty icon={<Flag size={18} />} title="Nothing waits for you">No disputes, open questions or flags.</Empty> : undefined}>
      {kinds.length > 1 && (
        <div className="chg-head">
          <div className="chg-summary" role="group" aria-label="Show one kind">
            {kinds.map(([k, n]) => (
              <button key={k} className={`chg-chip ${tone[k] ?? ""}${kind === k ? " on" : ""}`} aria-pressed={kind === k}
                      onClick={() => setKind(kind === k ? null : k)}>
                <i /><NumberFlow value={n} /> {word[k] ? word[k](n) : k.toLowerCase()}
              </button>
            ))}
          </div>
        </div>
      )}
      {shown.slice(0, 6).map((i, index) => {
        const Icon = i.icon;
        return (
          <div key={i.id} className="chg-row" style={{ "--i": index } as CSSProperties}>
            <Line icon={<Icon size={16} strokeWidth={1.8} />} tone={i.tone} title={i.title} detail={i.detail}
                  meta={<Tip content={i.kind}><span>{i.meta}</span></Tip>} onOpen={i.fact ? () => openFact(i.fact!) : () => openFacts("attention")}
                  action={i.settle && asOf === null ? { label: i.settle.label, run: () => setSettle(i.settle!.target) } : undefined} />
          </div>
        );
      })}
    </ListCard>
  );
}

/* ---------------------------------------------------------------- changes */
// What changed, ambient rather than interruptive: since your last visit (remembered per browser), over the memory's
// last week of evidence when nothing came in since, and between the moment shown and now while time-travelling.
// Each change says what it was and what it is now, and opens its fact.
const KIND: Record<ChangeKind, { label: string; chip: (n: number) => string; tone: Tone; icon: typeof Flag }> = {
  new: { label: "New", chip: () => "new", tone: "ok", icon: Plus },
  changed: { label: "Changed", chip: () => "changed", tone: "accent", icon: ArrowRightLeft },
  disputed: { label: "Disputed", chip: () => "disputed", tone: "bad", icon: TriangleAlert },
  settled: { label: "Settled", chip: () => "settled", tone: "ok", icon: Scale },
  ended: { label: "Ended", chip: () => "ended", tone: "mute", icon: CircleSlash },
  stale: { label: "Went stale", chip: () => "went stale", tone: "warn", icon: Clock3 },
  question: { label: "Question", chip: (n) => (n === 1 ? "question" : "questions"), tone: "warn", icon: CircleHelp },
  answered: { label: "Answered", chip: () => "answered", tone: "ok", icon: CircleCheck },
};
const ORDER: ChangeKind[] = ["changed", "disputed", "settled", "new", "stale", "question", "answered", "ended"];

/** The visit before this one: read once per browser session; this visit becomes the next one's baseline. */
function useLastVisit(memory: string): number | null {
  const [prev] = useState(() => {
    const key = `mm-visit:${memory}`, kept = sessionStorage.getItem(`${key}:base`);
    if (kept !== null) return kept ? Number(kept) : null;
    const stored = localStorage.getItem(key);
    sessionStorage.setItem(`${key}:base`, stored ?? "");
    localStorage.setItem(key, String(Date.now()));
    return stored ? Number(stored) : null;
  });
  return prev;
}

function Transition({ c }: { c: Change }) {
  const show = (x: FactState | null) => (!x ? "—" : x.status === "disputed" ? (x.alternatives as unknown[]).map(value).join(" vs ")
    : c.fact.member ? (x.value === false ? "no longer" : "holds") : x.shown ?? value(x.value));
  switch (c.kind) {
    case "new": return <span className="tx"><span className="val sm">{show(c.after)}</span></span>;
    case "changed":
    case "settled":
      return <span className="tx"><span className="val sm old">{show(c.before)}</span><ArrowRight size={12} className="tx-arrow" /><span className="val sm">{show(c.after)}</span></span>;
    case "disputed":
      return <span className="tx">{c.before && <><span className="val sm old">{show(c.before)}</span><ArrowRight size={12} className="tx-arrow" /></>}<span className="val sm bad">{show(c.after)}</span></span>;
    case "ended": return <span className="tx"><span className="val sm old">{show(c.before)}</span><span className="muted">no longer held</span></span>;
    case "stale": return <span className="muted">not confirmed since {c.confirmed ? DAY_MON.format(ms(c.confirmed)) : "a while"}</span>;
    case "question": return <span className="muted">{c.question}</span>;
    case "answered": return <span className="muted">its missing context was given</span>;
  }
}

function ChangesCard({ catalog }: { catalog: Catalog }) {
  const { route, asOf, openFact, version } = useMesh();
  const memory = route.memory!;
  const visited = useLastVisit(memory);
  const [seenAt, setSeenAt] = useState<number | null>(null);
  const [all, setAll] = useState(false);
  const [data, setData] = useState<Changes | null>(null);
  const clock = ms(catalog.clock) || Date.now();
  const baseline = seenAt ?? visited;
  const mode = asOf !== null ? "moment" : baseline !== null && baseline < clock ? "visit" : "week";
  const since = mode === "moment" ? asOf! : mode === "visit" ? baseline! : clock - 7 * DAY_MS;

  useEffect(() => {
    let live = true;
    api.changes(memory, new Date(since).toISOString()).then((r) => live && setData(r)).catch(() => live && setData(null));
    return () => { live = false; };
  }, [memory, since, version]);

  const changes = data?.changes ?? [];
  const shown = all ? changes : changes.slice(0, 6);
  const window = mode === "moment" ? `between ${DAY_MON.format(asOf!)} and now`
    : mode === "visit" ? `since your last visit, ${DAY_MON.format(baseline!)}`
    : `in the last week of evidence, ${DAY_MON.format(clock - 7 * DAY_MS)} to ${DAY_MON.format(clock)}`;
  const counts = ORDER.filter((k) => data?.counts[k]);
  return (
    <ListCard title="What changed" count={changes.length}
              action={mode === "visit" ? <button className="link-btn" onClick={() => setSeenAt(Date.now())}>Mark as seen</button>
                : changes.length > 6 ? more(all ? "Fewer" : `All ${num(changes.length)}`, () => setAll((a) => !a)) : undefined}
              empty={data && changes.length === 0 ? <Empty icon={<GitCommitVertical size={18} />} title="Nothing changed">Nothing changed {window}.</Empty> : undefined}>
      <div className="chg-head">
        <span className="muted small">{window[0].toUpperCase() + window.slice(1)}</span>
        <div className="chg-summary">
          {counts.map((k) => (
            <span key={k} className={`chg-chip ${KIND[k].tone}`}><i /><NumberFlow value={data!.counts[k] ?? 0} /> {KIND[k].chip(data!.counts[k] ?? 0)}</span>
          ))}
        </div>
      </div>
      <div className={`chg-list${all ? " all" : ""}`}>
        {shown.map((c, i) => {
          const Icon = KIND[c.kind].icon;
          const where = [ctx(c.fact.context), c.fact.member].filter(Boolean).join(" · ");
          return (
            <div key={`${c.kind}-${c.fact.entity}-${c.fact.attribute}-${where}`} className="chg-row" style={{ "--i": i } as CSSProperties}>
              <Line icon={<Icon size={16} strokeWidth={1.8} />} tone={KIND[c.kind].tone}
                    title={<>{c.name}<span className="muted"> · {c.label}{where ? ` · ${where}` : ""}</span></>}
                    detail={<Transition c={c} />}
                    meta={<Tip content={`${KIND[c.kind].label}${c.at ? ` · ${when(c.at)}` : ""}`}><span>{c.at ? DAY_MON.format(ms(c.at)) : ""}</span></Tip>}
                    onOpen={() => openFact(c.fact)} />
            </div>
          );
        })}
      </div>
    </ListCard>
  );
}

/* --------------------------------------------------------------- sources */
function SourcesCard({ graph }: { graph: MemoryGraph | null }) {
  const { openGraph } = useMesh();
  const rows = useMemo(() => {
    if (!graph) return [];
    return graph.sources.map((s) => {
      const links = graph.links.filter((l) => l.source === s.id);
      const claims = links.reduce((n, l) => n + l.claims, 0);
      const counted = links.reduce((n, l) => n + (l.statuses.accepted ?? 0) + (l.statuses.corroborating ?? 0), 0);
      return { ...s, claims, counted, subjects: links.length };
    }).sort((a, b) => b.claims - a.claims || b.authority - a.authority);
  }, [graph]);
  const max = Math.max(1, ...rows.map((r) => r.claims));
  return (
    <ListCard title="Sources" count={rows.length} action={more("Graph", () => openGraph(null))}>
      <div className="ranks">
        {rows.slice(0, 7).map((r) => (
          <Tip key={r.id} side="left" content={`${num(r.counted)} of ${num(r.claims)} claims count toward an answer · ${num(r.subjects)} subjects · ${kindLabel(r.kind)}`}>
            <div className="rank">
              <SourceIcon kind={r.kind} size={15} />
              <span className="rank-name truncate">{r.name}</span>
              <span className="rank-weight">weight {r.authority}</span>
              <span className="rank-count num">{compact(r.claims)}</span>
              <span className="rank-bar"><span style={{ width: `${(r.claims / max) * 100}%` }} /><span className="counted" style={{ width: `${(r.counted / max) * 100}%` }} /></span>
            </div>
          </Tip>
        ))}
      </div>
      <div className="ranks-legend">
        <span><i className="counted" />counts toward an answer</span><span><i />rejected, corrected or a plan</span>
        {rows.length > 7 && <span className="grow" style={{ textAlign: "right" }}>+{rows.length - 7} more on the graph</span>}
      </div>
    </ListCard>
  );
}

/* -------------------------------------------------------------- subjects */
// Many kinds of subject: one row per kind, with how its facts stand. One kind: the subjects themselves.
function SubjectsCard({ catalog, attention }: { catalog: Catalog; attention: Attention[] }) {
  const { openFacts, openFact } = useMesh();
  const kinds = useMemo(() => {
    const by = new Map<string, Catalog["subjects"]>();
    for (const s of catalog.subjects) by.set(s.type ?? "", [...(by.get(s.type ?? "") ?? []), s]);
    const flagged = new Set(attention.map((a) => a.fact?.entity).filter(Boolean));
    return [...by.entries()].sort((a, b) => typeRank(a[0]) - typeRank(b[0])).map(([type, subjects]) => {
      const facts = subjects.flatMap((s) => s.facts).filter((f) => !f.derived);
      const settled = facts.filter((f) => f.status === "accepted").length;
      const disputed = facts.filter((f) => f.status === "disputed").length;
      const updated = facts.map((f) => f.last_recorded ?? "").sort().pop();
      return { type, subjects, facts: facts.length, settled, disputed, open: facts.length - settled - disputed,
               attention: subjects.filter((s) => flagged.has(s.entity)).length, updated };
    });
  }, [catalog, attention]);
  const latest = (s: Catalog["subjects"][number]) => s.facts.map((f) => f.last_recorded ?? "").sort().pop() ?? "";

  if (kinds.length <= 1) {
    const subjects = [...catalog.subjects].sort((a, b) => latest(b).localeCompare(latest(a))).slice(0, 6);
    return (
      <ListCard title="Subjects" count={catalog.subjects.length} action={more("All facts", () => openFacts(null))}>
        {subjects.map((s) => {
          const main = s.facts.filter((f) => !f.derived && !f.member);
          const flags = s.facts.filter((f) => f.derived && f.value === true).length;
          return (
            <Line key={s.entity} icon={<span className="act-dot mute" />} title={s.name}
                  detail={main.map((f) => `${f.status === "disputed" ? f.alternatives.map(value).join(" / ") : value(f.value)}${Object.keys(f.context).length ? ` ${ctx(f.context)}` : ""}`).join(" · ") || "—"}
                  meta={flags ? <span className="warn-text">{flags} flag{flags > 1 ? "s" : ""}</span> : short(latest(s))}
                  onOpen={() => main[0] && openFact({ entity: s.entity, attribute: main[0].attribute, context: main[0].context })} />
          );
        })}
      </ListCard>
    );
  }
  return (
    <ListCard title="Subjects" count={catalog.subjects.length} action={more("All facts", () => openFacts(null))}>
      <div className="kinds">
        {kinds.slice(0, 8).map((k) => (
          <div key={k.type} className="kind-row" {...pressable(() => openFacts(`type:${k.type}`))}>
            <span className="kind-name">{typeLabel(k.type)}</span>
            <span className="kind-count num">{num(k.subjects.length)}</span>
            <Tip content={`${num(k.facts)} facts: ${num(k.settled)} settled · ${num(k.disputed)} disputed · ${num(k.open)} without an answer`}>
              <span className="kind-bar">
                <span style={{ flex: k.settled }} className="s-ok" />
                {k.disputed > 0 && <span style={{ flex: k.disputed }} className="s-bad" />}
                {k.open > 0 && <span style={{ flex: k.open }} className="s-open" />}
              </span>
            </Tip>
            <span className="kind-meta">{k.attention > 0 ? <span className="warn-text">{k.attention} need{k.attention === 1 ? "s" : ""} you</span> : <span className="faint num">{short(k.updated)}</span>}</span>
          </div>
        ))}
      </div>
    </ListCard>
  );
}

export function Loading() {
  return (
    <div className="overview" aria-busy="true">
      <div className="tiles">{[0, 1, 2, 3].map((i) => <div key={i} className="card skeleton" style={{ height: 124 }} />)}</div>
      <div className="card skeleton" style={{ height: 300 }} />
    </div>
  );
}
