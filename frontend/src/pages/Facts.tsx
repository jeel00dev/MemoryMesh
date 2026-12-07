// Facts: one fact at a time, laid out like an issue page (Linear, GitHub).
//   Left:   every fact, grouped by kind of subject, with filters; large groups fold so thousands stay usable.
//   Middle: the answer and how sure it is; the value over time with both clocks; then the history, a connected
//           timeline of every decision with the evidence behind it (routine confirmations fold into one line).
//   Right:  properties: status, since, sources, the attribute's rules, what it is worked out from and feeds.
// Selection is a filled surface, never a coloured bar down one side.
import {
  ArrowRight,
  ArrowRightLeft, Check, ChevronRight, CircleHelp, Code2, CornerDownRight, Hourglass, Layers, ListTree, Network,
  Clock3, Pause, PencilLine, Play, Plus, RotateCcw, Scale, Search, Undo2, X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, contextParam, type Answer, type Catalog, type CatalogFact, type Decision, type Exhibit, type FactRef, type History } from "../api";
import { every, FreshnessRing } from "../components/Freshness";
import { beliefAt, TimeChart, toneOf } from "../components/TimeChart";
import {
  ACTION, attr, ctx, dayOf, dayStart, factId, iso, ms, num, sameFact, short, STATUS, summary, timeOf, typeLabel, typeRank, value, when,
  type Tone,
} from "../lib/format";
import { useMesh } from "../lib/mesh";
import { kindLabel, prettyKinds, SourceIcon } from "../ui/brand";
import { Badge, Button, Empty, FullText, Reveal, Segmented, Tip, useRovingRows, useToast } from "../ui/kit";
import { attentionOf, Loading } from "./Overview";

const refOf = (entity: string, f: { attribute: string; context: Record<string, string>; member?: string }): FactRef =>
  ({ entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) });

type Filter = { kind: "all" | "attention" | "disputed" | "derived" | "type"; type?: string };
const parseFilter = (f: string | null): Filter =>
  !f ? { kind: "all" } : f.startsWith("type:") ? { kind: "type", type: f.slice(5) }
    : (["attention", "disputed", "derived"].includes(f) ? { kind: f as Filter["kind"] } : { kind: "all" });

export function FactsPage() {
  const { catalog, route, openFact } = useMesh();
  const filter = parseFilter(route.filter);
  const attention = useMemo(() => (catalog ? attentionOf(catalog) : []), [catalog]);
  const first = useMemo(() => {
    if (!catalog) return null;
    if (filter.kind === "attention") return attention.find((a) => a.fact)?.fact ?? null;
    const subjects = [...catalog.subjects].sort((a, b) => typeRank(a.type) - typeRank(b.type) || byName(a.name, b.name));
    const pool = filter.kind === "type" ? subjects.filter((s) => s.type === filter.type) : subjects;
    const order = attributeOrder(catalog);
    for (const s of pool) {
      const f = [...s.facts].sort(order).find((x) => (filter.kind === "disputed" ? x.status === "disputed" : filter.kind === "derived" ? x.derived : !x.derived));
      if (f) return refOf(s.entity, f);
    }
    return null;
  }, [catalog, attention, filter.kind, filter.type]);
  const fact = route.fact ?? first;
  if (!catalog) return <Loading />;
  if (!fact) return <div className="card"><Empty icon={<ListTree size={18} />} title="No facts yet">Remember something, or load a demo.</Empty></div>;
  return (
    <div className="facts">
      <Navigator catalog={catalog} selected={fact} initial={filter} attention={attention} onSelect={(f) => openFact(f)} />
      <FactDetail key={factId(fact)} fact={fact} />
    </div>
  );
}

/** Names in reading order: "Bug 2" before "Bug 10", case ignored. */
const byName = (a: string, b: string) => a.localeCompare(b, "en", { numeric: true, sensitivity: "base" });

/** Facts in the order the domain pack lists its attributes (its author's order of importance), conclusions last. */
function attributeOrder(catalog: Catalog) {
  const rank = new Map(catalog.attributes.map((a, i) => [a.name, i]));
  return (a: CatalogFact, b: CatalogFact) => Number(a.derived) - Number(b.derived) || (rank.get(a.attribute) ?? 99) - (rank.get(b.attribute) ?? 99)
    || byName(ctx(a.context), ctx(b.context)) || byName(a.member ?? "", b.member ?? "");
}

/* ------------------------------------------------------------- navigator */
const BIG_GROUP = 24; // subjects in a group above this fold into one row each
const SEARCH_CAP = 400;

