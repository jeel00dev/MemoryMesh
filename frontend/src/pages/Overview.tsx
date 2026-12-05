// Overview, laid out like a usage dashboard: headline numbers, activity per day, then ranked lists.
import { ArrowRight, ChevronRight, CircleHelp, Flag, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type ActivityDay, type Catalog, type CatalogFact, type Decision, type FactRef, type MemoryGraph } from "../api";
import { ACTION, attr, ctx, dayOf, ms, short, summary, value, when, type Tone } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { kindLabel, SourceIcon } from "../ui/brand";
import { Badge, Button, Empty, pressable, Tip } from "../ui/kit";

/* ---------------------------------------------------------------- series */
// Every decision falls in one of three groups, each drawn in a validated colour.
const SERIES = [
  { id: "changed", label: "Changed", actions: ["record", "replace", "modify"], color: "var(--mark)" },
  { id: "kept", label: "Confirmed", actions: ["corroborate", "coexist"], color: "var(--mark-2)" },
  { id: "held", label: "Rejected or paused", actions: ["reject", "defer"], color: "var(--mark-neutral)" },
] as const;
const sumOf = (d: ActivityDay, actions: readonly string[]) => actions.reduce((n, a) => n + (d.decisions[a] ?? 0), 0);

/* ------------------------------------------------------------- attention */
type Attention = { id: string; tone: Tone; icon: typeof Flag; title: string; detail: string; quote?: string | null; meta: string; fact?: FactRef };

function attention(catalog: Catalog): Attention[] {
  const items: Attention[] = [];
  for (const q of catalog.questions) {
    items.push({ id: `q-${q.claim}`, tone: "warn", icon: CircleHelp, title: `${q.entity} · ${attr(q.attribute)}`,
                 detail: `Says “${value(q.value)}”. ${q.question}`, quote: q.text, meta: short(q.recorded_at) });
  }
  const specs = new Map(catalog.attributes.map((a) => [a.name, a]));
  for (const s of catalog.subjects) {
    for (const f of s.facts) {
      const ref = { entity: s.entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) };
      if (f.status === "disputed") {
        items.push({ id: `d-${s.entity}-${f.attribute}-${ctx(f.context)}`, tone: "bad", icon: TriangleAlert, title: `${s.entity} · ${attr(f.attribute)}`,
                     detail: `Sources disagree: ${f.alternatives.map(value).join(" or ")}`, meta: ctx(f.context), fact: ref });
      } else if (f.derived && f.value === true) {
        const premise = specs.get(f.attribute)?.derived_from[0];
        const basis = premise && s.facts.find((p) => p.attribute === premise && ctx(p.context) === ctx(f.context));
        items.push({ id: `f-${s.entity}-${f.attribute}-${ctx(f.context)}`, tone: "warn", icon: Flag, title: `${s.entity} · ${ctx(f.context)}`,
                     detail: `${attr(f.attribute)}${basis ? `: ${value(basis.value)}` : ""}`, meta: f.since ? `since ${short(f.since)}` : "", fact: ref });
      }
    }
  }
  return items;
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
    api.graph(memory).then((g) => live && setGraph(g)).catch(() => live && setGraph(null));
    return () => { live = false; };
  }, [memory, version]);

  const items = useMemo(() => (catalog ? attention(catalog) : []), [catalog]);
  if (!catalog || !days) return <Loading />;

  return (
    <div className="overview">
      <Headline catalog={catalog} days={days} attention={items} />
      <div className="ov-row wide-left">
        <ActivityCard days={days} />
        <AttentionCard items={items} />
      </div>
      <div className="ov-row wide-right">
        <SourcesCard graph={graph} />
        <SubjectsCard catalog={catalog} />
      </div>
      <RecentCard decisions={decisions} />
    </div>
  );
}

