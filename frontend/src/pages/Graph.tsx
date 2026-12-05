// The memory graph, at two levels.
//   Whole memory: sources → subjects; an edge per source and subject, as thick as its claims, coloured by
//   what became of them. Click a subject to open its lineage.
//   One subject:  sources → evidence (oldest first) → facts → conclusions, with copies, amendments and
//   withdrawals drawn between pieces of evidence.
// Hover or focus a node to trace everything it feeds and everything it rests on; click to see its details.
import { ArrowUpRight, ChevronDown, CornerDownRight, Flag, Network, TriangleAlert } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, type Catalog, type Lineage, type LineageFact, type MemoryGraph } from "../api";
import { attr, ctx, short, stamp, STATUS, value, when, type Tone } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { kindLabel, SourceIcon } from "../ui/brand";
import { Badge, Button, Empty } from "../ui/kit";
import { Loading } from "./Overview";

/* ----------------------------------------------------------------- model */
type EdgeTone = "support" | "dispute" | "other" | "plan" | "attention" | "said" | "derive" | "link";
type NodeSpec = { id: string; label: string; content: ReactNode };
type EdgeSpec = { from: string; to: string; tone: EdgeTone; width?: number; label?: string; arc?: boolean };
type Spec = {
  columns: { title: string; width: number; nodes: NodeSpec[]; lane?: number }[];
  edges: EdgeSpec[];
  /** Trace whole chains (lineage) or only neighbours (whole memory). */
  transitive: boolean;
  /** Quieter supporting edges until something is traced: for dense overviews. */
  calm?: boolean;
  nodeH?: number;
  gap?: number;
};

const toneOfStatus = (status: string): EdgeTone =>
  status === "accepted" || status === "corroborating" ? "support" : status === "disputed" ? "dispute"
    : status === "plan" ? "plan" : status === "needs_scope" ? "attention" : "other";

function linkTone(statuses: Record<string, number>): EdgeTone {
  const tones = new Set(Object.keys(statuses).map(toneOfStatus));
  for (const t of ["dispute", "attention", "support", "plan"] as EdgeTone[]) if (tones.has(t)) return t;
  return "other";
}

const LINK_WORD: Record<string, string> = { quotes: "copies", amends: "amends", retracts: "withdraws" };

/** Everything a node feeds and everything it rests on (or just its neighbours). */
function related(edges: EdgeSpec[], id: string, transitive: boolean): Set<string> {
  const out = new Set([id]);
  for (const dir of ["down", "up"] as const) {
    const queue = [id];
    const seen = new Set([id]);
    while (queue.length) {
      const cur = queue.shift()!;
      for (const e of edges) {
        const next = dir === "down" ? (e.from === cur ? e.to : null) : (e.to === cur ? e.from : null);
        if (next && !seen.has(next)) {
          seen.add(next);
          out.add(next);
          if (transitive) queue.push(next);
        }
      }
    }
  }
  return out;
}

/* ---------------------------------------------------------------- layout */
const HEAD = 40;
const PAD = 20;

const MIN_GAP = 48;

function place(spec: Spec, width: number) {
  const nodeH = spec.nodeH ?? 58, nodeGap = spec.gap ?? 14;
  const lanes = spec.columns.reduce((n, c) => n + (c.lane ?? 0), 0);
  const gaps = Math.max(1, spec.columns.length - 1);
  const natural = spec.columns.reduce((n, c) => n + c.width, 0);
  // Narrow screens: shrink the nodes (to 78%) before scrolling sideways.
  const scale = Math.min(1, Math.max(0.78, (width - 2 * PAD - lanes - gaps * MIN_GAP) / natural));
  const columns = spec.columns.map((c) => ({ ...c, width: Math.round(c.width * scale) }));
  const total = columns.reduce((n, c) => n + c.width, 0) + lanes;
  const gap = Math.max(MIN_GAP, (width - 2 * PAD - total) / gaps);
  const heightOf = (n: number) => n * nodeH + Math.max(0, n - 1) * nodeGap;
  const tallest = Math.max(nodeH, ...spec.columns.map((c) => heightOf(c.nodes.length)));
  const pos = new Map<string, { x: number; y: number; w: number; column: number }>();
  const heads: { x: number; w: number; title: string; count: number }[] = [];
  let x = PAD;
  columns.forEach((c, column) => {
    if (column > 0) x += c.lane ?? 0;
    let y = HEAD + (tallest - heightOf(c.nodes.length)) / 2;
    for (const n of c.nodes) {
      pos.set(n.id, { x, y, w: c.width, column });
      y += nodeH + nodeGap;
    }
    heads.push({ x, w: c.width, title: c.title, count: c.nodes.length });
    x += c.width + gap;
  });
  return { pos, heads, nodeH, width: Math.max(width, x - gap + PAD), height: HEAD + tallest + PAD };
}

