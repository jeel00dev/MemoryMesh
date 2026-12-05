import { ChevronDown, ChevronRight, Code2, CornerDownRight, ListTree, Network, Pause, Play, Plus, RotateCcw, Search } from "lucide-react";
import { Tabs } from "radix-ui";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, contextParam, type Answer, type Catalog, type Decision, type Exhibit, type FactRef, type History } from "../api";
import { beliefAt, TimeChart, toneOf } from "../components/TimeChart";
import { ACTION, attr, ctx, factId, iso, ms, sameFact, short, STATUS, summary, value, when, type Tone } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { kindLabel, SourceIcon } from "../ui/brand";
import { Badge, Button, Empty, Tip, useToast } from "../ui/kit";
import { Loading } from "./Overview";

const refOf = (entity: string, f: { attribute: string; context: Record<string, string>; member?: string }): FactRef =>
  ({ entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) });

export function FactsPage() {
  const { catalog, route, openFact } = useMesh();
  const first = catalog?.subjects[0]?.facts[0];
  const fact = route.fact ?? (catalog && first ? refOf(catalog.subjects[0].entity, first) : null);
  if (!catalog) return <Loading />;
  if (!fact) return <div className="card"><Empty icon={<ListTree size={18} />} title="No facts yet">Remember something, or load the demo.</Empty></div>;
  return (
    <div className="facts">
      <FactList catalog={catalog} selected={fact} onSelect={(f) => openFact(f)} />
      <FactDetail key={factId(fact)} fact={fact} />
    </div>
  );
}