/* -------------------------------------------------------------- headline */
function Headline({ catalog, days, attention: items }: { catalog: Catalog; days: ActivityDay[]; attention: Attention[] }) {
  const last = [...days].reverse().find((d) => d.evidence > 0);
  const total = (actions: readonly string[]) => days.reduce((n, d) => n + sumOf(d, actions), 0);
  const facts = catalog.subjects.reduce((n, s) => n + s.facts.length, 0);
  const derived = catalog.subjects.reduce((n, s) => n + s.facts.filter((f) => f.derived).length, 0);
  const questions = items.filter((i) => i.icon === CircleHelp).length;
  const disputes = items.filter((i) => i.tone === "bad").length;
  const flags = items.length - questions - disputes;
  return (
    <section className="card sheen headline" aria-label="Summary">
      <Metric label="Evidence" value={catalog.counts.observations}
              foot={last ? `${last.evidence} arrived ${dayOf(ms(`${last.day}T00:00:00Z`))}` : "None yet"} />
      <Metric label="Decisions" value={catalog.counts.decisions}
              foot={`${total(SERIES[0].actions)} changes · ${total(SERIES[1].actions)} confirmations`} />
      <Metric label="Facts" value={facts} foot={`${catalog.counts.subjects} subjects · ${derived} worked out by rules`} />
      <Metric label="Needs attention" value={items.length} tone={items.length ? "warn" : undefined}
              foot={[questions && `${questions} question${questions > 1 ? "s" : ""}`, disputes && `${disputes} disputed`,
                     flags && `${flags} flagged`].filter(Boolean).join(" · ") || "All clear"} />
    </section>
  );
}