/* ---------------------------------------------------------------- canvas */
function GraphCanvas({ spec, selected, onSelect }: { spec: Spec; selected: string | null; onSelect: (id: string) => void }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(1000);
  const [hover, setHover] = useState<string | null>(null);
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const { pos, heads, nodeH: NODE_H, width: W, height: H } = useMemo(() => place(spec, width), [spec, width]);
  const active = hover ?? selected;
  const lit = useMemo(() => (active ? related(spec.edges, active, spec.transitive) : null), [active, spec]);

  // Spread the edges that meet a node along its side, in the order of their other ends.
  const ports = useMemo(() => {
    const map = new Map<string, number>();
    const side = (key: "from" | "to") => {
      const groups = new Map<string, EdgeSpec[]>();
      for (const e of spec.edges) if (!e.arc) groups.set(e[key], [...(groups.get(e[key]) ?? []), e]);
      for (const [, list] of groups) {
        const other = key === "from" ? "to" : "from";
        list.sort((a, b) => (pos.get(a[other])?.y ?? 0) - (pos.get(b[other])?.y ?? 0));
        const step = Math.min(9, (NODE_H - 22) / Math.max(1, list.length - 1));
        list.forEach((e, i) => map.set(`${key}:${e.from}>${e.to}`, (i - (list.length - 1) / 2) * step));
      }
    };
    side("from");
    side("to");
    return map;
  }, [spec, pos, NODE_H]);

  const arcLevels = useMemo(() => {
    const arcs = spec.edges.filter((e) => e.arc).sort((a, b) =>
      Math.abs((pos.get(a.from)?.y ?? 0) - (pos.get(a.to)?.y ?? 0)) - Math.abs((pos.get(b.from)?.y ?? 0) - (pos.get(b.to)?.y ?? 0)));
    return new Map(arcs.map((e, i) => [`${e.from}>${e.to}`, i]));
  }, [spec, pos]);

  return (
    <div ref={wrap} className="graph-wrap">
      <div className={`graph${lit ? " tracing" : ""}${spec.calm ? " calm" : ""}`} style={{ width: W, height: H }}>
        {heads.map((h) => (
          <div key={h.title} className="graph-head" style={{ left: h.x, width: h.w }}>
            {h.title}<span>{h.count}</span>
          </div>
        ))}
        <svg width={W} height={H} className="graph-edges" aria-hidden="true">
          <defs>
            <marker id="mm-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0.5 L7.5,4 L0,7.5 Z" style={{ fill: "var(--text-3)" }} />
            </marker>
          </defs>
          {spec.edges.map((e) => {
            const a = pos.get(e.from), b = pos.get(e.to);
            if (!a || !b) return null;
            const on = !!lit && lit.has(e.from) && lit.has(e.to);
            const cls = `edge ${e.tone}${on ? " on" : ""}`;
            if (e.arc) {
              const up = b.y < a.y;
              const ay = a.y + (up ? 16 : NODE_H - 16), by = b.y + (up ? NODE_H - 16 : 16);
              const bulge = 30 + 14 * (arcLevels.get(`${e.from}>${e.to}`) ?? 0);
              const lx = a.x - bulge * 0.75, ly = (ay + by) / 2;
              return (
                <g key={`${e.from}>${e.to}`} className={cls}>
                  <path d={`M${a.x},${ay} C${a.x - bulge},${ay} ${b.x - bulge},${by} ${b.x - 2},${by}`} markerEnd="url(#mm-arrow)" />
                  {e.label && (
                    <g transform={`translate(${lx}, ${ly})`} className="edge-label">
                      <rect x={-e.label.length * 3.4 - 8} y={-9} width={e.label.length * 6.8 + 16} height={18} rx={9} />
                      <text textAnchor="middle" y={4}>{e.label}</text>
                    </g>
                  )}
                </g>
              );
            }
            const sx = a.x + a.w, sy = a.y + NODE_H / 2 + (ports.get(`from:${e.from}>${e.to}`) ?? 0);
            const tx = b.x, ty = b.y + NODE_H / 2 + (ports.get(`to:${e.from}>${e.to}`) ?? 0);
            const dx = Math.max(28, (tx - sx) / 2);
            return (
              <path key={`${e.from}>${e.to}`} className={cls} style={{ strokeWidth: (e.width ?? 1.5) + (on ? 0.75 : 0) }}
                    d={`M${sx},${sy} C${sx + dx},${sy} ${tx - dx},${ty} ${tx},${ty}`} />
            );
          })}
        </svg>
        {spec.columns.flatMap((c) => c.nodes).map((n) => {
          const p = pos.get(n.id)!;
          const on = !lit || lit.has(n.id);
          return (
            <button key={n.id} className={`gnode${on ? "" : " dim"}${selected === n.id ? " selected" : ""}`}
                    style={{ left: p.x, top: p.y, width: p.w, height: NODE_H }} aria-label={n.label} aria-pressed={selected === n.id}
                    onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)}
                    onFocus={() => setHover(n.id)} onBlur={() => setHover(null)} onClick={() => onSelect(n.id)}>
              {n.content}
            </button>
          );
        })}
      </div>
    </div>
  );
}