function Navigator({ catalog, selected, initial, attention, onSelect }: {
  catalog: Catalog; selected: FactRef; initial: Filter; attention: ReturnType<typeof attentionOf>; onSelect: (f: FactRef) => void;
}) {
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<Filter>(initial);
  useEffect(() => setFilter(initial), [initial.kind, initial.type]);
  const many = useMemo(() => new Set(catalog.attributes.filter((a) => a.cardinality === "many").map((a) => a.name)), [catalog]);
  const flagged = useMemo(() => new Set(attention.filter((a) => a.fact).map((a) => factId(a.fact!))), [attention]);
  const counts = useMemo(() => {
    const all = catalog.subjects.flatMap((s) => s.facts);
    return { attention: attention.length, disputed: all.filter((f) => f.status === "disputed").length, derived: all.filter((f) => f.derived).length };
  }, [catalog, attention]);

  // Facts that pass the filter and the search, grouped by kind of subject, then by subject.
  const groups = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const keep = (s: Catalog["subjects"][number], f: CatalogFact) => {
      if (filter.kind === "type" && s.type !== filter.type) return false;
      if (filter.kind === "attention" && !flagged.has(factId(refOf(s.entity, f)))) return false;
      if (filter.kind === "disputed" && f.status !== "disputed") return false;
      if (filter.kind === "derived" && !f.derived) return false;
      return words.every((w) => `${s.entity} ${s.name} ${attr(f.attribute)} ${ctx(f.context)} ${f.member ?? ""} ${value(f.value)}`.toLowerCase().includes(w));
    };
    const order = attributeOrder(catalog);
    const byType = new Map<string, { entity: string; name: string; facts: CatalogFact[] }[]>();
    for (const s of [...catalog.subjects].sort((a, b) => byName(a.name, b.name))) {
      const facts = s.facts.filter((f) => keep(s, f)).sort(order);
      if (facts.length) byType.set(s.type ?? "", [...(byType.get(s.type ?? "") ?? []), { entity: s.entity, name: s.name, facts }]);
    }
    return [...byType.entries()].sort((a, b) => typeRank(a[0]) - typeRank(b[0]));
  }, [catalog, q, filter, flagged]);
  const total = groups.reduce((n, [, subjects]) => n + subjects.reduce((m, s) => m + s.facts.length, 0), 0);
  const narrowed = q.trim() !== "" || filter.kind !== "all";
  const selectedType = catalog.subjects.find((s) => s.entity === selected.entity)?.type ?? "";

  const [open, setOpen] = useState<Set<string>>(() => new Set([`t:${selectedType}`, `s:${selected.entity}`]));
  useEffect(() => { setOpen((o) => new Set([...o, `t:${selectedType}`, `s:${selected.entity}`])); }, [selectedType, selected.entity]);
  const toggle = (id: string) => setOpen((o) => { const n = new Set(o); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  const current = useRef<HTMLButtonElement>(null);
  const { ref: scroller, onKeyDown: onRowKey } = useRovingRows<HTMLDivElement>("button");
  useEffect(() => {
    const item = current.current, box = scroller.current;
    if (item && box) box.scrollTop = item.offsetTop - box.offsetTop - box.clientHeight / 2 + item.clientHeight / 2;
  }, []);

  let budget = SEARCH_CAP;
  const factRow = (s: { entity: string }, f: CatalogFact) => {
    const ref = refOf(s.entity, f);
    const on = sameFact(ref, selected);
    const label = many.has(f.attribute) ? `${attr(f.attribute)}: ${f.member}` : attr(f.attribute);
    const shown = f.status === "unknown" ? (f.pending ?? "—")
      : many.has(f.attribute) ? (f.value ? "present" : "removed")
      : f.status === "disputed" ? f.alternatives.map(value).join(" / ") : value(f.value);
    budget -= 1;
    return (
      <button key={factId(ref)} ref={on ? current : undefined} className="fact-item" aria-current={on ? "true" : undefined} onClick={() => onSelect(ref)}>
        {f.derived && <CornerDownRight size={13} className="fact-derived" />}
        <span className="truncate" title={label}>{label}</span>
        {Object.keys(f.context).length > 0 && <span className="fact-ctx truncate">{ctx(f.context)}</span>}
        <span className={`value${f.status === "disputed" ? " bad" : f.status === "unknown" ? " none" : ""}${f.derived && f.value === true ? " warn" : ""}`}>
          {f.stale && <Clock3 size={12} className="stale-mark" aria-label="Stale" />}{shown}
        </span>
      </button>
    );
  };

  const chip = (kind: Filter["kind"], label: string, n?: number) => (
    <button className={`filter-chip${filter.kind === kind ? " on" : ""}`} onClick={() => setFilter({ kind: filter.kind === kind ? "all" : kind })}>
      {label}{n !== undefined && <span className="num">{num(n)}</span>}
    </button>
  );

  return (
    <aside className="card navigator">
      <div className="nav-top">
        <div className="search">
          <Search size={15} />
          <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Filter ${num(catalog.subjects.reduce((n, s) => n + s.facts.length, 0))} facts`} aria-label="Filter facts" />
          {q && <button className="search-clear" onClick={() => setQ("")} aria-label="Clear"><X size={14} /></button>}
        </div>
        <div className="filter-chips">
          {chip("all", "All")}
          {counts.attention > 0 && chip("attention", "Attention", counts.attention)}
          {counts.disputed > 0 && chip("disputed", "Disputed", counts.disputed)}
          {counts.derived > 0 && chip("derived", "By rules", counts.derived)}
          {filter.kind === "type" && <button className="filter-chip on" onClick={() => setFilter({ kind: "all" })}>{typeLabel(filter.type)}<X size={12} /></button>}
        </div>
      </div>
      <div className="nav-scroll" ref={scroller} onKeyDown={onRowKey} role="group" aria-label="Facts by subject: the arrow keys move between rows">
        {total === 0 && <div className="empty small">No fact matches.</div>}
        {groups.map(([type, subjects]) => {
          const tid = `t:${type}`;
          const grouped = groups.length > 1 || type !== "";
          const typeOpen = !grouped || narrowed || open.has(tid);
          const facts = subjects.reduce((n, s) => n + s.facts.length, 0);
          const fold = subjects.length > BIG_GROUP && !narrowed;
          return (
            <section key={tid} className="nav-group">
              {grouped && (
                <button className="nav-type" onClick={() => toggle(tid)} aria-expanded={typeOpen}>
                  <ChevronRight size={14} className={`chev${typeOpen ? " open" : ""}`} />
                  <span>{typeLabel(type)}</span>
                  <span className="nav-count num">{num(subjects.length)} · {num(facts)}</span>
                </button>
              )}
              {typeOpen && subjects.map((s) => {
                if (budget <= 0) return null;
                const sid = `s:${s.entity}`;
                const subjectOpen = !fold || open.has(sid);
                const worst = s.facts.some((f) => f.status === "disputed") ? "bad" : s.facts.some((f) => flagged.has(factId(refOf(s.entity, f)))) ? "warn" : "";
                return (
                  <div key={sid} className={`nav-subject${fold ? " folded" : ""}`}>
                    {fold ? (
                      <button className="subject-row" onClick={() => toggle(sid)} aria-expanded={subjectOpen}>
                        <ChevronRight size={13} className={`chev${subjectOpen ? " open" : ""}`} />
                        <span className="truncate">{s.name}</span>
                        {worst && <span className={`dot ${worst}`} />}
                        <span className="nav-count num">{s.facts.length}</span>
                      </button>
                    ) : <div className="subject-name truncate">{s.name}</div>}
                    {subjectOpen && s.facts.map((f) => (budget > 0 ? factRow(s, f) : null))}
                  </div>
                );
              })}
            </section>
          );
        })}
        {budget <= 0 && <div className="empty small">Showing the first {SEARCH_CAP}. Type more to narrow it down.</div>}
      </div>
    </aside>
  );
}

/* ----------------------------------------------------------------- story */
// The fact in a few sentences, written by rules from its history: values as chips, sources and dates set off.
function Story({ parts }: { parts: NonNullable<History["story"]>["parts"] }) {
  return (
    <p className="fact-story">
      {parts.map((p, i) => p.v !== undefined ? <span key={i} className="story-val">{p.v}</span>
        : p.s !== undefined ? <b key={i} className="story-src">{p.s}</b>
        : p.d !== undefined ? <span key={i} className="story-date">{p.d}</span>
        : <span key={i}>{p.t}</span>)}
    </p>
  );
}

/* ---------------------------------------------------------------- detail */
function FactDetail({ fact }: { fact: FactRef }) {
  const { route, setTimes, version, catalog, setRemember, openGraph, setSettle, asOf } = useMesh();
  const memory = route.memory!;
  const toast = useToast();
  const [history, setHistory] = useState<History | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [trail, setTrail] = useState<Decision[]>([]);
  const [tab, setTab] = useState("history");
  const [picked, setPicked] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    let live = true;
    api.history(memory, fact).then((h) => { if (live) { setHistory(h); setError(null); } })
      .catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [memory, fact, version]);

  // time travel: both clocks start at the moment shown (never past the memory's latest evidence)
  const latest = Math.min(ms(history?.clock ?? catalog?.clock ?? null) || Date.now(), asOf ?? Infinity);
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
  if (!history || !catalog) return <div className="fact-detail"><div className="card skeleton" style={{ height: 420 }} /></div>;

  const reading = beliefAt(history.beliefs, t, k);
  const status: "accepted" | "disputed" | "unknown" = reading ? reading.status : "unknown";
  const hero = !reading ? "No answer" : reading.status === "disputed" ? reading.alternatives.map(value).join(" or ") : value(reading.value);
  const subject = catalog.subjects.find((s) => s.entity === fact.entity);
  // As it stands now (whatever the playhead shows): open to settling when disputed or only weakly reported.
  const now = subject?.facts.find((f) => f.attribute === fact.attribute && ctx(f.context) === ctx(fact.context) && (f.member ?? "") === (fact.member ?? ""));
  const open = now?.status === "disputed" ? "disputed" : now?.pending === "unverified" ? "unverified" : null;
  const known = history.evidence.filter((e) => ms(e.recorded_at) <= k);
  const pending = subject?.facts.find((f) => sameFact(refOf(fact.entity, f), fact))?.pending;

  const copyCall = async () => {
    const q = new URLSearchParams({ entity: fact.entity, attribute: fact.attribute, true_at: iso(t) });
    if (Object.keys(fact.context).length) q.set("context", contextParam(fact.context));
    if (fact.member) q.set("member", fact.member);
    if (!atLatest) q.set("known_at", iso(k));
    await navigator.clipboard.writeText(`curl "${window.location.origin}/v1/${memory}/recall?${q.toString().replace(/%3A/g, ":")}"`);
    toast({ tone: "ok", title: "Copied", text: "A curl command for this exact reading." });
  };

  return (
    <>
      <div className="fact-detail">
        <section className="card sheen fact-card" data-tour="fact">
          <div className="fact-head">
            <div className="grow" style={{ minWidth: 0 }}>
              <div className="crumbline">
                <span>{typeLabel(subject?.type, false)}</span><ChevronRight size={13} />
                <button className="crumb-link truncate" onClick={() => openGraph(fact.entity)}>{subject?.name ?? fact.entity}</button>
                {Object.keys(fact.context).length > 0 && <span className="chip static">{ctx(fact.context)}</span>}
              </div>
              {/* a member of a many-valued fact is what the fact is about: its whole name is the title */}
              {fact.member ? <><div className="title-kicker">{attr(fact.attribute)}</div><h2 className="title">{fact.member}</h2></>
                           : <h2 className="title">{attr(fact.attribute)}</h2>}
            </div>
            <div className="row">
              <Tip content="Copy as an API call"><Button icon variant="ghost" onClick={copyCall} aria-label="Copy as an API call"><Code2 size={16} /></Button></Tip>
              <Tip content="Lineage graph"><Button icon variant="ghost" onClick={() => openGraph(fact.entity)} aria-label="Lineage graph"><Network size={16} /></Button></Tip>
              {!history.derived && <Button variant="secondary" onClick={() => setRemember(true)}><Plus size={15} /> Add evidence</Button>}
              {!history.derived && open && (
                <Button variant="primary" onClick={() => setSettle({ kind: "fact", fact, title: `${subject?.name ?? fact.entity} · ${fact.member ?? attr(fact.attribute)}${Object.keys(fact.context).length ? ` · ${ctx(fact.context)}` : ""}` })}>
                  <Scale size={15} /> {open === "disputed" ? "Settle" : "Confirm"}
                </Button>
              )}
            </div>
          </div>
          {history.story && history.story.text && <Story key={factId(fact)} parts={history.story.parts} />}
          <div className="reading">
            <div className={`hero num${status === "disputed" ? " dispute" : status === "unknown" ? " unknown" : ""}`}>{hero}</div>
            <div className="stack" style={{ gap: 6 }}>
              <div className="row">
                {status === "accepted" && <Badge tone="accent">Accepted</Badge>}
                {status === "disputed" && <Badge tone="bad">Disputed</Badge>}
                {status === "unknown" && <Badge tone={pending === "unverified" ? "warn" : "mute"}>{pending ? `${pending.charAt(0).toUpperCase()}${pending.slice(1)}` : "No answer"}</Badge>}
                {history.derived && <Badge tone="outline">By a rule</Badge>}
                {status === "accepted" && answer?.stale && (
                  <Tip content={`Not confirmed since ${short(answer.confirmed ?? answer.stale)}; expected ${every(answer.confirm_every ?? "").words}`}>
                    <span><Badge tone="warn">Stale</Badge></span>
                  </Tip>
                )}
                {status === "accepted" && answer?.strength && <span className="muted small">{strengthLabel(answer.strength, answer.independent_sources)}</span>}
                {status === "disputed" && answer && <span className="muted small">{disagreeing(answer)} sources disagree</span>}
              </div>
              <div className="muted small">
                {reading ? <>{reading.exact === false ? "Seen since " : "Since "}{when(reading.from)}{reading.to ? ` · until ${when(reading.to)}` : ""}</>
                  : pending === "unverified" ? "Evidence arrived, but none strong enough to establish a value."
                  : pending === "hypothetical" ? "Only an assessment so far; it changes nothing until something confirms it."
                  : pending === "plan" ? "Only a plan so far." : "Nothing recorded for this moment."}
              </div>
            </div>
          </div>
          <Properties fact={fact} history={history} answer={answer} catalog={catalog} compact />
        </section>

        <section className="card">
          <div className="clock-bar">
            <Tip content="The moment you're asking about. Drag the blue line.">
              <div className="clock-chip"><span className="swatch-line" />True at <b className="num">{when(t)}</b></div>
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
                       onPick={(claim) => { setTab(history.derived ? "history" : "evidence"); setPicked(claim); }} />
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
        </section>

        <section className="card">
          {/* tabs as a row of buttons with the sliding pill (the same control as everywhere else); arrow keys move between them */}
          <div className="tabs-bar">
            <Segmented label="Details" className="tabs">
              <button type="button" role="tab" className="tab" id="tab-history" aria-controls="panel-history" aria-selected={tab === "history"}
                      onClick={() => setTab("history")}>History <span className="count">{history.decisions.length}</span></button>
              {!history.derived && (
                <button type="button" role="tab" className="tab" id="tab-evidence" aria-controls="panel-evidence" aria-selected={tab === "evidence"}
                        onClick={() => setTab("evidence")}>
                  Evidence <span className="count">{atLatest ? history.evidence.length : `${known.length} of ${history.evidence.length}`}</span>
                </button>
              )}
              {trail.length > 0 && (
                <button type="button" role="tab" className="tab" id="tab-why" aria-controls="panel-why" aria-selected={tab === "why"}
                        onClick={() => setTab("why")}>Why this answer <span className="count">{trail.length}</span></button>
              )}
            </Segmented>
          </div>
          <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
            {tab === "history" && <HistoryTimeline decisions={history.decisions} evidence={history.evidence} k={k} many={!!fact.member} />}
            {tab === "evidence" && !history.derived && <EvidenceList evidence={history.evidence} k={k} picked={picked} />}
            {tab === "why" && <HistoryTimeline decisions={trail} evidence={history.evidence} k={k} many={!!fact.member} />}
          </div>
        </section>
      </div>
      <aside className="fact-side"><Properties fact={fact} history={history} answer={answer} catalog={catalog} /></aside>
    </>
  );
}

const disagreeing = (a: Answer) => new Set(a.alternatives.flatMap((x) => x.evidence.map((e) => e.source))).size;

function strengthLabel(strength: string, sources: number | null) {
  const n = sources ?? 0;
  const s = strength.replace(/_/g, " ");
  return n > 0 ? `${s.charAt(0).toUpperCase()}${s.slice(1)} · ${n} independent source${n === 1 ? "" : "s"}` : s;
}

/* ------------------------------------------------------------ properties */
function Properties({ fact, history, answer, catalog, compact }: { fact: FactRef; history: History; answer: Answer | null; catalog: Catalog; compact?: boolean }) {
  const { openFact, openGraph } = useMesh();
  const spec = catalog.attributes.find((a) => a.name === fact.attribute);
  const subject = catalog.subjects.find((s) => s.entity === fact.entity);
  const changes = history.decisions.filter((d) => ["record", "replace", "modify"].includes(d.action));
  const last = changes.at(-1);
  const sources = new Set(history.evidence.map((e) => e.source));
  const support = history.evidence.filter((e) => e.status === "accepted" || e.status === "corroborating").length;
  // conclusions this fact feeds: derived attributes whose premise it is, on the same subject and context
  const feeds = (subject?.facts ?? []).filter((f) => f.derived && catalog.attributes.find((a) => a.name === f.attribute)?.derived_from.includes(fact.attribute)
                                                && ctx(f.context) === ctx(fact.context));
  // label, value, and a detail: after a dot in the panel, on a line of its own in the compact strip
  const rows: [string, ReactNode, ReactNode?][] = [
    ["Evidence", num(history.evidence.length), history.evidence.length > 0 ? `${num(support)} support` : null],
    ["Sources", num(sources.size), answer?.independent_sources ? `${answer.independent_sources} independent` : null],
    ["Decisions", num(history.decisions.length), `${num(changes.length)} changed it`],
    ["Last change", last ? <Tip content={when(last.at)}><span>{short(last.at)}</span></Tip> : "—", last?.source ?? null],
    ...(answer?.confirm_every ? [["Confirmed", (
      <span className="fresh-row">
        <FreshnessRing confirmed={answer.confirmed} window={answer.confirm_every} at={Date.parse(answer.true_at)} />
        <span className="fresh-text">
          <span>{answer.confirmed ? new Date(answer.confirmed).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }) : "not yet"}</span>
          <span className="faint">{every(answer.confirm_every).words}</span>
        </span>
      </span>
    )] as [string, ReactNode]] : []),
  ];
  if (compact) {
    return (
      <div className="props-strip">
        {rows.map(([k, v, more]) => <div key={k}><span>{k}</span><b>{v}</b>{more && <span className="faint">{more}</span>}</div>)}
      </div>
    );
  }
  return (
    <div className="card props">
      <div className="props-head">Properties</div>
      <dl className="props-list">
        {rows.map(([k, v, more]) => <div key={k}><dt>{k}</dt><dd>{v}{more && <span className="faint"> · {more}</span>}</dd></div>)}
        <div><dt>Subject</dt><dd><button className="crumb-link" onClick={() => openGraph(fact.entity)}>{subject?.name ?? fact.entity}</button><span className="faint"> · {typeLabel(subject?.type, false)}</span></dd></div>
        {spec && !spec.derived && (
          <div><dt>Rules</dt><dd className="rules">
            <span>counts from weight <b>{spec.thresholds.counts}</b></span>
            <span>sets a first value at <b>{spec.thresholds.first_value}</b></span>
            <span>changes it at <b>{spec.thresholds.change}</b></span>
          </dd></div>
        )}
        {spec?.required_context && spec.required_context.length > 0 && <div><dt>Needs</dt><dd>{spec.required_context.join(", ")}</dd></div>}
      </dl>
      {history.derived && history.derived_from.length > 0 && (
        <div className="props-links">
          <div className="props-sub">Worked out from</div>
          {history.derived_from.map((p) => (
            <button key={factId(p)} className="link-row" onClick={() => openFact(p)}><CornerDownRight size={13} />{attr(p.attribute)}<ChevronRight size={13} /></button>
          ))}
        </div>
      )}
      {feeds.length > 0 && (
        <div className="props-links">
          <div className="props-sub">Feeds</div>
          {feeds.map((f) => (
            <button key={f.attribute} className="link-row" onClick={() => openFact(refOf(fact.entity, f))}>
              {attr(f.attribute)}<span className={`link-val${f.value === true ? " warn" : ""}`}>{value(f.value)}</span><ChevronRight size={13} />
            </button>
          ))}
        </div>
      )}
      {spec?.description && <p className="props-note">{spec.description}</p>}
    </div>
  );
}

/* --------------------------------------------------------------- history */
const ACTION_ICON: Record<string, typeof Check> = {
  record: Plus, replace: ArrowRightLeft, modify: PencilLine, corroborate: Check, coexist: Layers, reject: X, defer: Hourglass,
};
type Step = { d: Decision; e?: Exhibit; before?: unknown; after?: unknown };
type Entry = { kind: "step"; step: Step } | { kind: "group"; steps: Step[] };

/** Decisions in time order, each with its evidence and what the value was before and after. */
function steps(decisions: Decision[], evidence: Exhibit[]): Step[] {
  const byClaim = new Map(evidence.map((e) => [e.claim, e]));
  let current: unknown = undefined;
  return [...decisions].sort((a, b) => a.seq - b.seq).map((d) => {
    const e = d.claim ? byClaim.get(d.claim) : undefined;
    const before = current;
    if (e && ["record", "replace", "modify"].includes(d.action) && e.status !== "plan") current = e.value;
    return { d, e, before, after: current };
  });
}

/** Days, newest first; three or more confirmations in a row fold into one line. */
function entries(list: Step[]): [number, Entry[]][] {
  const days = new Map<number, Step[]>();
  for (const s of [...list].reverse()) days.set(dayStart(ms(s.d.at)), [...(days.get(dayStart(ms(s.d.at))) ?? []), s]);
  return [...days.entries()].map(([day, items]) => {
    const out: Entry[] = [];
    for (const s of items) {
      const prev = out.at(-1);
      if (s.d.action === "corroborate" && prev) {
        if (prev.kind === "group") { prev.steps.push(s); continue; }
        if (prev.kind === "step" && prev.step.d.action === "corroborate") { out[out.length - 1] = { kind: "group", steps: [prev.step, s] }; continue; }
      }
      out.push({ kind: "step", step: s });
    }
    // a pair of confirmations reads fine on its own
    return [day, out.flatMap((x): Entry[] => (x.kind === "group" && x.steps.length < 3 ? x.steps.map((step) => ({ kind: "step", step })) : [x]))];
  });
}

function HistoryTimeline({ decisions, evidence, k, many = false }: { decisions: Decision[]; evidence: Exhibit[]; k: number; many?: boolean }) {
  const list = useMemo(() => entries(steps(decisions, evidence)), [decisions, evidence]);
  if (!decisions.length) return <Empty icon={<ListTree size={18} />} title="No decisions" />;
  return (
    <div className="history" role="list">
      {list.map(([day, items]) => (
        <section key={day} className="history-day">
          <div className="history-date"><div className="history-date-bar"><span>{dayOf(day)}</span></div></div>
          {items.map((item) => item.kind === "step"
            ? <StepItem key={item.step.d.seq} step={item.step} later={ms(item.step.d.at) > k} many={many} />
            : <GroupItem key={item.steps[0].d.seq} steps={item.steps} k={k} many={many} />)}
        </section>
      ))}
    </div>
  );
}

function headline(s: Step, many: boolean): ReactNode {
  const show = (x: unknown) => (many ? (x === false ? "removed" : "present") : value(x));
  const v = s.e ? show(s.e.value) : s.d.value !== undefined ? show(s.d.value) : null;
  switch (s.d.action) {
    case "record": return <>Recorded {v && <span className="val">{v}</span>}</>;
    case "replace": return <>Changed {s.before !== undefined && <><span className="val old">{show(s.before)}</span><ArrowRight size={13} strokeWidth={2.2} className="arrow" aria-label="to" /></>}{v && <span className="val">{v}</span>}</>;
    case "modify": return <>Corrected {s.before !== undefined && s.before !== s.e?.value && <><span className="val old">{show(s.before)}</span><ArrowRight size={13} strokeWidth={2.2} className="arrow" aria-label="to" /></>}{v && <span className="val">{v}</span>}</>;
    case "corroborate": return <>Confirmed {v && <span className="val">{v}</span>}</>;
    case "coexist": return <>{s.e?.status === "plan" ? "Plan noted" : s.e?.status === "hypothetical" ? "Assessment noted" : "Kept alongside"} {v && <span className="val">{v}</span>}</>;
    case "reject": return <>Rejected {v && <span className="val struck">{v}</span>}</>;
    case "defer": return <>{s.d.rule === "D-DEFER-SCOPE" ? "Question" : s.d.rule === "D-DEFER-DISPUTE" ? "Dispute" : "Set aside"} {v && <span className="val">{v}</span>}</>;
    default: return ACTION[s.d.action]?.label ?? s.d.action;
  }
}

function StepItem({ step, later, many }: { step: Step; later: boolean; many: boolean }) {
  const [open, setOpen] = useState(false);
  const { route, bump } = useMesh();
  const toast = useToast();
  const { d, e } = step;
  // your own evidence can be withdrawn: the engine retracts it, and what it settled is open again
  const yours = d.source_kind === "curator" && !!e && e.observation === d.observation && !["retracted", "superseded"].includes(e.status);
  const withdraw = () => api.remember(route.memory!, { source: "you", retracts: d.observation, text: "Withdrawn in the interface." })
    .then(() => { toast.dismiss(d.observation); toast({ tone: "info", title: "Withdrawn", text: "Your check no longer counts; the history keeps it" }); bump(); })
    .catch((err: Error) => toast({ tone: "bad", title: "Could not withdraw", text: err.message }));
  const a = ACTION[d.action] ?? { label: d.action, tone: "mute" as Tone };
  const Icon = d.rule === "D-DEFER-SCOPE" ? CircleHelp : ACTION_ICON[d.action] ?? Check;
  const quote = e?.text ?? d.text;
  return (
    <div className={`hx${later ? " later" : ""}${["replace", "modify"].includes(d.action) ? " major" : ""}`} role="listitem">
      <span className={`hx-node ${a.tone}`}><Icon size={13} strokeWidth={2} /></span>
      <div className="hx-body">
        <div className="hx-head">
          <span className="hx-title">{headline(step, many)}</span>
          <Tip content={when(d.at)}><span className="hx-time num">{timeOf(ms(d.at))}</span></Tip>
        </div>
        {/* who said it, once: the source, its kind when that adds anything, its weight, and what became of it */}
        <div className="hx-source">
          <SourceIcon kind={d.source_kind} size={13} />
          <span className="hx-source-name">{d.source ?? e?.source_name ?? ""}</span>
          {e && kindLabel(e.source_kind) !== (d.source ?? e.source_name) && <span className="faint">· {kindLabel(e.source_kind)}</span>}
          {e && <span className="faint">· weight {e.authority}</span>}
          {e && STATUS[e.status] && <span className={`hx-status ${STATUS[e.status].tone}`}>{STATUS[e.status].label}</span>}
          {yours && <button className="link-btn hx-withdraw" onClick={withdraw}><Undo2 size={12} /> Withdraw</button>}
        </div>
        {e?.true_from && (e.true_to || ms(e.recorded_at) - ms(e.true_from) > 86400000) && (
          <div className="hx-window">
            {e.true_to ? <>true {when(e.true_from)} → {when(e.true_to)}</> : <>true from {when(e.true_from)}</>}
            {ms(e.recorded_at) - ms(e.true_from) > 86400000 && (e.source_kind === "curator"
              ? <span className="faint"> · dated back to when the conflict began</span>
              : <span className="hx-late">arrived {Math.round((ms(e.recorded_at) - ms(e.true_from)) / 86400000)} day{Math.round((ms(e.recorded_at) - ms(e.true_from)) / 86400000) === 1 ? "" : "s"} later: the past was revised</span>
            )}
          </div>
        )}
        {quote && <FullText text={quote} />}
        <button className="hx-why" onClick={() => setOpen(!open)} aria-expanded={open}>
          <ChevronRight size={13} className={`chev${open ? " open" : ""}`} />
          <span className="hx-why-label">Why</span><span className="hx-why-text">{prettyKinds(summary(d.reason))}</span>
        </button>
        <Reveal open={open}>
          <div className="hx-more">
            <p>{prettyKinds(d.reason)}</p>
            {d.effects.length > 0 && <ul className="effects">{d.effects.map((fx, i) => <li key={i}>{prettyKinds(fx)}</li>)}</ul>}
            <div className="hx-ids">
              <span className="hx-id"><span>Rule</span>{d.rule}</span>
              <span className="hx-id"><span>Evidence</span>{d.observation}</span>
            </div>
          </div>
        </Reveal>
      </div>
    </div>
  );
}

function GroupItem({ steps: list, k, many }: { steps: Step[]; k: number; many: boolean }) {
  const [open, setOpen] = useState(false);
  const names = [...new Set(list.map((s) => s.d.source ?? s.e?.source_name ?? ""))];
  const v = list[0].e ? (many ? (list[0].e.value === false ? "removed" : "present") : value(list[0].e.value)) : "";
  if (open) return <>{list.map((s) => <StepItem key={s.d.seq} step={s} later={ms(s.d.at) > k} many={many} />)}</>;
  return (
    <div className="hx folded" role="listitem">
      <span className="hx-node ok"><Check size={13} strokeWidth={2} /></span>
      <button className="hx-body hx-fold" onClick={() => setOpen(true)}>
        <span className="hx-title">Confirmed {list.length} times {v && <span className="val">{v}</span>}</span>
        <span className="hx-source">{names.slice(0, 3).join(", ")}{names.length > 3 ? ` and ${names.length - 3} more` : ""} · {timeOf(ms(list.at(-1)!.d.at))}–{timeOf(ms(list[0].d.at))} · show all</span>
      </button>
    </div>
  );
}

/* -------------------------------------------------------------- evidence */
function EvidenceList({ evidence, k, picked }: { evidence: Exhibit[]; k: number; picked: string | null }) {
  const [open, setOpen] = useState<string | null>(picked);
  useEffect(() => { if (picked) setOpen(picked); }, [picked]);
  const rows = [...evidence].sort((a, b) => ms(b.recorded_at) - ms(a.recorded_at));
  if (!rows.length) return <Empty icon={<ListTree size={18} />} title="No evidence" />;
  return (
    <div className="evidence">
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
              <span className="chip static">{e.kind === "planned" && <ArrowRight size={12} strokeWidth={2.4} className="chip-arrow" aria-label="planned:" />}{value(e.value)}</span>
              <span className="evidence-status"><Badge tone={s.tone}>{s.label}</Badge></span>
              <Tip content={when(e.recorded_at)}><span className="faint small num evidence-time">{short(e.recorded_at)}</span></Tip>
              <ChevronRight size={15} color="var(--text-3)" className={`chev${expanded ? " open" : ""}`} />
            </button>
            <Reveal open={expanded}>
              <div className="evidence-more">
                {e.text && <FullText text={e.text} />}
                <dl className="facts-dl">
                  {e.true_from && <><dt>{e.kind === "planned" ? "Planned for" : "True from"}</dt><dd>{when(e.true_from)}{e.exact === false ? " (first seen)" : ""}</dd></>}
                  <dt>Arrived</dt><dd>{when(e.recorded_at)}{later ? " · after the selected moment" : ""}</dd>
                  {e.reason && <><dt>Note</dt><dd>{e.reason}</dd></>}
                  <dt>Id</dt><dd className="mono">{e.observation}</dd>
                </dl>
              </div>
            </Reveal>
          </div>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------- decisions */
/** A plain list of decisions (used where there is no fact history to join them with). */
export function DecisionList({ decisions }: { decisions: Decision[] }) {
  return <HistoryTimeline decisions={decisions} evidence={[]} k={Infinity} />;
}
