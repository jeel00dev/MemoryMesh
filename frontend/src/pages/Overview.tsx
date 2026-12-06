// Overview: what holds, what changed, what needs a person — in reading order.
//   1. Four tiles with one anatomy (label, number, note, a sparkline of the same days): the F-pattern's first line.
//   2. One full-width chart of decisions per day; hover a segment for its count and its share of that day.
//   3. Two equal cards: what needs attention, what changed last.
//   4. Two equal cards: where knowledge comes from, what it is about.
// Colour carries meaning only where something needs a person (amber, red); everything else stays neutral.
import { ArrowRight, ChevronRight, CircleHelp, Flag, GitCommitVertical, Hourglass, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, type ActivityDay, type Catalog, type Decision, type FactRef, type MemoryGraph } from "../api";
import { ACTION, attr, compact, ctx, dayOf, ms, num, short, stated, typeLabel, typeRank, value, when, type Tone } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { kindLabel, SourceIcon } from "../ui/brand";
import { Empty, pressable, Tip } from "../ui/kit";

/* ---------------------------------------------------------------- series */
// Every decision falls in one of three groups, each drawn in a validated colour.
export const SERIES = [
  { id: "changed", label: "Changed", actions: ["record", "replace", "modify"], color: "var(--mark)" },
  { id: "kept", label: "Confirmed", actions: ["corroborate", "coexist"], color: "var(--mark-2)" },
  { id: "held", label: "Rejected or paused", actions: ["reject", "defer"], color: "var(--mark-neutral)" },
] as const;
const sumOf = (d: ActivityDay, actions: readonly string[]) => actions.reduce((n, a) => n + (d.decisions[a] ?? 0), 0);

/* ------------------------------------------------------------- attention */
export type Attention = { id: string; tone: Tone; icon: typeof Flag; kind: string; title: string; detail: string; meta: string; fact?: FactRef; quote?: string | null };

/** Everything that waits for a person: disputes, open questions, unverified reports, and conclusions that raise a flag. */
export function attentionOf(catalog: Catalog): Attention[] {
  const disputes: Attention[] = [], questions: Attention[] = [], unverified: Attention[] = [], flags: Attention[] = [];
  const names = new Map(catalog.subjects.map((s) => [s.entity, s.name]));
  for (const q of catalog.questions) {
    questions.push({ id: `q-${q.claim}`, tone: "warn", icon: CircleHelp, kind: "Question", title: `${names.get(q.entity) ?? q.entity} · ${attr(q.attribute)}`,
                     detail: `Says “${value(q.value)}”. ${q.question}`, quote: q.text, meta: short(q.recorded_at) });
  }
  const specs = new Map(catalog.attributes.map((a) => [a.name, a]));
  for (const s of catalog.subjects) {
    for (const f of s.facts) {
      const ref = { entity: s.entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) };
      const where = Object.keys(f.context).length ? ` · ${ctx(f.context)}` : "";
      if (f.status === "disputed") {
        disputes.push({ id: `d-${s.entity}-${f.attribute}-${ctx(f.context)}`, tone: "bad", icon: TriangleAlert, kind: "Dispute",
                        title: `${s.name} · ${attr(f.attribute)}${where}`, detail: `Sources disagree: ${f.alternatives.map(value).join(" or ")}`,
                        meta: short(f.last_recorded), fact: ref });
      } else if (f.status === "unknown" && f.pending === "unverified") {
        unverified.push({ id: `u-${s.entity}-${f.attribute}-${ctx(f.context)}`, tone: "warn", icon: Hourglass, kind: "Unverified",
                          title: `${s.name} · ${attr(f.attribute)}${where}`, detail: "Only weak evidence: nothing strong enough has confirmed it",
                          meta: short(f.last_recorded), fact: ref });
      } else if (f.derived && f.value === true) {
        const premise = specs.get(f.attribute)?.derived_from[0];
        const basis = premise && s.facts.find((p) => p.attribute === premise && ctx(p.context) === ctx(f.context));
        flags.push({ id: `f-${s.entity}-${f.attribute}-${ctx(f.context)}`, tone: "warn", icon: Flag, kind: "Flag",
                     title: `${s.name}${where}`, detail: `${attr(f.attribute)}${basis ? `: ${value(basis.value)}` : ""}`,
                     meta: f.since ? short(f.since) : "", fact: ref });
      }
    }
  }
  return [...disputes, ...questions, ...unverified, ...flags];
}