const LEGEND: [EdgeTone, string][] = [
  ["support", "Supports"], ["dispute", "Disputes"], ["attention", "Needs context"], ["plan", "Plan"],
  ["other", "Rejected or corrected"], ["derive", "Derived"], ["link", "Copies, amends, withdraws"],
];

function Legend({ tones }: { tones: EdgeTone[] }) {
  const words = Object.fromEntries(LEGEND) as Record<EdgeTone, string>;
  const shown = LEGEND.map(([t]) => t).filter((t) => tones.includes(t));
  return (
    <div className="graph-legend">
      {shown.map((t) => <span key={t}><svg width="22" height="8"><path d="M1,4 L21,4" className={`edge ${t}`} /></svg>{words[t]}</span>)}
    </div>
  );
}

/* ------------------------------------------------------------------ page */
export function GraphPage() {
  const { route, catalog, openGraph, version } = useMesh();
  const memory = route.memory!;
  const subject = route.subject;
  const [graph, setGraph] = useState<MemoryGraph | null>(null);
  const [lineage, setLineage] = useState<Lineage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    setSelected(null);
    if (subject) {
      setLineage(null);
      api.lineage(memory, subject).then((l) => live && setLineage(l)).catch((e: Error) => live && setError(e.message));
    } else {
      api.graph(memory).then((g) => live && setGraph(g)).catch((e: Error) => live && setError(e.message));
    }
    return () => { live = false; };
  }, [memory, subject, version]);

  if (!catalog) return <Loading />;
  const subjects = catalog.subjects;

  return (
    <>
      <div className="toolbar">
        <div className="crumbs">
          <button className={`crumb${subject ? "" : " current"}`} onClick={() => openGraph(null)}><Network size={15} /> Whole memory</button>
          <span className="crumb-sep">/</span>
          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild>
              <button className={`crumb${subject ? " current" : " placeholder"}`}>{subject ?? "Choose a subject"}<ChevronDown size={14} /></button>
            </DropdownMenu.Trigger>
            <DropdownMenu.Portal>
              <DropdownMenu.Content className="menu" align="start" sideOffset={6}>
                {subjects.map((s) => (
                  <DropdownMenu.Item key={s.entity} className="menu-item" onSelect={() => openGraph(s.entity)}>{s.name}</DropdownMenu.Item>
                ))}
              </DropdownMenu.Content>
            </DropdownMenu.Portal>
          </DropdownMenu.Root>
        </div>
        <div className="grow" />
        <span className="faint small">{subject ? "Hover to trace a chain · click for details" : "Click a subject to see its lineage"}</span>
      </div>

      {error && <div className="card"><Empty icon={<Network size={18} />} title="Can't draw this graph">{error}</Empty></div>}
      {!error && !subject && (graph ? <WholeMemory graph={graph} catalog={catalog} selected={selected} onSelect={setSelected} />
                                    : <div className="card skeleton" style={{ height: 520 }} />)}
      {!error && subject && (lineage ? <SubjectLineage lineage={lineage} catalog={catalog} selected={selected} onSelect={setSelected} />
                                      : <div className="card skeleton" style={{ height: 420 }} />)}
    </>
  );
}

