import { ArrowRight, CircleHelp, Flag, GitCommitVertical, Layers, ShieldCheck, TriangleAlert } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import type { Catalog, CatalogFact, Decision, FactRef } from "../api";
import { ACTION, attr, ctx, dayOf, dayStart, ms, short, summary, value, when, type Tone } from "../lib/format";
import { describe, useMesh } from "../lib/mesh";
import { SourceIcon } from "../ui/brand";
import { Badge, Button, Empty, pressable, Tip } from "../ui/kit";

/* ------------------------------------------------------------ attention */
type Attention = { id: string; tone: Tone; icon: typeof Flag; title: string; detail: string; quote?: string | null; meta: string; fact?: FactRef };

function attention(catalog: Catalog): Attention[] {
  const items: Attention[] = [];
  for (const q of catalog.questions) {
    items.push({ id: `q-${q.claim}`, tone: "warn", icon: CircleHelp, title: `${q.entity} · ${attr(q.attribute)}`,
                 detail: `Says “${value(q.value)}”. ${q.question}`, quote: q.text, meta: `${q.source} · ${short(q.recorded_at)}` });
  }
  const derived = new Map(catalog.attributes.map((a) => [a.name, a]));
  for (const s of catalog.subjects) {
    for (const f of s.facts) {
      const ref = { entity: s.entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) };
      if (f.status === "disputed") {
        items.push({ id: `d-${s.entity}-${f.attribute}-${ctx(f.context)}`, tone: "bad", icon: TriangleAlert, title: `${s.entity} · ${attr(f.attribute)}`,
                     detail: `Sources disagree: ${f.alternatives.map(value).join(" or ")}`, meta: ctx(f.context), fact: ref });
      } else if (f.derived && f.value === true) {
        const premise = derived.get(f.attribute)?.derived_from[0];
        const basis = premise && s.facts.find((p) => p.attribute === premise && ctx(p.context) === ctx(f.context));
        items.push({ id: `f-${s.entity}-${f.attribute}-${ctx(f.context)}`, tone: "warn", icon: Flag, title: `${s.entity} · ${ctx(f.context)}`,
                     detail: `${attr(f.attribute)}${basis ? ` · ${value(basis.value)}` : ""}`, meta: f.since ? `since ${short(f.since)}` : "", fact: ref });
      }
    }
  }
  return items;
}

/* ------------------------------------------------------------------ page */
export function OverviewPage() {
  const { catalog, decisions } = useMesh();
  const items = useMemo(() => (catalog ? attention(catalog) : []), [catalog]);
  if (!catalog) return <Loading />;

  const facts = catalog.subjects.reduce((n, s) => n + s.facts.length, 0);
  const questions = items.filter((i) => i.icon === CircleHelp).length;
  const disputes = items.filter((i) => i.tone === "bad").length;
  const flags = items.length - questions - disputes;
  const top = [...catalog.sources].sort((a, b) => b.authority - a.authority)[0];

  return (
    <>
      <div className="grid-4">
        <Stat icon={<Layers size={15} />} label="Facts" value={facts} foot={`across ${catalog.counts.subjects} subjects`} />
        <Stat icon={<TriangleAlert size={15} />} label="Needs attention" value={items.length} tone={items.length ? "warn" : undefined}
              foot={[questions && `${questions} question${questions > 1 ? "s" : ""}`, disputes && `${disputes} disputed`, flags && `${flags} flagged`].filter(Boolean).join(" · ") || "All clear"} />
        <Stat icon={<GitCommitVertical size={15} />} label="Decisions" value={catalog.counts.decisions}
              foot={`from ${catalog.counts.observations} pieces of evidence`} extra={<PerDay decisions={decisions} />} />
        <Stat icon={<ShieldCheck size={15} />} label="Sources" value={catalog.sources.length} foot={top ? `Most trusted: ${top.name}` : "None yet"} />
      </div>
      <div className="grid-2">
        <Subjects catalog={catalog} />
        <div className="stack" style={{ gap: 16 }}>
          <NeedsAttention items={items} />
          <Trust catalog={catalog} />
        </div>
      </div>
      <Recent decisions={decisions} />
    </>
  );
}