/* ------------------------------------------------------------------ page */
export function OverviewPage() {
  const { catalog, decisions, route, version } = useMesh();
  const [days, setDays] = useState<ActivityDay[] | null>(null);
  const [graph, setGraph] = useState<MemoryGraph | null>(null);
  const memory = route.memory;

  useEffect(() => {
    if (!memory) return;
    let live = true;
    api.activity(memory, 60).then((r) => live && setDays(r.days)).catch(() => live && setDays([]));
    api.graph(memory, { relations: false }).then((g) => live && setGraph(g)).catch(() => live && setGraph(null));
    return () => { live = false; };
  }, [memory, version]);

  const items = useMemo(() => (catalog ? attentionOf(catalog) : []), [catalog]);
  const series = useMemo(() => calendar(days ?? []), [days]);
  if (!catalog || !days) return <Loading />;

  return (
    <div className="overview">
      <Tiles catalog={catalog} series={series} attention={items} graph={graph} />
      <ActivityCard series={series} />
      <div className="ov-pair">
        <AttentionCard items={items} />
        <ChangesCard decisions={decisions} catalog={catalog} />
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
  const plural: Record<string, string> = { Dispute: "disputes", Question: "questions", Unverified: "unverified", Flag: "flags" };
  const kinds = [...byKind].map(([k, n]) => `${n} ${n === 1 ? k.toLowerCase() : plural[k] ?? k.toLowerCase()}`);
  const types = new Set(catalog.subjects.map((s) => s.type)).size;
  return (
    <section className="tiles" aria-label="Summary">
      <Tile label="Evidence" value={catalog.counts.observations} points={series.map((d) => d.day.evidence)}
            note={`${num(catalog.counts.claims)} claims from ${graph?.sources.length ?? catalog.sources.length} sources`} />
      <Tile label="Facts" value={facts.length} points={series.map((d) => d.day.decisions.record ?? 0)}
            note={`${num(catalog.subjects.length)} subjects${types > 1 ? ` of ${types} kinds` : ""} · ${num(derived)} by rules`} />
      <Tile label="Changes" value={changes} points={series.map((d) => sumOf(d.day, SERIES[0].actions))}
            note={`${num(corrections)} correction${corrections === 1 ? "" : "s"} · ${num(total(SERIES[1].actions))} confirmations`} />
      <Tile label="Needs attention" value={attention.length} tone={attention.length ? "warn" : undefined}
            points={series.map((d) => d.day.decisions.defer ?? 0)} note={kinds.join(" · ") || "Nothing waiting"} />
    </section>
  );
}

function Tile({ label, value: v, note, points, tone }: { label: string; value: number; note: string; points: number[]; tone?: Tone }) {
  return (
    <div className="card tile">
      <div className="tile-label">{tone && <span className={`dot ${tone}`} />}{label}</div>
      <div className="tile-row">
        <div className="tile-value num">{num(v)}</div>
        <Spark points={points} tone={tone} />
      </div>
      <div className="tile-note truncate">{note}</div>
    </div>
  );
}

/** A day-by-day trace, as wide as the tile allows: the shape only, no axes. */
function Spark({ points, tone }: { points: number[]; tone?: Tone }) {
  const W = 104, H = 34;
  if (points.length < 2 || points.every((p) => p === 0)) return <svg className="spark" width={W} height={H} aria-hidden="true" />;
  const max = Math.max(...points);
  const x = (i: number) => 2 + (i / (points.length - 1)) * (W - 4);
  const y = (p: number) => H - 3 - (p / max) * (H - 8);
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p).toFixed(1)}`).join(" ");
  const color = tone === "warn" ? "var(--warn)" : "var(--mark)";
  return (
    <svg className="spark" width={W} height={H} aria-hidden="true">
      <path d={`${line} L${x(points.length - 1)},${H} L${x(0)},${H} Z`} fill={color} opacity={0.1} />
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

type Seg = { series: (typeof SERIES)[number]; n: number; y0: number; y1: number };

function ActivityCard({ series }: { series: { t: number; day: ActivityDay }[] }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(900);
  const [hover, setHover] = useState<{ i: number; id: string } | null>(null);
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const H = 248, top = 24, bottom = 30, left = 44, right = 12;
  const plotH = H - top - bottom, plotW = Math.max(160, width - left - right);
  const totals = series.map((s) => SERIES.reduce((n, x) => n + sumOf(s.day, x.actions), 0));
  // One day far above the rest (an initial import) would flatten every other day: it is drawn broken, with its true total.
  const ranked = [...totals].sort((a, b) => b - a);
  const ceiling = ranked.length > 3 && ranked[0] > 3 * ranked[1] ? ranked[1] * 1.3 : Infinity;
  const step = niceStep(Math.min(Math.max(...totals, 1), ceiling));
  const max = Math.ceil(Math.min(Math.max(...totals, 1), ceiling) / step) * step;
  const y = (v: number) => top + plotH - (v / max) * plotH;
  const slot = plotW / Math.max(1, series.length);
  const barW = Math.min(28, slot * 0.5);
  const ticks: number[] = [];
  for (let v = 0; v <= max; v += step) ticks.push(v);
  const all = SERIES.map((x) => ({ ...x, total: series.reduce((n, s) => n + sumOf(s.day, x.actions), 0) }));

  // Stack bottom-up; every segment keeps at least 2px so a single decision stays visible and hoverable.
  // A broken bar keeps its proportions but stops just under the top of the plot.
  const bars = series.map((s, i) => {
    let acc = top + plotH;
    const segs: Seg[] = [];
    const squeeze = totals[i] > max ? (plotH - 6) / ((totals[i] / max) * plotH) : 1;
    for (const x of SERIES) {
      const n = sumOf(s.day, x.actions);
      if (!n) continue;
      const h = Math.max(2, (n / max) * plotH * squeeze);
      segs.push({ series: x, n, y0: acc, y1: acc - h });
      acc -= h;
    }
    return segs;
  });
  const cx = (i: number) => left + slot * i + slot / 2;
  const seg = hover ? bars[hover.i].find((g) => g.series.id === hover.id) : undefined;
  const tip = hover && seg ? { seg, day: series[hover.i], total: totals[hover.i] } : null;

  return (
    <section className="card chart-card">
      <div className="card-head">
        <h2>Activity</h2>
        <span className="sub">decisions per day</span>
        <div className="grow" />
        <div className="legend-inline">
          {all.map((s) => <span key={s.id}><i style={{ background: s.color }} />{s.label}<b className="num">{compact(s.total)}</b></span>)}
        </div>
      </div>
      <div ref={wrap} className="activity-chart" onMouseLeave={() => setHover(null)}>
        {series.length === 0 ? <Empty icon={<ChevronRight size={18} />} title="No activity yet" /> : (
          <svg width={width} height={H} role="group"
               aria-label={`Decisions per day over ${series.length} days, ${num(totals.reduce((a, b) => a + b, 0))} in all`}>
            {ticks.map((v) => (
              <g key={v}>
                <line x1={left} x2={left + plotW} y1={y(v)} y2={y(v)} className="grid" />
                <text x={left - 10} y={y(v) + 4} textAnchor="end" className="axis">{compact(v)}</text>
              </g>
            ))}
            {series.map((s, i) => (
              <g key={s.t}>
                {bars[i].map((g, j) => {
                  const topmost = j === bars[i].length - 1;
                  const on = hover?.i === i && hover.id === g.series.id;
                  const h = g.y0 - g.y1;
                  const label = `${g.series.label}, ${dayOf(s.t)}: ${num(g.n)} of ${num(totals[i])} (${Math.round((g.n / totals[i]) * 100)}%)`;
                  return (
                    <g key={g.series.id} className={`seg${hover && !on ? " dim" : ""}`} fill={g.series.color} tabIndex={0} role="img" aria-label={label}
                       onPointerEnter={() => setHover({ i, id: g.series.id })} onFocus={() => setHover({ i, id: g.series.id })} onBlur={() => setHover(null)}>
                      {/* a target a little larger than the mark, so thin segments are easy to hit */}
                      <rect x={cx(i) - barW / 2 - 6} y={Math.min(g.y1, g.y0 - 8)} width={barW + 12} height={Math.max(8, h)} fill="transparent" />
                      {topmost
                        ? <path d={roundTop(cx(i) - barW / 2, g.y1, barW, h, Math.min(4, h / 2))} />
                        : <rect x={cx(i) - barW / 2} y={g.y1 + 2} width={barW} height={Math.max(1, h - 2)} />}
                    </g>
                  );
                })}
                {totals[i] > max && (
                  <g className="bar-break" aria-hidden="true">
                    <path d={`M${cx(i) - barW / 2 - 3},${top + 22} l${barW + 6},-6 M${cx(i) - barW / 2 - 3},${top + 28} l${barW + 6},-6`} />
                  </g>
                )}
                {totals[i] > 0 && <text x={cx(i)} y={(bars[i].at(-1)?.y1 ?? y(totals[i])) - 8} textAnchor="middle" className="bar-total">{compact(totals[i])}</text>}
                {(series.length <= 12 || i % Math.ceil(series.length / 12) === 0) && (
                  <text x={cx(i)} y={H - 9} textAnchor="middle" className="axis">{dayOf(s.t).replace(/ \w+$/, "")}</text>
                )}
              </g>
            ))}
          </svg>
        )}
        {tip && hover && (() => {
          // beside the bar, on whichever side has room; vertically centred on the segment, inside the plot
          const right = cx(hover.i) + barW / 2 + 12;
          const left = right + 270 > width ? cx(hover.i) - barW / 2 - 12 - 262 : right;
          const mid = (tip.seg.y0 + tip.seg.y1) / 2;
          return (
            <div className="chart-tip activity-tip" role="status" style={{ left: Math.max(4, left), top: Math.max(4, Math.min(mid - 48, H - 104)) }}>
              <div className="tip-head"><i style={{ background: tip.seg.series.color }} />{tip.seg.series.label}<span className="tip-day">{dayOf(tip.day.t)}</span></div>
              <div className="tip-big num">{num(tip.seg.n)}<span className="tip-share">{Math.round((tip.seg.n / tip.total) * 100)}% of the day's {num(tip.total)}</span></div>
              <div className="tip-actions">
                {tip.seg.series.actions.filter((a) => tip.day.day.decisions[a]).map((a) => (
                  <span key={a}>{ACTION[a]?.label ?? a}<b className="num">{num(tip.day.day.decisions[a])}</b></span>
                ))}
              </div>
            </div>
          );
        })()}
      </div>
    </section>
  );
}

/* ---------------------------------------------------------- shared rows */
function ListCard({ title, count, action, children, empty }: { title: string; count?: number; action?: ReactNode; children?: ReactNode; empty?: ReactNode }) {
  return (
    <section className="card list-card">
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

function Line({ icon, tone, title, detail, meta, onOpen }: { icon: ReactNode; tone?: Tone; title: ReactNode; detail: ReactNode; meta: ReactNode; onOpen?: () => void }) {
  return (
    <div className={`line${onOpen ? " clickable" : ""}`} {...(onOpen ? pressable(onOpen) : {})}>
      <span className={`line-icon ${tone ?? ""}`}>{icon}</span>
      <div className="line-main">
        <div className="line-title truncate">{title}</div>
        <div className="line-detail truncate">{detail}</div>
      </div>
      <div className="line-meta num">{meta}</div>
    </div>
  );
}

const more = (label: string, run: () => void) => <button className="link-btn" onClick={run}>{label} <ArrowRight size={14} /></button>;

/* ------------------------------------------------------------- attention */
function AttentionCard({ items }: { items: Attention[] }) {
  const { openFact, openFacts } = useMesh();
  return (
    <ListCard title="Needs attention" count={items.length}
              action={items.length > 6 ? more(`All ${num(items.length)}`, () => openFacts("attention")) : undefined}
              empty={items.length === 0 ? <Empty icon={<Flag size={18} />} title="Nothing waits for you">No disputes, open questions or flags.</Empty> : undefined}>
      {items.slice(0, 6).map((i) => {
        const Icon = i.icon;
        return <Line key={i.id} icon={<Icon size={16} strokeWidth={1.8} />} tone={i.tone} title={i.title} detail={i.detail}
                     meta={<Tip content={i.kind}><span>{i.meta}</span></Tip>} onOpen={i.fact ? () => openFact(i.fact!) : () => openFacts("attention")} />;
      })}
    </ListCard>
  );
}

/* ---------------------------------------------------------------- changes */
// The latest decisions that changed what the memory holds: changes, corrections and what it set aside first;
// new values fill the card only when there are fewer of those.
function ChangesCard({ decisions, catalog }: { decisions: Decision[]; catalog: Catalog }) {
  const { go, openFact } = useMesh();
  const names = useMemo(() => new Map(catalog.subjects.map((s) => [s.entity, s.name])), [catalog]);
  const changed = decisions.filter((d) => ["replace", "modify", "defer"].includes(d.action) && d.fact);
  const shown = (changed.length >= 6 ? changed : [...changed, ...decisions.filter((d) => d.action === "record" && d.fact)])
    .slice(0, 6).sort((a, b) => b.seq - a.seq);
  return (
    <ListCard title="Recent changes" action={more("All activity", () => go("activity"))}
              empty={shown.length === 0 ? <Empty icon={<GitCommitVertical size={18} />} title="Nothing yet">Changes appear here as evidence arrives.</Empty> : undefined}>
      {shown.map((d) => {
        const a = ACTION[d.action] ?? { label: d.action, tone: "mute" as Tone };
        const f = d.fact!;
        return (
          <Line key={d.seq} icon={<span className={`act-dot ${a.tone}`} />} tone={a.tone}
                title={<>{names.get(f.entity) ?? f.entity}<span className="muted"> · {attr(f.attribute)}{Object.keys(f.context).length ? ` · ${ctx(f.context)}` : ""}</span></>}
                detail={<><span className={`act-word ${a.tone}`}>{a.label}</span>{d.value !== undefined && <span className="val sm">{stated(d.value, f.member)}</span>}<span className="faint"> · {d.source}</span></>}
                meta={<Tip content={when(d.at)}><span>{short(d.at)}</span></Tip>} onOpen={() => openFact(f)} />
        );
      })}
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