/* ------------------------------------------------------------------ list */
function FactList({ catalog, selected, onSelect }: { catalog: Catalog; selected: FactRef; onSelect: (f: FactRef) => void }) {
  const [q, setQ] = useState("");
  const many = new Set(catalog.attributes.filter((a) => a.cardinality === "many").map((a) => a.name));
  const subjects = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return catalog.subjects
      .map((s) => ({ ...s, facts: s.facts.filter((f) => words.every((w) => `${s.entity} ${s.name} ${attr(f.attribute)} ${ctx(f.context)} ${f.member ?? ""} ${value(f.value)}`.toLowerCase().includes(w))) }))
      .filter((s) => s.facts.length > 0)
      // base facts first, the conclusions drawn from them after
      .map((s) => ({ ...s, facts: [...s.facts].sort((a, b) => Number(a.derived) - Number(b.derived)) }));
  }, [catalog, q]);
  const current = useRef<HTMLButtonElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const item = current.current, box = scroller.current;
    if (item && box) box.scrollTop = item.offsetTop - box.offsetTop - box.clientHeight / 2 + item.clientHeight / 2;
  }, []);

  return (
    <div className="card fact-list">
      <div style={{ padding: 10, borderBottom: "1px solid var(--line)" }}>
        <div className="search">
          <Search size={15} />
          <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter" aria-label="Filter facts" />
        </div>
      </div>
      <div className="scroll" ref={scroller}>
        {subjects.length === 0 && <div className="empty small">No match.</div>}
        {subjects.map((s) => (
          <div key={s.entity}>
            <div className="subject-name">{s.name}</div>
            {s.facts.map((f) => {
              const ref = refOf(s.entity, f);
              const on = sameFact(ref, selected);
              const label = many.has(f.attribute) ? `${attr(f.attribute)} ${f.member}` : attr(f.attribute);
              const shown = many.has(f.attribute) ? (f.value ? "Present" : "Removed")
                : f.status === "disputed" ? f.alternatives.map(value).join(" / ") : value(f.value);
              return (
                <button key={factId(ref)} ref={on ? current : undefined} className="fact-item" aria-current={on ? "true" : undefined} onClick={() => onSelect(ref)}>
                  {f.derived && <CornerDownRight size={13} style={{ flex: "none", color: "var(--text-3)" }} />}
                  <span className="truncate">{label}</span>
                  {Object.keys(f.context).length > 0 && <span className="chip-ctx">{ctx(f.context)}</span>}
                  <span className={`value${f.status === "disputed" ? " bad" : ""}`}>{shown}</span>
                </button>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- detail */
function FactDetail({ fact }: { fact: FactRef }) {
  const { route, setTimes, version, catalog, setRemember, openFact, openGraph } = useMesh();
  const memory = route.memory!;
  const toast = useToast();
  const [history, setHistory] = useState<History | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [trail, setTrail] = useState<Decision[]>([]);
  const [tab, setTab] = useState("evidence");
  const [picked, setPicked] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    let live = true;
    api.history(memory, fact).then((h) => { if (live) { setHistory(h); setError(null); } })
      .catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [memory, fact, version]);

  const latest = ms(history?.clock ?? catalog?.clock ?? null) || Date.now();
  const t = route.t ?? latest;
  const k = route.k !== null ? Math.min(route.k, latest) : latest;
  const atLatest = k >= latest;

  // The reading's evidence trail and strength, fetched once the clocks settle.
  useEffect(() => {
    if (!history) return;
    const id = window.setTimeout(() => {
      api.why(memory, fact, iso(t), atLatest ? undefined : iso(k))
        .then((r) => { setAnswer(r.trails[0]?.answer ?? null); setTrail(r.trails[0]?.decisions ?? []); })
        .catch(() => { setAnswer(null); setTrail([]); });
    }, 160);
    return () => window.clearTimeout(id);
  }, [memory, fact, history, t, k, atLatest]);

  // Replay: step the playhead through each arrival of evidence.
  useEffect(() => {
    if (!playing || !history) return;
    const stops = [...new Set(history.evidence.map((e) => ms(e.recorded_at)))].filter((a) => a < latest).sort((a, b) => a - b).concat(latest);
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduce) { setTimes(route.t, null); setPlaying(false); return; }
    let i = 0;
    setTimes(route.t, stops[0]);
    const id = window.setInterval(() => {
      i += 1;
      if (i >= stops.length) { window.clearInterval(id); setPlaying(false); return; }
      setTimes(route.t, i === stops.length - 1 ? null : stops[i]);
    }, 700);
    return () => window.clearInterval(id);
  }, [playing]);

  if (error) return <div className="card"><Empty icon={<ListTree size={18} />} title="Can't show this fact">{error}</Empty></div>;
  if (!history) return <div className="card skeleton" style={{ height: 420 }} />;

  const reading = beliefAt(history.beliefs, t, k);
  const status: "accepted" | "disputed" | "unknown" = reading ? reading.status : "unknown";
  const hero = !reading ? "Unknown" : reading.status === "disputed" ? reading.alternatives.map(value).join(" or ") : value(reading.value);
  const subjectName = catalog?.subjects.find((s) => s.entity === fact.entity)?.name ?? fact.entity;
  const spec = catalog?.attributes.find((a) => a.name === fact.attribute);
  const known = history.evidence.filter((e) => ms(e.recorded_at) <= k);
  const sources = answer ? answer.independent_sources : null;

  const copyCall = async () => {
    const q = new URLSearchParams({ entity: fact.entity, attribute: fact.attribute, true_at: iso(t) });
    if (Object.keys(fact.context).length) q.set("context", contextParam(fact.context));
    if (fact.member) q.set("member", fact.member);
    if (!atLatest) q.set("known_at", iso(k));
    await navigator.clipboard.writeText(`curl "${window.location.origin}/v1/${memory}/recall?${q.toString().replace(/%3A/g, ":")}"`);
    toast({ tone: "ok", title: "Copied", text: "A curl command for this exact reading." });
  };

  return (
    <div className="stack" style={{ gap: 16, minWidth: 0 }}>
      <div className="card sheen fact-card">
        <div className="fact-head">
          <div className="grow" style={{ minWidth: 0 }}>
            <div className="meta">
              <span>{subjectName}</span>
              {Object.keys(fact.context).length > 0 && <><span className="sep" /><span>{ctx(fact.context)}</span></>}
              {fact.member && <><span className="sep" /><span>{fact.member}</span></>}
            </div>
            <div className="title">{attr(fact.attribute)}</div>
          </div>
          <div className="row">
            <Tip content="Copy as an API call"><Button icon variant="ghost" onClick={copyCall} aria-label="Copy as an API call"><Code2 size={16} /></Button></Tip>
            <Tip content={`Lineage graph of ${fact.entity}`}><Button icon variant="ghost" onClick={() => openGraph(fact.entity)} aria-label="Lineage graph"><Network size={16} /></Button></Tip>
            {!history.derived && <Button variant="secondary" onClick={() => setRemember(true)}><Plus size={15} /> Add evidence</Button>}
          </div>
        </div>

        <div className="reading">
          <div className={`hero num${status === "disputed" ? " dispute" : status === "unknown" ? " unknown" : ""}`}>{hero}</div>
          <div className="stack" style={{ gap: 6 }}>
            <div className="row">
              {status === "accepted" && <Badge tone="accent">Accepted</Badge>}
              {status === "disputed" && <Badge tone="bad">Disputed</Badge>}
              {status === "unknown" && <Badge>No answer</Badge>}
              {history.derived && <Badge tone="outline">Derived</Badge>}
              {status === "accepted" && answer?.strength && <span className="muted small">{strengthLabel(answer.strength, sources)}</span>}
              {status === "disputed" && answer && <span className="muted small">{disagreeing(answer)} sources disagree</span>}
            </div>
            <div className="muted small">
              {reading ? <>{reading.exact === false ? "Seen since " : "Since "}{when(reading.from)}{reading.to ? ` · until ${when(reading.to)}` : ""}</> : "Nothing recorded for this moment."}
            </div>
          </div>
        </div>

        <div className="clock-bar">
          <Tip content="The moment you're asking about. Drag the blue line.">
            <div className="clock-chip"><span className="swatch-line accent" />True at <b className="num">{when(t)}</b></div>
          </Tip>
          <Tip content="How much was known. Drag the playhead to replay.">
            <div className="clock-chip"><span className="swatch-head" />Known at <b className="num">{atLatest ? "Latest" : when(k)}</b></div>
          </Tip>
          <div className="grow" />
          <Button size="sm" variant="ghost" onClick={() => setPlaying((p) => !p)}>
            {playing ? <Pause size={14} /> : <Play size={14} />} {playing ? "Pause" : "Replay"}
          </Button>
          <Button size="sm" variant="ghost" disabled={route.t === null && route.k === null} onClick={() => setTimes(null, null)}>
            <RotateCcw size={14} /> Now
          </Button>
        </div>

        <div style={{ padding: "4px 8px 0" }}>
          <TimeChart history={history} t={t} k={k} latest={latest}
                     onChange={(nt, nk) => setTimes(nt === latest ? null : nt, nk >= latest ? null : nk)}
                     onPick={(claim) => { setTab("evidence"); setPicked(claim); }} />
        </div>
        <div className="legend">
          <span><i className="key band" />Value being read</span>
          <span><i className="key band old" />Other values</span>
          {history.beliefs.some((b) => b.status === "disputed") && <span><i className="key band bad" />Disputed</span>}
          <span><i className="key dot" />Supports</span>
          {history.evidence.some((e) => toneOf(e) === "dispute") && <span><i className="key dot bad" />Disputes</span>}
          {history.evidence.some((e) => toneOf(e) === "other") && <span><i className="key dot old" />Rejected or corrected</span>}
          {history.evidence.some((e) => toneOf(e) === "plan") && <span><i className="key dot plan" />Plan</span>}
        </div>
      </div>

      {history.derived && history.derived_from.length > 0 && (
        <div className="card derived-from">
          <CornerDownRight size={16} color="var(--text-3)" />
          <span className="muted">Worked out from</span>
          {history.derived_from.map((p) => (
            <button key={factId(p)} className="chip" onClick={() => openFact(p, route.t, route.k)}>
              {attr(p.attribute)}{Object.keys(p.context).length > 0 && <span className="chip-ctx">{ctx(p.context)}</span>}
              <ChevronRight size={13} />
            </button>
          ))}
          {spec?.description && <span className="faint small truncate">{spec.description}</span>}
        </div>
      )}

      <div className="card">
        <Tabs.Root value={tab} onValueChange={setTab}>
          <Tabs.List className="tabs" aria-label="Details">
            {!history.derived && (
              <Tabs.Trigger className="tab" value="evidence">
                Evidence <span className="count">{atLatest ? history.evidence.length : `${known.length} of ${history.evidence.length}`}</span>
              </Tabs.Trigger>
            )}
            <Tabs.Trigger className="tab" value="decisions">Decisions <span className="count">{history.decisions.length}</span></Tabs.Trigger>
            {trail.length > 0 && <Tabs.Trigger className="tab" value="why">Why this answer <span className="count">{trail.length}</span></Tabs.Trigger>}
          </Tabs.List>
          {!history.derived && (
            <Tabs.Content value="evidence">
              <EvidenceList evidence={history.evidence} k={k} picked={picked} />
            </Tabs.Content>
          )}
          <Tabs.Content value="decisions"><DecisionList decisions={[...history.decisions].reverse()} /></Tabs.Content>
          <Tabs.Content value="why"><DecisionList decisions={trail} /></Tabs.Content>
        </Tabs.Root>
      </div>
    </div>
  );
}

const disagreeing = (a: Answer) => new Set(a.alternatives.flatMap((x) => x.evidence.map((e) => e.source))).size;

function strengthLabel(strength: string, sources: number | null) {
  const n = sources ?? 0;
  const s = strength.replace(/_/g, " ");
  return n > 0 ? `${s.charAt(0).toUpperCase()}${s.slice(1)} · ${n} independent source${n === 1 ? "" : "s"}` : s;
}

/* -------------------------------------------------------------- evidence */
function EvidenceList({ evidence, k, picked }: { evidence: Exhibit[]; k: number; picked: string | null }) {
  const [open, setOpen] = useState<string | null>(picked);
  useEffect(() => { if (picked) setOpen(picked); }, [picked]);
  const rows = [...evidence].sort((a, b) => ms(b.recorded_at) - ms(a.recorded_at));
  if (!rows.length) return <Empty icon={<ListTree size={18} />} title="No evidence" />;
  return (
    <div>
      {rows.map((e) => {
        const s = STATUS[e.status] ?? { label: e.status, tone: "mute" as Tone };
        const later = ms(e.recorded_at) > k;
        const expanded = open === e.claim;
        return (
          <div key={e.claim} className={`evidence-row${later ? " later" : ""}${picked === e.claim ? " picked" : ""}`}>
            <button className="evidence-main" onClick={() => setOpen(expanded ? null : e.claim)} aria-expanded={expanded}>
              <SourceIcon kind={e.source_kind} name={e.source_name} authority={e.authority} size={14} />
              <span className="stack grow" style={{ minWidth: 0, alignItems: "flex-start" }}>
                <span className="truncate" style={{ fontWeight: 550 }}>{e.source_name}</span>
                <span className="faint small">{kindLabel(e.source_kind)} · weight {e.authority}</span>
              </span>
              <span className="chip static">{e.kind === "planned" ? "→ " : ""}{value(e.value)}</span>
              <span style={{ width: 104, display: "flex", justifyContent: "flex-end" }}><Badge tone={s.tone}>{s.label}</Badge></span>
              <Tip content={when(e.recorded_at)}><span className="faint small num" style={{ width: 72, textAlign: "right" }}>{short(e.recorded_at)}</span></Tip>
              {expanded ? <ChevronDown size={15} color="var(--text-3)" /> : <ChevronRight size={15} color="var(--text-3)" />}
            </button>
            {expanded && (
              <div className="evidence-more">
                {e.text && <div className="quote-block">“{e.text}”</div>}
                <dl className="facts-dl">
                  {e.true_from && <><dt>{e.kind === "planned" ? "Planned for" : "True from"}</dt><dd>{when(e.true_from)}{e.exact === false ? " (first seen)" : ""}</dd></>}
                  <dt>Arrived</dt><dd>{when(e.recorded_at)}{later ? " · after the selected moment" : ""}</dd>
                  {e.reason && <><dt>Note</dt><dd>{e.reason}</dd></>}
                  <dt>Id</dt><dd className="mono">{e.observation}</dd>
                </dl>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------- decisions */
export function DecisionList({ decisions }: { decisions: Decision[] }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!decisions.length) return <Empty icon={<ListTree size={18} />} title="No decisions" />;
  return (
    <div className="timeline">
      {decisions.map((d) => {
        const a = ACTION[d.action] ?? { label: d.action, tone: "mute" as Tone };
        const expanded = open === d.seq;
        return (
          <div key={d.seq} className="timeline-item">
            <span className={`tl-node ${a.tone}`}><span className="tl-dot" /></span>
            <div style={{ minWidth: 0 }}>
              <button className="decision-head" onClick={() => setOpen(expanded ? null : d.seq)} aria-expanded={expanded}>
                <Badge tone={a.tone}>{a.label}</Badge>
                <span className="truncate grow">{summary(d.reason)}</span>
                <span className="faint small num" style={{ whiteSpace: "nowrap" }}>{d.source ?? ""} · {short(d.at)}</span>
              </button>
              {expanded && (
                <div className="reason">
                  <p style={{ margin: 0 }}>{d.reason}</p>
                  {d.effects.length > 0 && (
                    <ul className="effects">{d.effects.map((fx, i) => <li key={i}>{fx}</li>)}</ul>
                  )}
                  <div className="faint small mono" style={{ marginTop: 6 }}>{d.rule} · {d.observation}</div>
                </div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