function Stat({ icon, label, value: v, foot, tone, extra }: { icon: ReactNode; label: string; value: number; foot: string; tone?: Tone; extra?: ReactNode }) {
  return (
    <div className="card stat">
      <div className="label">{icon}{label}</div>
      <div className="row" style={{ alignItems: "flex-end", justifyContent: "space-between" }}>
        <div className="value num" style={tone === "warn" ? { color: "var(--warn)" } : undefined}>{v}</div>
        {extra}
      </div>
      <div className="foot">{foot}</div>
    </div>
  );
}

/** Decisions per day as a small bar row; hover names the day and count. */
function PerDay({ decisions }: { decisions: Decision[] }) {
  const days = useMemo(() => {
    const counts = new Map<number, number>();
    for (const d of decisions) counts.set(dayStart(ms(d.at)), (counts.get(dayStart(ms(d.at))) ?? 0) + 1);
    const keys = [...counts.keys()].sort((a, b) => a - b);
    if (!keys.length) return [];
    const out: { day: number; n: number }[] = [];
    for (let t = keys[0]; t <= keys[keys.length - 1]; t += 86400000) out.push({ day: t, n: counts.get(t) ?? 0 });
    return out.slice(-7);
  }, [decisions]);
  if (!days.length) return null;
  const max = Math.max(...days.map((d) => d.n));
  const w = 10, gap = 4, h = 30;
  return (
    <svg width={days.length * (w + gap) - gap} height={h} role="img" aria-label="Decisions per day" style={{ marginBottom: 4 }}>
      {days.map((d, i) => {
        const bh = Math.max(3, (d.n / max) * h);
        return (
          <Tip key={d.day} content={`${dayOf(d.day)} · ${d.n} decision${d.n === 1 ? "" : "s"}`}>
            <g>
              <rect x={i * (w + gap) - 2} y={0} width={w + 4} height={h} fill="transparent" />
              <rect x={i * (w + gap)} y={h - bh} width={w} height={bh} rx={2} fill="var(--mark)" opacity={i === days.length - 1 ? 1 : 0.45} />
            </g>
          </Tip>
        );
      })}
    </svg>
  );
}