/* ---------------------------------------------------------- whole memory */
function WholeMemory({ graph, catalog, selected, onSelect }: { graph: MemoryGraph; catalog: Catalog; selected: string | null; onSelect: (id: string | null) => void }) {
  const { openGraph } = useMesh();
  const spec = useMemo<Spec>(() => {
    const sources = [...graph.sources].sort((a, b) => b.authority - a.authority);
    const rank = new Map(sources.map((s, i) => [s.id, i]));
    // Subjects sit next to the sources that talk about them, which keeps edges from crossing.
    const centre = (entity: string) => {
      const links = graph.links.filter((l) => l.entity === entity);
      const weight = links.reduce((n, l) => n + l.claims, 0);
      return links.reduce((n, l) => n + (rank.get(l.source) ?? 0) * l.claims, 0) / Math.max(1, weight);
    };
    const subjects = [...graph.subjects].sort((a, b) => centre(a.entity) - centre(b.entity) || a.name.localeCompare(b.name));
    const byEntity = new Map(catalog.subjects.map((s) => [s.entity, s]));
    return {
      transitive: false,
      calm: true,
      nodeH: 52,
      gap: 10,
      columns: [
        { title: "Sources", width: 210, nodes: sources.map((s) => ({
          id: `src:${s.id}`, label: `${s.name}, ${kindLabel(s.kind)}, weight ${s.authority}`,
          content: <Row icon={<SourceIcon kind={s.kind} size={14} />} title={s.name} sub={`weight ${s.authority}`} />,
        })) },
        { title: "Subjects", width: 264, nodes: subjects.map((s) => {
          const facts = byEntity.get(s.entity)?.facts ?? [];
          const values = facts.filter((f) => !f.derived && !f.member);
          const flagged = facts.some((f) => f.derived && f.value === true);
          const disputed = facts.some((f) => f.status === "disputed");
          return {
            id: `sub:${s.entity}`, label: `${s.name}: open its lineage`,
            content: (
              <Row title={<span className="row" style={{ gap: 6 }}>{s.name}
                {disputed && <TriangleAlert size={13} color="var(--bad)" />}{flagged && <Flag size={13} color="var(--warn)" />}</span>}
                   sub={values.map((f) => `${value(f.status === "disputed" ? f.alternatives.join(" / ") : f.value)} ${ctx(f.context)}`).join(" · ") || `${facts.length} facts`}
                   end={<ArrowUpRight size={14} color="var(--text-3)" />} />
            ),
          };
        }) },
      ],
      edges: graph.links.map((l) => ({
        from: `src:${l.source}`, to: `sub:${l.entity}`, tone: linkTone(l.statuses), width: 1.5 + Math.min(4, l.claims - 1) * 1.25,
      })),
    };
  }, [graph, catalog]);

  const select = (id: string) => {
    if (id.startsWith("sub:")) openGraph(id.slice(4));
    else onSelect(selected === id ? null : id);
  };
  const source = selected ? graph.sources.find((s) => `src:${s.id}` === selected) : null;
  const tones = [...new Set(spec.edges.map((e) => e.tone))];

  return (
    <div className="card">
      <div className="card-head">
        <h2>Who says what about whom</h2>
        <span className="sub">{graph.links.reduce((n, l) => n + l.claims, 0)} claims</span>
        <div className="grow" />
        <Legend tones={tones} />
      </div>
      <GraphCanvas spec={spec} selected={selected} onSelect={select} />
      {source && (
        <div className="graph-details">
          <SourceIcon kind={source.kind} size={15} />
          <div className="grow">
            <div style={{ fontWeight: 600 }}>{source.name} <span className="faint small">· {kindLabel(source.kind)} · weight {source.authority}</span></div>
            <div className="row" style={{ flexWrap: "wrap", gap: 6, marginTop: 6 }}>
              {Object.entries(graph.links.filter((l) => l.source === source.id).reduce<Record<string, number>>((acc, l) => {
                for (const [s, n] of Object.entries(l.statuses)) acc[s] = (acc[s] ?? 0) + n;
                return acc;
              }, {})).map(([s, n]) => <Badge key={s} tone={STATUS[s]?.tone ?? "mute"}>{STATUS[s]?.label ?? s} {n}</Badge>)}
              <span className="muted small">about {graph.links.filter((l) => l.source === source.id).length} subjects</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------ one subject */
function factLabel(f: LineageFact) {
  return `${attr(f.attribute)}${f.member ? ` ${f.member}` : ""}`;
}
function factValue(f: LineageFact, many: boolean) {
  if (f.status === "unknown") return "—";
  if (f.status === "disputed") return f.alternatives.map(value).join(" / ");
  if (many) return f.value ? "Present" : "Removed";
  return value(f.value);
}

function SubjectLineage({ lineage, catalog, selected, onSelect }: { lineage: Lineage; catalog: Catalog; selected: string | null; onSelect: (id: string | null) => void }) {
  const { openFact } = useMesh();
  const many = useMemo(() => new Set(catalog.attributes.filter((a) => a.cardinality === "many").map((a) => a.name)), [catalog]);

  const spec = useMemo<Spec>(() => {
    const evidence = [...lineage.observations].sort((a, b) => a.recorded_at.localeCompare(b.recorded_at) || a.id.localeCompare(b.id));
    const row = new Map(evidence.map((o, i) => [o.id, i]));
    const states = lineage.edges.filter((e) => e.kind === "states");
    const said = lineage.edges.filter((e) => e.kind === "said");
    const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0);
    const sources = [...lineage.sources].sort((a, b) =>
      mean(said.filter((e) => e.from === a.id).map((e) => row.get(e.to) ?? 0)) - mean(said.filter((e) => e.from === b.id).map((e) => row.get(e.to) ?? 0))
      || b.authority - a.authority);
    const facts = [...lineage.facts].sort((a, b) =>
      mean(states.filter((e) => e.to === a.id).map((e) => row.get(e.from) ?? 0)) - mean(states.filter((e) => e.to === b.id).map((e) => row.get(e.from) ?? 0)));
    const factRow = new Map(facts.map((f, i) => [f.id, i]));
    const derives = lineage.edges.filter((e) => e.kind === "derives");
    const conclusions = [...lineage.conclusions].sort((a, b) =>
      mean(derives.filter((e) => e.to === a.id).map((e) => factRow.get(e.from) ?? 0)) - mean(derives.filter((e) => e.to === b.id).map((e) => factRow.get(e.from) ?? 0))
      || a.attribute.localeCompare(b.attribute));
    const kindOf = new Map(lineage.sources.map((s) => [s.id.slice(4), s.kind]));
    const claimed = (obsId: string) => states.filter((e) => e.from === obsId);

    const factNode = (f: LineageFact, derived: boolean): NodeSpec => ({
      id: f.id, label: `${factLabel(f)}: ${factValue(f, many.has(f.attribute))}`,
      content: (
        <Row icon={derived ? <CornerDownRight size={14} color="var(--text-3)" /> : undefined}
             title={<span className="row" style={{ gap: 6, minWidth: 0 }}><span className="truncate">{factLabel(f)}</span>
               {Object.keys(f.context).length > 0 && <span className="chip-ctx">{ctx(f.context)}</span>}</span>}
             sub={<span className={`gnode-value${f.status === "disputed" ? " bad" : f.status === "unknown" ? " none" : ""}`}>{factValue(f, many.has(f.attribute))}</span>} />
      ),
    });

    return {
      transitive: true,
      columns: [
        { title: "Sources", width: 196, nodes: sources.map((s) => ({
          id: s.id, label: `${s.name}, weight ${s.authority}`,
          content: <Row icon={<SourceIcon kind={s.kind} size={14} />} title={s.name} sub={`weight ${s.authority}`} />,
        })) },
        { title: "Evidence", width: 248, lane: lineage.edges.some((e) => e.kind === "quotes" || e.kind === "amends" || e.kind === "retracts") ? 48 : 0,
          nodes: evidence.map((o) => {
          const claims = claimed(o.id);
          const withdraws = lineage.edges.some((e) => e.from === o.id && e.kind === "retracts");
          const shown = claims.length ? [...new Set(claims.map((c) => value(c.value)))].join(", ") : withdraws ? "withdraws" : "";
          return {
            id: o.id, label: `Evidence from ${short(o.recorded_at)}`,
            content: <Row icon={<SourceIcon kind={kindOf.get(o.source)} size={14} />} title={stamp(o.recorded_at)}
                          sub={<span className="truncate">{o.text ?? o.observation}</span>}
                          end={shown ? <span className={`chip sm${claims.some((c) => c.status === "disputed") ? " bad" : ""}`}>{shown}</span> : undefined} />,
          };
        }) },
        { title: "Facts", width: 208, nodes: facts.map((f) => factNode(f, false)) },
        { title: "Conclusions", width: 208, nodes: conclusions.map((f) => factNode(f, true)) },
      ].filter((c) => c.nodes.length > 0),
      edges: lineage.edges.map((e) => {
        if (e.kind === "states") return { from: e.from, to: e.to, tone: toneOfStatus(e.status ?? "") };
        if (e.kind === "said") return { from: e.from, to: e.to, tone: "said" as EdgeTone, width: 1.25 };
        if (e.kind === "derives") return { from: e.from, to: e.to, tone: "derive" as EdgeTone };
        return { from: e.from, to: e.to, tone: "link" as EdgeTone, arc: true, width: 1.25, label: LINK_WORD[e.kind] };
      }),
    };
  }, [lineage, many]);

  const tones = [...new Set(spec.edges.map((e) => e.tone))].filter((t) => t !== "said");
  return (
    <div className="card">
      <div className="card-head">
        <h2>{lineage.entity}</h2>
        <span className="sub">{lineage.observations.length} pieces of evidence from {lineage.sources.length} sources</span>
        <div className="grow" />
        <Legend tones={tones} />
      </div>
      <GraphCanvas spec={spec} selected={selected} onSelect={(id) => onSelect(selected === id ? null : id)} />
      <Details lineage={lineage} id={selected} many={many}
               onOpen={(f) => openFact({ entity: lineage.entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) })} />
    </div>
  );
}

function Details({ lineage, id, many, onOpen }: { lineage: Lineage; id: string | null; many: Set<string>; onOpen: (f: LineageFact) => void }) {
  if (!id) return <div className="graph-details muted small">Select a source, a piece of evidence or a fact to see its details here.</div>;
  const source = lineage.sources.find((s) => s.id === id);
  const obs = lineage.observations.find((o) => o.id === id);
  const fact = [...lineage.facts, ...lineage.conclusions].find((f) => f.id === id);
  const nameOf = (obsId: string) => {
    const o = lineage.observations.find((x) => x.id === obsId);
    const s = o && lineage.sources.find((x) => x.id === `src:${o.source}`);
    return o ? `${s?.name ?? o.source} · ${short(o.recorded_at)}` : obsId;
  };

  if (source) {
    const given = lineage.edges.filter((e) => e.kind === "said" && e.from === source.id).map((e) => e.to);
    return (
      <div className="graph-details">
        <SourceIcon kind={source.kind} size={15} />
        <div className="grow">
          <div style={{ fontWeight: 600 }}>{source.name} <span className="faint small">· {kindLabel(source.kind)} · weight {source.authority}</span></div>
          <div className="muted small" style={{ marginTop: 4 }}>{given.length} piece{given.length === 1 ? "" : "s"} of evidence about {lineage.entity}: {given.map(nameOf).join(", ")}</div>
        </div>
      </div>
    );
  }
  if (obs) {
    const claims = lineage.edges.filter((e) => e.kind === "states" && e.from === obs.id);
    const links = lineage.edges.filter((e) => e.kind === "quotes" || e.kind === "amends" || e.kind === "retracts");
    const out = links.filter((e) => e.from === obs.id), inc = links.filter((e) => e.to === obs.id);
    const src = lineage.sources.find((s) => s.id === `src:${obs.source}`);
    return (
      <div className="graph-details">
        <SourceIcon kind={src?.kind} size={15} />
        <div className="grow" style={{ minWidth: 0 }}>
          <div style={{ fontWeight: 600 }}>{src?.name ?? obs.source} <span className="faint small">· arrived {when(obs.recorded_at)} · {obs.observation}</span></div>
          {obs.text && <div className="quote-block">“{obs.text}”</div>}
          <div className="row" style={{ flexWrap: "wrap", gap: 8, marginTop: 10 }}>
            {claims.map((c) => {
              const f = lineage.facts.find((x) => x.id === c.to);
              const s = STATUS[c.status ?? ""] ?? { label: c.status ?? "", tone: "mute" as Tone };
              return <span key={c.claim} className="row" style={{ gap: 6 }}><span className="chip static">{f ? factLabel(f) : ""}: {value(c.value)}</span><Badge tone={s.tone}>{s.label}</Badge></span>;
            })}
            {out.map((e) => <span key={`o${e.to}`} className="muted small">{LINK_WORD[e.kind]} {nameOf(e.to)}</span>)}
            {inc.map((e) => <span key={`i${e.from}`} className="muted small">{LINK_WORD[e.kind] === "copies" ? "copied by" : LINK_WORD[e.kind] === "amends" ? "amended by" : "withdrawn by"} {nameOf(e.from)}</span>)}
          </div>
        </div>
      </div>
    );
  }
  if (fact) {
    const derived = lineage.conclusions.some((c) => c.id === fact.id);
    const premise = lineage.edges.find((e) => e.kind === "derives" && e.to === fact.id);
    const evidence = lineage.edges.filter((e) => e.kind === "states" && e.to === fact.id).length;
    return (
      <div className="graph-details">
        <div className="grow">
          <div className="row" style={{ gap: 10 }}>
            <span style={{ fontWeight: 600 }}>{factLabel(fact)}</span>
            {Object.keys(fact.context).length > 0 && <span className="chip-ctx">{ctx(fact.context)}</span>}
            <span className={`gnode-value big${fact.status === "disputed" ? " bad" : fact.status === "unknown" ? " none" : ""}`}>{factValue(fact, many.has(fact.attribute))}</span>
          </div>
          <div className="muted small" style={{ marginTop: 4 }}>
            {derived ? `Worked out by rule ${premise?.rule ?? ""} from ${attr(lineage.facts.find((f) => f.id === premise?.from)?.attribute ?? "")}.${fact.status === "unknown" ? " The rule gives no value for the current premise." : ""}`
                     : `${evidence} piece${evidence === 1 ? "" : "s"} of evidence; status ${STATUS[fact.status]?.label.toLowerCase() ?? fact.status}.`}
          </div>
        </div>
        <Button size="sm" variant="secondary" onClick={() => onOpen(fact)}>Open in Facts <ArrowUpRight size={14} /></Button>
      </div>
    );
  }
  return null;
}

/* ------------------------------------------------------------- node body */
function Row({ icon, title, sub, end }: { icon?: ReactNode; title: ReactNode; sub?: ReactNode; end?: ReactNode }) {
  return (
    <span className="gnode-row">
      {icon}
      <span className="gnode-text">
        <span className="gnode-title">{title}</span>
        {sub !== undefined && <span className="gnode-sub">{sub}</span>}
      </span>
      {end}
    </span>
  );
}