function Metric({ label, value: v, foot, tone }: { label: string; value: number; foot: string; tone?: Tone }) {
  return (
    <div className="metric">
      <div className="metric-label">{tone && <span className={`dot ${tone}`} />}{label}</div>
      <div className="metric-value num">{v}</div>
      <div className="metric-foot">{foot}</div>
    </div>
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

function ActivityCard({ days }: { days: ActivityDay[] }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Every calendar day between the first and last active day, so quiet days show as gaps.
  const series = useMemo(() => {
    if (!days.length) return [];
    const byDay = new Map(days.map((d) => [d.day, d]));
    const out: { t: number; day: ActivityDay }[] = [];
    for (let t = ms(`${days[0].day}T00:00:00Z`); t <= ms(`${days[days.length - 1].day}T00:00:00Z`); t += 86400000) {
      const key = new Date(t).toISOString().slice(0, 10);
      out.push({ t, day: byDay.get(key) ?? { day: key, evidence: 0, decisions: {} } });
    }
    return out.slice(-21);
  }, [days]);

  const H = 236, top = 20, bottom = 30, left = 34, right = 8;
  const plotH = H - top - bottom, plotW = Math.max(120, width - left - right);
  const totals = series.map((s) => SERIES.reduce((n, x) => n + sumOf(s.day, x.actions), 0));
  const step = niceStep(Math.max(...totals, 1));
  const max = Math.ceil(Math.max(...totals, 1) / step) * step;
  const y = (v: number) => top + plotH - (v / max) * plotH;
  const slot = plotW / Math.max(1, series.length);
  const barW = Math.min(30, slot * 0.42);
  const ticks: number[] = [];
  for (let v = 0; v <= max; v += step) ticks.push(v);
  const tip = hover !== null ? series[hover] : null;

  return (
    <section className="card">
      <div className="card-head">
        <h2>Activity</h2>
        <span className="sub">decisions per day</span>
        <div className="grow" />
        <div className="legend-inline">
          {SERIES.map((s) => <span key={s.id}><i style={{ background: s.color }} />{s.label}</span>)}
        </div>
      </div>
      <div ref={wrap} className="activity-chart" onMouseLeave={() => setHover(null)}>
        {series.length === 0 ? <Empty icon={<ChevronRight size={18} />} title="No activity yet" /> : (
          <svg width={width} height={H} role="img"
               aria-label={`Decisions per day over ${series.length} days, ${totals.reduce((a, b) => a + b, 0)} in all`}>
            {ticks.map((v) => (
              <g key={v}>
                <line x1={left} x2={left + plotW} y1={y(v)} y2={y(v)} className="grid" />
                <text x={left - 8} y={y(v) + 4} textAnchor="end" className="axis">{v}</text>
              </g>
            ))}
            {series.map((s, i) => {
              const cx = left + slot * i + slot / 2;
              let acc = 0;
              const segments = SERIES.map((x) => ({ id: x.id, color: x.color, n: sumOf(s.day, x.actions) })).filter((x) => x.n > 0);
              return (
                <g key={s.t} onMouseEnter={() => setHover(i)}>
                  <rect x={cx - slot / 2} y={top} width={slot} height={plotH} className={`hit${hover === i ? " on" : ""}`} />
                  {segments.map((seg, j) => {
                    const y0 = y(acc), y1 = y(acc + seg.n);
                    acc += seg.n;
                    const topmost = j === segments.length - 1;
                    // 2px of surface between stacked segments
                    if (topmost) return <path key={seg.id} fill={seg.color} d={roundTop(cx - barW / 2, y1, barW, y0 - y1, Math.min(4, (y0 - y1) / 2))} />;
                    return <rect key={seg.id} x={cx - barW / 2} y={y1 + 2} width={barW} height={Math.max(1, y0 - y1 - 2)} fill={seg.color} />;
                  })}
                  {totals[i] > 0 && <text x={cx} y={y(totals[i]) - 7} textAnchor="middle" className="bar-total">{totals[i]}</text>}
                  {(series.length <= 10 || i % Math.ceil(series.length / 10) === 0) && (
                    <text x={cx} y={H - 9} textAnchor="middle" className="axis">{dayOf(s.t).replace(/ \w+$/, "")}</text>
                  )}
                </g>
              );
            })}
          </svg>
        )}
        {tip && hover !== null && (
          <div className="chart-tip activity-tip" style={{ left: Math.max(8, Math.min(left + slot * hover + slot / 2 + barW / 2 + 10, width - 210)), top: 10 }}>
            <div className="tip-title">{dayOf(tip.t)}</div>
            {SERIES.map((x) => (
              <div key={x.id} className="tip-row"><i style={{ background: x.color }} />{x.label}<b className="num">{sumOf(tip.day, x.actions)}</b></div>
            ))}
            <div className="tip-row muted"><i />Evidence received<b className="num">{tip.day.evidence}</b></div>
          </div>
        )}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------- attention */
function AttentionCard({ items }: { items: Attention[] }) {
  const { openFact } = useMesh();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section className="card">
      <div className="card-head"><h2>Needs attention</h2>{items.length > 0 && <span className="sub">{items.length}</span>}</div>
      {items.length === 0 && <Empty icon={<Flag size={18} />} title="All clear">No questions, disputes or flags.</Empty>}
      <div className="list">
        {items.map((i) => {
          const Icon = i.icon;
          const expanded = open === i.id;
          return (
            <div key={i.id} className="list-item" aria-expanded={i.fact ? undefined : expanded}
                 {...pressable(() => (i.fact ? openFact(i.fact) : setOpen(expanded ? null : i.id)))}>
              <Icon size={16} strokeWidth={1.7} className={`li-icon ${i.tone}`} />
              <div className="grow">
                <div className="li-title"><span className="truncate">{i.title}</span><span className="li-meta">{i.meta}</span></div>
                <div className="li-text">{i.detail}</div>
                {expanded && i.quote && <div className="quote-block">“{i.quote}”</div>}
              </div>
            </div>
          );
        })}
      </div>
    </section>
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
    <section className="card">
      <div className="card-head">
        <h2>Sources</h2><span className="sub">by claims</span>
        <div className="grow" />
        <Button size="sm" variant="ghost" onClick={() => openGraph(null)}>Graph <ArrowRight size={14} /></Button>
      </div>
      <div className="ranks">
        {rows.map((r) => (
          <Tip key={r.id} side="left" content={`${r.counted} of ${r.claims} claims count toward an answer · about ${r.subjects} subjects · ${kindLabel(r.kind)}`}>
            <div className="rank">
              <SourceIcon kind={r.kind} size={15} />
              <span className="rank-name truncate">{r.name}</span>
              <span className="rank-weight">weight {r.authority}</span>
              <span className="rank-count num">{r.claims}</span>
              <span className="rank-bar"><span style={{ width: `${(r.claims / max) * 100}%` }} /><span className="counted" style={{ width: `${(r.counted / max) * 100}%` }} /></span>
            </div>
          </Tip>
        ))}
      </div>
      <div className="ranks-legend"><span><i className="counted" />counts toward an answer</span><span><i />rejected, corrected or a plan</span></div>
    </section>
  );
}

/* -------------------------------------------------------------- subjects */
function SubjectsCard({ catalog }: { catalog: Catalog }) {
  const { openFact } = useMesh();
  const columns = catalog.attributes.filter((a) => !a.derived && (a.cardinality !== "many" ||
    catalog.subjects.filter((s) => s.facts.some((f) => f.attribute === a.name && f.value === true)).length >= catalog.subjects.length * 0.3));
  const open = (entity: string, f?: CatalogFact) => {
    const fact = f ?? catalog.subjects.find((s) => s.entity === entity)?.facts[0];
    if (fact) openFact({ entity, attribute: fact.attribute, context: fact.context, ...(fact.member ? { member: fact.member } : {}) });
  };
  return (
    <section className="card">
      <div className="card-head"><h2>Subjects</h2><span className="sub">{catalog.subjects.length}</span></div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Subject</th>
              {columns.map((c) => <th key={c.name}>{attr(c.name)}</th>)}
              <th>Flags</th>
              <th style={{ textAlign: "right" }}>Updated</th>
            </tr>
          </thead>
          <tbody>
            {catalog.subjects.map((s) => {
              const updated = s.facts.map((f) => f.last_recorded).filter(Boolean).sort().pop();
              const flags = s.facts.filter((f) => f.derived && f.value === true);
              return (
                <tr key={s.entity} className="clickable" {...pressable(() => open(s.entity))}>
                  <td className="strong">{s.name}</td>
                  {columns.map((c) => {
                    const facts = s.facts.filter((f) => f.attribute === c.name);
                    const shown = c.cardinality === "many" ? facts.filter((f) => f.value === true) : facts;
                    return (
                      <td key={c.name}>
                        <span className="row" style={{ gap: 6 }}>
                          {shown.length === 0 && <span className="faint">—</span>}
                          {shown.map((f) => (
                            <button key={`${ctx(f.context)}-${f.member ?? ""}`} className={`chip${f.status === "disputed" ? " bad" : ""}`}
                                    onClick={(e) => { e.stopPropagation(); open(s.entity, f); }}>
                              {c.cardinality === "many" ? f.member : f.status === "disputed" ? f.alternatives.map(value).join(" / ") : value(f.value)}
                              {Object.keys(f.context).length > 0 && <span className="chip-ctx">{ctx(f.context)}</span>}
                            </button>
                          ))}
                        </span>
                      </td>
                    );
                  })}
                  <td>{flags.length > 0 ? <Badge tone="warn">{flags.length === 1 && flags[0].attribute === "runtime.python_eol" ? "End of life" : `${flags.length} flags`}</Badge> : <span className="faint">—</span>}</td>
                  <td className="muted num" style={{ textAlign: "right" }}>{short(updated)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/* ---------------------------------------------------------------- recent */
function RecentCard({ decisions }: { decisions: Decision[] }) {
  const { go, openFact } = useMesh();
  const recent = decisions.slice(0, 8);
  return (
    <section className="card">
      <div className="card-head">
        <h2>Recent decisions</h2>
        <div className="grow" />
        <Button size="sm" variant="ghost" onClick={() => go("activity")}>All activity <ArrowRight size={14} /></Button>
      </div>
      {recent.length === 0 && <Empty icon={<ChevronRight size={18} />} title="Nothing yet">Decisions appear here as evidence arrives.</Empty>}
      <div className="table-wrap">
        <table className="table">
          <tbody>
            {recent.map((d) => {
              const a = ACTION[d.action] ?? { label: d.action, tone: "mute" as Tone };
              return (
                <tr key={d.seq} className="clickable" {...pressable(() => d.fact && openFact(d.fact))}>
                  <td className="muted num" style={{ width: 96 }}><Tip content={when(d.at)}><span>{short(d.at)}</span></Tip></td>
                  <td style={{ width: 168 }}><Badge tone={a.tone}>{a.label}</Badge></td>
                  <td><span className="strong">{d.fact?.entity ?? "—"}</span>
                    {d.fact && <span className="muted"> · {attr(d.fact.attribute)}{Object.keys(d.fact.context).length ? ` · ${ctx(d.fact.context)}` : ""}</span>}</td>
                  <td className="muted cell-truncate">{summary(d.reason)}</td>
                  <td className="muted" style={{ textAlign: "right" }}>{d.source ?? ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function Loading() {
  return (
    <div className="overview" aria-busy="true">
      <div className="card skeleton" style={{ height: 116 }} />
      <div className="ov-row wide-left"><div className="card skeleton" style={{ height: 300 }} /><div className="card skeleton" style={{ height: 300 }} /></div>
    </div>
  );
}