/* -------------------------------------------------------------- subjects */
function Subjects({ catalog }: { catalog: Catalog }) {
  const { openFact } = useMesh();
  const columns = catalog.attributes.filter((a) => !a.derived && (a.cardinality !== "many" ||
    catalog.subjects.filter((s) => s.facts.some((f) => f.attribute === a.name && f.value === true)).length >= catalog.subjects.length * 0.3));
  const flagsOf = (facts: CatalogFact[]) => facts.filter((f) => f.derived && f.value === true);
  const open = (entity: string, f?: CatalogFact) => {
    const fact = f ?? catalog.subjects.find((s) => s.entity === entity)?.facts[0];
    if (fact) openFact({ entity, attribute: fact.attribute, context: fact.context, ...(fact.member ? { member: fact.member } : {}) });
  };
  return (
    <div className="card" style={{ overflow: "hidden" }}>
      <div className="card-head">
        <h2>Subjects</h2>
        <span className="sub">{catalog.subjects.length}</span>
      </div>
      <div style={{ overflowX: "auto" }}>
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
              return (
                <tr key={s.entity} className="clickable" {...pressable(() => open(s.entity))}>
                  <td><span style={{ fontWeight: 550 }}>{s.name}</span></td>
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
                  <td>
                    <span className="row" style={{ gap: 6 }}>
                      {flagsOf(s.facts).map((f) => <Badge key={ctx(f.context)} tone="warn" icon={<Flag size={12} />}>{flagLabel(f.attribute)}</Badge>)}
                    </span>
                  </td>
                  <td className="muted num" style={{ textAlign: "right", whiteSpace: "nowrap" }}>{short(updated)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

const flagLabel = (attribute: string) => (attribute === "runtime.python_eol" ? "End of life" : attr(attribute));

/* -------------------------------------------------------------- attention */
function NeedsAttention({ items }: { items: Attention[] }) {
  const { openFact } = useMesh();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="card">
      <div className="card-head"><h2>Needs attention</h2>{items.length > 0 && <span className="sub">{items.length}</span>}</div>
      {items.length === 0 && <Empty icon={<ShieldCheck size={18} />} title="All clear">No questions, disputes or flags.</Empty>}
      {items.map((i) => {
        const Icon = i.icon;
        const expanded = open === i.id;
        return (
          <div key={i.id} className="card-row link" style={{ alignItems: "flex-start" }} aria-expanded={i.fact ? undefined : expanded}
               {...pressable(() => (i.fact ? openFact(i.fact) : setOpen(expanded ? null : i.id)))}>
            <span className={`avatar ${i.tone}`}><Icon size={15} strokeWidth={1.75} /></span>
            <div className="grow">
              <div className="row" style={{ justifyContent: "space-between" }}>
                <span style={{ fontWeight: 550 }} className="truncate">{i.title}</span>
                <span className="faint small num" style={{ whiteSpace: "nowrap" }}>{i.meta}</span>
              </div>
              <div className="muted small">{i.detail}</div>
              {expanded && i.quote && <div className="quote-block">“{i.quote}”</div>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------------ trust */
function Trust({ catalog }: { catalog: Catalog }) {
  const sources = [...catalog.sources].sort((a, b) => b.authority - a.authority);
  const main = catalog.attributes.find((a) => !a.derived && a.thresholds.change > 0);
  const t = main?.thresholds;
  return (
    <div className="card">
      <div className="card-head">
        <h2>Source trust</h2>
        {main && <span className="sub truncate">for {attr(main.name)}</span>}
      </div>
      <div className="card-body stack" style={{ gap: 10 }}>
        {sources.map((s) => {
          const can = !t ? null : s.authority >= t.change ? "Can change it" : s.authority >= t.first_value ? "Can set a first value" : s.authority >= t.counts ? "Supports only" : "Ignored";
          return (
            <div key={s.id} className="trust-row">
              <SourceIcon kind={s.kind} name={s.name} authority={s.authority} size={14} />
              <div className="grow">
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <span className="truncate" style={{ fontWeight: 500 }}>{s.name}</span>
                  <Tip content={can}><span className="num muted small">{s.authority}</span></Tip>
                </div>
                <div className="trust-track" aria-hidden="true">
                  <div className="trust-fill" style={{ width: `${s.authority}%`, opacity: t && s.authority < t.change ? (s.authority < t.counts ? 0.35 : 0.6) : 1 }} />
                  {t && <span className="trust-tick" style={{ left: `${t.change}%` }} />}
                  {t && t.counts > 0 && <span className="trust-tick" style={{ left: `${t.counts}%` }} />}
                </div>
              </div>
            </div>
          );
        })}
        {t && (
          <div className="trust-legend small faint">
            <span><span className="trust-tick-key" /> {t.counts}: counts as evidence</span>
            <span><span className="trust-tick-key" /> {t.change}: can change a value</span>
          </div>
        )}
      </div>
    </div>
  );
}

/* ----------------------------------------------------------------- recent */
function Recent({ decisions }: { decisions: Decision[] }) {
  const { go, openFact } = useMesh();
  const recent = decisions.slice(0, 6);
  return (
    <div className="card">
      <div className="card-head">
        <h2>Recent decisions</h2>
        <div className="grow" />
        <Button size="sm" variant="ghost" onClick={() => go("activity")}>View all <ArrowRight size={14} /></Button>
      </div>
      {recent.length === 0 && <Empty icon={<GitCommitVertical size={18} />} title="Nothing yet">Decisions appear here as evidence arrives.</Empty>}
      {recent.map((d) => {
        const a = ACTION[d.action] ?? { label: d.action, tone: "mute" as Tone };
        const { subject } = describe(d);
        return (
          <div key={d.seq} className="card-row link" {...pressable(() => d.fact && openFact(d.fact))}>
            <SourceIcon kind={d.source_kind} name={d.source ?? undefined} size={14} />
            <div className="grow" style={{ minWidth: 0 }}>
              <div className="row">
                <span style={{ fontWeight: 550 }} className="truncate">{subject}</span>
                <Badge tone={a.tone}>{a.label}</Badge>
              </div>
              <div className="muted small truncate">{summary(d.reason)}</div>
            </div>
            <Tip content={when(d.at)}><span className="faint small num" style={{ whiteSpace: "nowrap" }}>{short(d.at)}</span></Tip>
          </div>
        );
      })}
    </div>
  );
}

export function Loading() {
  return (
    <div className="stack" style={{ gap: 16 }} aria-busy="true">
      <div className="grid-4">{[0, 1, 2, 3].map((i) => <div key={i} className="card skeleton" style={{ height: 112 }} />)}</div>
      <div className="grid-2"><div className="card skeleton" style={{ height: 360 }} /><div className="card skeleton" style={{ height: 360 }} /></div>
    </div>
  );
}

