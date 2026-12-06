// The memory graph as a node board, in the manner of Blender's node editor.
//   Whole memory: source nodes wired to subject nodes, a wire per source and subject, as thick as its claims
//   and coloured by what became of them. Open a subject to see its lineage.
//   One subject: sources → evidence (copies, amendments and withdrawals one column further right) → facts →
//   conclusions. Every claim is an output socket on its evidence, coloured by its status.
// Drag the canvas to pan, scroll to zoom, drag a node by its header; hover or focus traces a chain; click selects.
import { ArrowUpRight, ChevronDown, Flag, Maximize2, Minus, Network, Plus, Search, TriangleAlert, X } from "lucide-react";
import { Popover } from "radix-ui";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { api, type Catalog, type Lineage, type LineageFact, type MemoryGraph, type MemoryMap as MapData } from "../api";
import { attr, ctx, num, short, stamp, STATUS, typeLabel, typeRank, value, when, type Tone } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { MapBoard } from "../components/MapBoard";
import { MemoryMap } from "../components/MemoryMap";
import { kindLabel, SourceIcon } from "../ui/brand";
import { Badge, Button, Tip } from "../ui/kit";
import { attentionOf, Loading } from "./Overview";

/* ----------------------------------------------------------------- model */
type WireTone = "support" | "dispute" | "other" | "plan" | "attention" | "said" | "derive" | "link";
type NodeType = "source" | "evidence" | "fact" | "conclusion" | "subject";
type Row =
  | { kind: "in" | "out"; socket: string; label: ReactNode; tone: WireTone }
  | { kind: "line" | "text" | "value"; content: ReactNode };
type BoardNode = { id: string; type: NodeType; column: number; width: number; title: ReactNode; aside?: ReactNode; label: string; rows: Row[] };
type Wire = { from: string; to: string; tone: WireTone; width?: number };

const TYPE_LABEL: Record<NodeType, string> = { source: "Source", evidence: "Evidence", fact: "Fact", conclusion: "Derived", subject: "Subject" };
const TONE_COLOR: Record<WireTone, string> = {
  support: "var(--mark)", dispute: "var(--mark-dispute)", other: "var(--mark-neutral)", plan: "var(--mark-neutral)",
  attention: "var(--warn)", said: "var(--text-3)", derive: "var(--text-2)", link: "var(--text-3)",
};
const LEGEND: [WireTone, string][] = [
  ["support", "Supports"], ["dispute", "Disputes"], ["attention", "Needs context"], ["plan", "Plan"],
  ["other", "Rejected or corrected"], ["said", "Said by"], ["derive", "Worked out by a rule"], ["link", "Copies, amends, withdraws"],
];

const toneOfStatus = (status: string): WireTone =>
  status === "accepted" || status === "corroborating" ? "support" : status === "disputed" ? "dispute"
    : status === "plan" ? "plan" : status === "needs_scope" ? "attention" : "other";

function linkTone(statuses: Record<string, number>): WireTone {
  const tones = new Set(Object.keys(statuses).map(toneOfStatus));
  for (const t of ["dispute", "attention", "support", "plan"] as WireTone[]) if (tones.has(t)) return t;
  return "other";
}

/* ---------------------------------------------------------------- layout */
const HEAD = 32, ROW = 26, TEXT = 42, VALUE = 44, BODY_PAD = 6;
const rowHeight = (r: Row) => (r.kind === "text" ? TEXT : r.kind === "value" ? VALUE : ROW);
const nodeHeight = (n: BoardNode) => HEAD + BODY_PAD * 2 + n.rows.reduce((h, r) => h + rowHeight(r), 0);
type Box = { x: number; y: number; w: number; h: number };

/** Columns left to right; `sequence` says which columns are stacked first and which follow their neighbours.
 *  With `stack`, every column keeps its given order and the columns are centred on the tallest one. */
function layout(nodes: BoardNode[], wires: Wire[], sequence: number[], gapX: number, gapY: number, stack = false) {
  const owner = new Map<string, string>();
  for (const n of nodes) for (const r of n.rows) if ("socket" in r) owner.set(r.socket, n.id);
  const neighbours = new Map<string, string[]>();
  for (const w of wires) {
    const a = owner.get(w.from), b = owner.get(w.to);
    if (!a || !b) continue;
    neighbours.set(a, [...(neighbours.get(a) ?? []), b]);
    neighbours.set(b, [...(neighbours.get(b) ?? []), a]);
  }
  const columns = [...new Set(nodes.map((n) => n.column))].sort((a, b) => a - b);
  const xs = new Map<number, number>();
  let x = 0;
  for (const c of columns) {
    xs.set(c, x);
    x += Math.max(...nodes.filter((n) => n.column === c).map((n) => n.width)) + gapX;
  }
  const pos = new Map<string, Box>();
  for (const c of sequence.filter((c) => columns.includes(c))) {
    const members = nodes.filter((n) => n.column === c);
    // Follow the neighbours already placed (barycentre); the first column keeps its given order.
    const centre = (n: BoardNode) => {
      const ys = (neighbours.get(n.id) ?? []).map((id) => pos.get(id)).filter((b): b is Box => !!b).map((b) => b.y + b.h / 2);
      return ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : null;
    };
    const placedAny = !stack && members.some((n) => centre(n) !== null);
    const ordered = placedAny ? [...members].sort((a, b) => (centre(a) ?? 0) - (centre(b) ?? 0)) : members;
    let bottom = -Infinity;
    for (const n of ordered) {
      const h = nodeHeight(n);
      const want = placedAny ? (centre(n) ?? 0) - h / 2 : bottom === -Infinity ? 0 : bottom + gapY;
      const y = bottom === -Infinity ? want : Math.max(want, bottom + gapY);
      pos.set(n.id, { x: xs.get(c)!, y, w: n.width, h });
      bottom = y + h;
    }
  }
  if (stack) {
    const height = (c: number) => Math.max(...nodes.filter((n) => n.column === c).map((n) => pos.get(n.id)!.y + pos.get(n.id)!.h));
    const tallest = Math.max(...columns.map(height));
    for (const n of nodes) {
      const b = pos.get(n.id)!;
      pos.set(n.id, { ...b, y: b.y + (tallest - height(n.column)) / 2 });
    }
  }
  const boxes = [...pos.values()];
  const bounds = { minX: Math.min(...boxes.map((b) => b.x)), minY: Math.min(...boxes.map((b) => b.y)),
                   maxX: Math.max(...boxes.map((b) => b.x + b.w)), maxY: Math.max(...boxes.map((b) => b.y + b.h)) };
  return { pos, owner, bounds };
}

/** Everything a node feeds and everything it rests on (or only its neighbours). */
function related(wires: Wire[], owner: Map<string, string>, id: string, transitive: boolean): Set<string> {
  const out = new Set([id]);
  for (const dir of ["down", "up"] as const) {
    const queue = [id];
    const seen = new Set([id]);
    while (queue.length) {
      const cur = queue.shift()!;
      for (const w of wires) {
        const a = owner.get(w.from), b = owner.get(w.to);
        const next = dir === "down" ? (a === cur ? b : undefined) : (b === cur ? a : undefined);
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

/* ----------------------------------------------------------------- board */
type View = { x: number; y: number; k: number };
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

function Board({ nodes, wires, sequence, gapX, gapY = 16, transitive, calm, selected, onSelect, onOpen, toolbar, inspector, note, stack }: {
  nodes: BoardNode[]; wires: Wire[]; sequence: number[]; gapX: number; gapY?: number; transitive: boolean; calm?: boolean;
  selected: string | null; onSelect: (id: string | null) => void; onOpen?: (id: string) => void;
  toolbar: ReactNode; inspector: ReactNode; note?: string; stack?: boolean;
}) {
  const board = useRef<HTMLDivElement>(null);
  const { pos, owner, bounds } = useMemo(() => layout(nodes, wires, sequence, gapX, gapY, stack), [nodes, wires, sequence, gapX, gapY, stack]);
  const [view, setView] = useState<View>({ x: 0, y: 0, k: 1 });
  const [moved, setMoved] = useState<Record<string, { dx: number; dy: number }>>({});
  const [hover, setHover] = useState<string | null>(null);
  const drag = useRef<{ kind: "pan" | "node"; id?: string; sx: number; sy: number; ox: number; oy: number; moved: boolean } | null>(null);

  const fit = useCallback(() => {
    const el = board.current;
    if (!el) return;
    const W = el.clientWidth, H = el.clientHeight;
    const padL = 40, padR = 40, padT = 72, padB = 64;
    const bw = bounds.maxX - bounds.minX, bh = bounds.maxY - bounds.minY;
    // Start readable: a board that fits at 60% or more is shown whole; a larger one starts at 70% and is panned.
    const want = Math.min((W - padL - padR) / bw, (H - padT - padB) / bh);
    const k = want >= 0.6 ? Math.min(want, 1.05) : 0.7;
    setView({ k, x: padL + Math.max(0, (W - padL - padR - bw * k) / 2) - bounds.minX * k,
              y: padT + Math.max(0, (H - padT - padB - bh * k) / 2) - bounds.minY * k });
  }, [bounds]);
  useLayoutEffect(() => { setMoved({}); fit(); }, [fit]);

  // Scroll zooms around the pointer, as in a node editor.
  useEffect(() => {
    const el = board.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const px = e.clientX - r.left, py = e.clientY - r.top;
      setView((v) => {
        const k = clamp(v.k * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0016)), 0.3, 2.2);
        return { k, x: px - (px - v.x) * (k / v.k), y: py - (py - v.y) * (k / v.k) };
      });
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  const zoomBy = (f: number) => {
    const el = board.current;
    if (!el) return;
    const px = el.clientWidth / 2, py = el.clientHeight / 2;
    setView((v) => {
      const k = clamp(v.k * f, 0.3, 2.2);
      return { k, x: px - (px - v.x) * (k / v.k), y: py - (py - v.y) * (k / v.k) };
    });
  };

  const down = (e: PointerEvent<HTMLDivElement>, id?: string) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    const m = id ? moved[id] ?? { dx: 0, dy: 0 } : null;
    drag.current = id ? { kind: "node", id, sx: e.clientX, sy: e.clientY, ox: m!.dx, oy: m!.dy, moved: false }
                      : { kind: "pan", sx: e.clientX, sy: e.clientY, ox: view.x, oy: view.y, moved: false };
    board.current?.setPointerCapture(e.pointerId);
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.sx, dy = e.clientY - d.sy;
    if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
    if (!d.moved) return;
    if (d.kind === "pan") setView((v) => ({ ...v, x: d.ox + dx, y: d.oy + dy }));
    else setMoved((all) => ({ ...all, [d.id!]: { dx: d.ox + dx / view.k, dy: d.oy + dy / view.k } }));
  };
  const up = () => {
    const d = drag.current;
    drag.current = null;
    if (!d || d.moved) return;
    if (d.kind === "pan") onSelect(null);
    else onSelect(d.id === selected ? null : d.id!);
  };

  const box = useCallback((id: string) => {
    const b = pos.get(id)!;
    const m = moved[id];
    return m ? { ...b, x: b.x + m.dx, y: b.y + m.dy } : b;
  }, [pos, moved]);
  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const socketY = (n: BoardNode, socket: string) => {
    let y = HEAD + BODY_PAD;
    for (const r of n.rows) {
      if ("socket" in r && r.socket === socket) return y + ROW / 2;
      y += rowHeight(r);
    }
    return HEAD / 2;
  };

  // Several wires into one input spread along it, ordered by where they come from (a multi-input socket).
  const fan = useMemo(() => {
    const groups = new Map<string, Wire[]>();
    for (const w of wires) groups.set(w.to, [...(groups.get(w.to) ?? []), w]);
    const offsets = new Map<Wire, number>();
    const sizes = new Map<string, number>();
    for (const [socket, list] of groups) {
      const fromY = (w: Wire) => {
        const o = owner.get(w.from);
        return o ? box(o).y + socketY(byId.get(o)!, w.from) : 0;
      };
      list.sort((a, b) => fromY(a) - fromY(b));
      list.forEach((w, i) => offsets.set(w, (i - (list.length - 1) / 2) * 6));
      sizes.set(socket, list.length);
    }
    return { offsets, sizes };
  }, [wires, owner, box, byId]);

  const active = hover ?? selected;
  const lit = useMemo(() => (active ? related(wires, owner, active, transitive) : null), [active, wires, owner, transitive]);
  const tones = [...new Set(wires.map((w) => w.tone))];

  return (
    <div ref={board} className={`board${lit ? " tracing" : ""}${calm ? " calm" : ""}`}
         style={{ backgroundPosition: `${view.x}px ${view.y}px`, backgroundSize: `${22 * view.k}px ${22 * view.k}px` }}
         onPointerDown={(e) => down(e)} onPointerMove={move} onPointerUp={up} onPointerCancel={() => (drag.current = null)}>
      <div className="world" style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})` }}>
        <svg className="wires" width="1" height="1" aria-hidden="true">
          {wires.map((w, i) => {
            const a = owner.get(w.from), b = owner.get(w.to);
            if (!a || !b) return null;
            const A = box(a), B = box(b);
            const x1 = A.x + A.w, y1 = A.y + socketY(byId.get(a)!, w.from);
            const x2 = B.x, y2 = B.y + socketY(byId.get(b)!, w.to) + (fan.offsets.get(w) ?? 0);
            const dx = Math.max(50, Math.abs(x2 - x1) * 0.5);
            const on = !!lit && lit.has(a) && lit.has(b);
            return (
              <path key={i} className={`wire ${w.tone}${on ? " on" : ""}`} style={{ strokeWidth: w.width ?? 2.25 }}
                    d={`M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`} />
            );
          })}
        </svg>
        {nodes.map((n) => {
          const b = box(n.id);
          const dim = !!lit && !lit.has(n.id);
          const onKey = (e: KeyboardEvent) => {
            if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(n.id === selected ? null : n.id); }
            if (e.key === "o" && onOpen) onOpen(n.id);
          };
          return (
            <div key={n.id} className={`node ${n.type}${dim ? " dim" : ""}${selected === n.id ? " selected" : ""}`}
                 style={{ left: b.x, top: b.y, width: n.width }} tabIndex={0} role="button" aria-label={n.label} aria-pressed={selected === n.id}
                 onPointerDown={(e) => down(e, n.id)} onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)}
                 onFocus={() => setHover(n.id)} onBlur={() => setHover(null)} onKeyDown={onKey}
                 onDoubleClick={() => onOpen?.(n.id)}>
              <div className="node-head">
                <span className="node-kind">{TYPE_LABEL[n.type]}</span>
                <span className="node-title">{n.title}</span>
                {n.aside}
              </div>
              <div className="node-body">
                {n.rows.map((r, i) => {
                  if (!("socket" in r)) return <div key={i} className={`node-${r.kind}`}>{r.content}</div>;
                  {
                    const many = r.kind === "in" ? fan.sizes.get(r.socket) ?? 1 : 1;
                    const h = 11 + (many - 1) * 6;
                    return (
                      <div key={i} className={`node-row ${r.kind}`}>
                        <span className="socket" style={{ background: TONE_COLOR[r.tone], height: h, marginTop: -h / 2 }} />
                        <span className="node-row-label">{r.label}</span>
                      </div>
                    );
                  }
                })}
              </div>
            </div>
          );
        })}
      </div>

      <div className="board-float top-left" onPointerDown={(e) => e.stopPropagation()}>{toolbar}</div>
      {inspector && <div className="board-float top-right" onPointerDown={(e) => e.stopPropagation()}>{inspector}</div>}
      <div className="board-float bottom-left zoom" onPointerDown={(e) => e.stopPropagation()}>
        <Tip content="Zoom out"><button onClick={() => zoomBy(1 / 1.2)} aria-label="Zoom out"><Minus size={15} /></button></Tip>
        <Tip content="Actual size"><button className="pct num" onClick={() => setView((v) => ({ ...v, k: 1 }))}>{Math.round(view.k * 100)}%</button></Tip>
        <Tip content="Zoom in"><button onClick={() => zoomBy(1.2)} aria-label="Zoom in"><Plus size={15} /></button></Tip>
        <span className="zoom-sep" />
        <Tip content="Fit to view"><button onClick={() => { setMoved({}); fit(); }} aria-label="Fit to view"><Maximize2 size={14} /></button></Tip>
        {note && <><span className="zoom-sep" /><span className="zoom-note">{note}</span></>}
      </div>
      <div className="board-float bottom-right legend-card" onPointerDown={(e) => e.stopPropagation()}>
        {LEGEND.filter(([t]) => tones.includes(t)).map(([t, label]) => (
          <span key={t}><svg width="20" height="8"><path d="M1,4 L19,4" className={`wire ${t}`} /></svg>{label}</span>
        ))}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ page */
// route.subject is an entity (its lineage), "type:<type>" (one kind of subject) or empty (the whole memory).
export function GraphPage() {
  const { route, catalog, openGraph, openFact, version } = useMesh();
  const memory = route.memory!;
  const target = route.subject;
  const kind = target?.startsWith("type:") ? target.slice(5) : null;
  const subject = target && !kind ? target : null;
  const linked = !!catalog?.attributes.some((a) => a.ref || Object.keys(a.scope_refs ?? {}).length);
  // three views of the whole memory: every memory (facts and claims in other states), subjects and their links, sources
  const preferred = catalog?.domain.map?.nodes === "memories" ? "memories" : linked ? "map" : "sources";
  const asked = route.view === "memories" || route.view === "sources" || (route.view === "map" && linked) ? route.view : null;
  const mode: "memories" | "map" | "sources" | "lineage" = subject ? "lineage" : kind ? "sources" : (asked ?? preferred) as "memories" | "map" | "sources";
  const [graph, setGraph] = useState<MemoryGraph | null>(null);
  const [memories, setMemories] = useState<MapData | null>(null);
  const [lineage, setLineage] = useState<Lineage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const flagged = useMemo(() => {
    const m = new Map<string, "warn" | "bad">();
    for (const a of catalog ? attentionOf(catalog) : []) {
      if (a.fact && m.get(a.fact.entity) !== "bad") m.set(a.fact.entity, a.tone === "bad" ? "bad" : "warn");
    }
    return m;
  }, [catalog]);

  useEffect(() => {
    let live = true;
    setError(null);
    setSelected(null);
    setGraph(null);
    if (subject) {
      setLineage(null);
      api.lineage(memory, subject).then((l) => live && setLineage(l)).catch((e: Error) => live && setError(e.message));
    } else if (mode === "memories") {
      api.memoryMap(memory).then((m) => live && setMemories(m)).catch((e: Error) => live && setError(e.message));
    } else {
      api.graph(memory, mode === "map" ? { links: false } : { relations: false })
        .then((g) => live && setGraph(g)).catch((e: Error) => live && setError(e.message));
    }
    return () => { live = false; };
  }, [memory, subject, version, mode]);

  if (!catalog) return <Loading />;
  const subjectType = subject ? catalog.subjects.find((s) => s.entity === subject)?.type ?? null : kind;
  const kinds = new Set(catalog.subjects.map((s) => s.type)).size;
  const openFactsOf = (entity: string) => {
    const s = catalog.subjects.find((x) => x.entity === entity);
    const f = s?.facts.find((x) => !x.derived) ?? s?.facts[0];
    if (f) openFact({ entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) });
  };
  const toolbar = (
    <div className="crumbs">
      {!subject && !kind && (
        <div className="segmented mode-switch" role="tablist" aria-label="Graph view">
          <button role="tab" aria-selected={mode === "memories"} onClick={() => openGraph(null, preferred === "memories" ? null : "memories")}>Memories</button>
          {linked && <button role="tab" aria-selected={mode === "map"} onClick={() => openGraph(null, preferred === "map" ? null : "map")}>Subjects</button>}
          <button role="tab" aria-selected={mode === "sources"} onClick={() => openGraph(null, preferred === "sources" ? null : "sources")}>Sources</button>
        </div>
      )}
      <button className={`crumb${target ? "" : " current"}`} onClick={() => openGraph(null, !subject && mode !== preferred ? mode : null)}><Network size={15} /> Whole memory</button>
      {kinds > 1 && subjectType && (
        <>
          <span className="crumb-sep">/</span>
          <button className={`crumb${kind ? " current" : ""}`} onClick={() => openGraph(`type:${subjectType}`)}>{typeLabel(subjectType)}</button>
        </>
      )}
      <span className="crumb-sep">/</span>
      <SubjectPicker catalog={catalog} current={subject} type={subjectType} onPick={(e) => openGraph(e)} />
    </div>
  );

  if (error) return <div className="board board-empty"><div className="board-float top-left">{toolbar}</div><p>{error}</p></div>;
  if (subject) return lineage ? <SubjectBoard lineage={lineage} catalog={catalog} selected={selected} onSelect={setSelected} toolbar={toolbar} />
                              : <div className="board skeleton" />;
  if (mode === "memories") return memories ? <MemoryMap catalog={catalog} data={memories} toolbar={toolbar} onOpenLineage={(e) => openGraph(e)} />
                                             : <div className="board skeleton" />;
  if (mode === "map") return graph ? <MapBoard catalog={catalog} graph={graph} flagged={flagged} toolbar={toolbar}
                                               onOpenFacts={openFactsOf} onOpenLineage={(e) => openGraph(e)} />
                                   : <div className="board skeleton" />;
  return graph ? <MemoryBoard graph={graph} catalog={catalog} kind={kind} selected={selected} onSelect={setSelected} toolbar={toolbar} />
               : <div className="board skeleton" />;
}

/** Find any subject by name: a search field over every subject, at most 60 results. */
function SubjectPicker({ catalog, current, type, onPick }: { catalog: Catalog; current: string | null; type: string | null; onPick: (entity: string) => void }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const name = current ? catalog.subjects.find((s) => s.entity === current)?.name ?? current : null;
  const hits = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const pool = [...catalog.subjects].sort((a, b) => Number(b.type === type) - Number(a.type === type) || typeRank(a.type) - typeRank(b.type));
    return pool.filter((s) => words.every((w) => `${s.entity} ${s.name}`.toLowerCase().includes(w))).slice(0, 60);
  }, [catalog, q, type]);
  return (
    <Popover.Root open={open} onOpenChange={(o) => { setOpen(o); if (!o) setQ(""); }}>
      <Popover.Trigger asChild>
        <button className={`crumb${current ? " current" : " placeholder"}`}>{name ?? "Open a subject"}<ChevronDown size={14} /></button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content className="menu picker" align="start" sideOffset={6} onOpenAutoFocus={(e) => e.preventDefault()}>
          <div className="search picker-search">
            <Search size={15} />
            <input className="input" autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Search ${num(catalog.subjects.length)} subjects`}
                   onKeyDown={(e) => { if (e.key === "Enter" && hits[0]) { onPick(hits[0].entity); setOpen(false); } }} aria-label="Search subjects" />
          </div>
          <div className="picker-list">
            {hits.length === 0 && <div className="empty small">No subject matches.</div>}
            {hits.map((s) => (
              <button key={s.entity} className="menu-item" onClick={() => { onPick(s.entity); setOpen(false); }}>
                <span className="truncate">{s.name}</span><span className="picker-type">{typeLabel(s.type, false)}</span>
              </button>
            ))}
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/* ---------------------------------------------------------- whole memory */
const GROUP_ABOVE = 40; // more subjects than this: the whole memory shows kinds of subject, not subjects
const CAP = 40; // subjects drawn on a board; the rest are one node, reachable through the search

/** Wire width from a claim count: thin for one claim, at most 6px for the largest link on the board. */
const wireWidth = (claims: number, max: number) => 1.5 + 4.5 * (Math.log10(claims + 1) / Math.log10(Math.max(2, max) + 1));

function MemoryBoard({ graph, catalog, kind, selected, onSelect, toolbar }: {
  graph: MemoryGraph; catalog: Catalog; kind: string | null; selected: string | null; onSelect: (id: string | null) => void; toolbar: ReactNode;
}) {
  const { openGraph } = useMesh();
  const grouped = kind === null && graph.subjects.length > GROUP_ABOVE;
  const { nodes, wires, hidden } = useMemo(() => {
    const bySubject = new Map(catalog.subjects.map((s) => [s.entity, s]));
    const typeOf = new Map(graph.subjects.map((s) => [s.entity, s.type ?? ""]));
    const sourceNode = (s: MemoryGraph["sources"][number], claims: number): BoardNode => ({
      id: `src:${s.id}`, type: "source", column: 0, width: 232, label: `${s.name}, weight ${s.authority}`,
      title: <><SourceIcon kind={s.kind} size={14} />{s.name}</>,
      rows: [
        { kind: "line", content: <span className="muted">{kindLabel(s.kind)} · weight {s.authority}</span> },
        { kind: "out", socket: `src:${s.id}>`, tone: "said", label: <>{num(claims)} claim{claims === 1 ? "" : "s"}</> },
      ],
    });
    const sources = [...graph.sources].sort((a, b) => b.authority - a.authority);

    if (grouped) {
      // Kinds of source → kinds of subject: a wire per pair, as thick as its claims. Open a kind of subject for the sources themselves.
      const kindOf = new Map(graph.sources.map((s) => [s.id, s.kind]));
      const agg = new Map<string, { source: string; type: string; claims: number; statuses: Record<string, number> }>();
      for (const l of graph.links) {
        const key = `${kindOf.get(l.source)}|${typeOf.get(l.entity) ?? ""}`;
        const a = agg.get(key) ?? { source: `kind:${kindOf.get(l.source)}`, type: typeOf.get(l.entity) ?? "", claims: 0, statuses: {} };
        a.claims += l.claims;
        for (const [st, n] of Object.entries(l.statuses)) a.statuses[st] = (a.statuses[st] ?? 0) + n;
        agg.set(key, a);
      }
      const types = [...new Set(graph.subjects.map((s) => s.type ?? ""))].sort((a, b) => typeRank(a) - typeRank(b));
      const max = Math.max(...[...agg.values()].map((a) => a.claims));
      const kinds = [...new Set(sources.map((s) => s.kind))];
      const nodes: BoardNode[] = [
        ...kinds.map((k): BoardNode => {
          const members = sources.filter((s) => s.kind === k);
          const claims = graph.links.filter((l) => kindOf.get(l.source) === k).reduce((n, l) => n + l.claims, 0);
          return {
            id: `src:kind:${k}`, type: "source", column: 0, width: 250, label: `${kindLabel(k)}: ${members.length} sources, weight ${members[0].authority}`,
            title: <><SourceIcon kind={k} size={14} />{kindLabel(k)}</>,
            rows: [
              { kind: "out", socket: `src:kind:${k}>`, tone: "said",
                label: <>{members.length === 1 ? "1 source" : `${members.length} sources`} · weight {members[0].authority} · <b>{num(claims)}</b></> },
            ],
          };
        }),
        ...types.map((t): BoardNode => {
          const members = graph.subjects.filter((s) => (s.type ?? "") === t);
          const facts = members.flatMap((m) => bySubject.get(m.entity)?.facts ?? []).filter((f) => !f.derived);
          const flagged = members.filter((m) => (bySubject.get(m.entity)?.facts ?? []).some((f) => (f.derived && f.value === true) || f.status === "disputed" || f.pending === "unverified")).length;
          const claims = [...agg.values()].filter((a) => a.type === t).reduce((n, a) => n + a.claims, 0);
          const settled = facts.filter((f) => f.status === "accepted").length;
          return {
            id: `type:${t}`, type: "subject", column: 1, width: 260, label: `${typeLabel(t)}: ${members.length} subjects, press O to open`,
            title: <>{typeLabel(t)}{flagged > 0 && <Tip content={`${flagged} need${flagged === 1 ? "s" : ""} attention`}><span className="node-flag"><Flag size={12} /></span></Tip>}</>,
            aside: (
              <Tip content={`Open ${typeLabel(t).toLowerCase()}`}>
                <button className="node-open" onPointerDown={(e) => e.stopPropagation()} onClick={() => openGraph(`type:${t}`)} aria-label={`Open ${typeLabel(t)}`}>
                  <ArrowUpRight size={14} />
                </button>
              </Tip>
            ),
            rows: [
              { kind: "in", socket: `>type:${t}`, tone: "said", label: <span className="kv"><span>{num(claims)} claims</span><b>{num(facts.length)} facts</b></span> },
              { kind: "value", content: <><span className="node-big">{num(members.length)}</span><span className="node-status">subjects · {num(settled)} facts settled</span></> },
            ],
          };
        }),
      ];
      const wires: Wire[] = [...agg.values()].map((a) => ({ from: `src:${a.source}>`, to: `>type:${a.type}`, tone: linkTone(a.statuses), width: wireWidth(a.claims, max) }));
      return { nodes, wires, hidden: 0 };
    }

    // Sources → subjects (of one kind, or all when there are few). Subjects that need attention come first.
    const pool = graph.subjects.filter((s) => kind === null || (s.type ?? "") === kind);
    const claimsOf = (e: string) => graph.links.filter((l) => l.entity === e).reduce((n, l) => n + l.claims, 0);
    const needs = (e: string) => (bySubject.get(e)?.facts ?? []).some((f) => (f.derived && f.value === true) || f.status === "disputed" || f.pending === "unverified");
    const ranked = [...pool].sort((a, b) => Number(needs(b.entity)) - Number(needs(a.entity)) || claimsOf(b.entity) - claimsOf(a.entity) || a.name.localeCompare(b.name));
    const shown = ranked.slice(0, CAP);
    const shownIds = new Set(shown.map((s) => s.entity));
    const links = graph.links.filter((l) => shownIds.has(l.entity));
    const max = Math.max(1, ...links.map((l) => l.claims));
    const used = new Set(links.map((l) => l.source));
    const nodes: BoardNode[] = [
      ...sources.filter((s) => used.has(s.id)).map((s) => sourceNode(s, links.filter((l) => l.source === s.id).reduce((n, l) => n + l.claims, 0))),
      ...shown.map((s): BoardNode => {
        const facts = bySubject.get(s.entity)?.facts ?? [];
        const main = facts.filter((f) => !f.derived && !f.member).slice(0, 3);
        const flagged = facts.filter((f) => f.derived && f.value === true);
        const claims = claimsOf(s.entity);
        return {
          id: `sub:${s.entity}`, type: "subject", column: 1, width: 300, label: `${s.name}: press O to open its lineage`,
          title: <>{s.name}{flagged.length > 0 && <Tip content={flagged.map((f) => attr(f.attribute)).join(", ")}><span className="node-flag"><Flag size={12} /></span></Tip>}
                   {facts.some((f) => f.status === "disputed") && <span className="node-flag bad"><TriangleAlert size={12} /></span>}</>,
          aside: (
            <Tip content="Open its lineage">
              <button className="node-open" onPointerDown={(e) => e.stopPropagation()} onClick={() => openGraph(s.entity)} aria-label={`Open the lineage of ${s.name}`}>
                <ArrowUpRight size={14} />
              </button>
            </Tip>
          ),
          rows: [
            { kind: "in", socket: `>sub:${s.entity}`, tone: "said",
              label: <span className="kv"><span>{num(claims)} claim{claims === 1 ? "" : "s"}</span>
                <b>{main.map((f) => `${f.status === "disputed" ? f.alternatives.map(value).join("/") : f.status === "unknown" ? "—" : value(f.value)}${Object.keys(f.context).length ? ` ${ctx(f.context)}` : ""}`).join(" · ")}</b></span> },
          ],
        };
      }),
    ];
    if (ranked.length > shown.length) {
      nodes.push({ id: "more", type: "subject", column: 1, width: 300, label: `${ranked.length - shown.length} more subjects`,
                   title: <span className="faint">{num(ranked.length - shown.length)} more</span>,
                   rows: [{ kind: "line", content: <span className="muted">Find any of them with the search above</span> }] });
    }
    const wires: Wire[] = links.map((l) => ({ from: `src:${l.source}>`, to: `>sub:${l.entity}`, tone: linkTone(l.statuses), width: wireWidth(l.claims, max) }));
    return { nodes, wires, hidden: ranked.length - shown.length };
  }, [graph, catalog, kind, grouped, openGraph]);

  const typeOf = useMemo(() => new Map(graph.subjects.map((s) => [s.entity, s.type ?? ""])), [graph]);
  const sourceKind = selected?.startsWith("src:kind:") ? selected.slice(9) : null;
  const source = selected?.startsWith("src:") && !sourceKind ? graph.sources.find((s) => `src:${s.id}` === selected) : null;
  const subj = selected?.startsWith("sub:") ? graph.subjects.find((s) => `sub:${s.entity}` === selected) : null;
  const group = selected?.startsWith("type:") ? selected.slice(5) : null;
  const inScope = (l: MemoryGraph["links"][number]) => kind === null || typeOf.get(l.entity) === kind;
  const statuses = (keep: (l: MemoryGraph["links"][number]) => boolean) => graph.links.filter(keep).reduce<Record<string, number>>((acc, l) => {
    for (const [s, n] of Object.entries(l.statuses)) acc[s] = (acc[s] ?? 0) + n;
    return acc;
  }, {});
  const kindMembers = sourceKind ? graph.sources.filter((s) => s.kind === sourceKind) : [];
  const keep = sourceKind ? (l: MemoryGraph["links"][number]) => kindMembers.some((s) => s.id === l.source)
    : source ? (l: MemoryGraph["links"][number]) => l.source === source.id && inScope(l)
    : subj ? (l: MemoryGraph["links"][number]) => l.entity === subj.entity
    : (l: MemoryGraph["links"][number]) => typeOf.get(l.entity) === group;
  const about = source ? [...new Set(graph.links.filter(keep).map((l) => l.entity))] : [];

  const inspector = (source || subj || group !== null || sourceKind) && (
    <Inspector onClose={() => onSelect(null)} title={sourceKind ? kindLabel(sourceKind) : source ? source.name : subj ? subj.name : typeLabel(group)}
               sub={sourceKind ? `${kindMembers.length} source${kindMembers.length === 1 ? "" : "s"} · weight ${kindMembers[0]?.authority}`
                    : source ? `${kindLabel(source.kind)} · weight ${source.authority}` : subj ? typeLabel(subj.type, false) : `${num(graph.subjects.filter((s) => (s.type ?? "") === group).length)} subjects`}>
      <div className="badges">
        {Object.entries(statuses(keep)).map(([s, n]) => (
          <Badge key={s} tone={STATUS[s]?.tone ?? "mute"}>{STATUS[s]?.label ?? s} · {num(n)}</Badge>
        ))}
      </div>
      {source && <p className="muted small">About {about.length > 12 ? `${num(about.length)} subjects` : about.map((e) => catalog.subjects.find((s) => s.entity === e)?.name ?? e).join(", ")}.</p>}
      {sourceKind && <div className="kv-list">{kindMembers.map((m) => <div key={m.id}><span>{m.name}</span><span className="faint num">{num(graph.links.filter((l) => l.source === m.id).reduce((n, l) => n + l.claims, 0))}</span></div>)}</div>}
      {subj && <Button variant="primary" size="sm" onClick={() => openGraph(subj.entity)}>Open lineage <ArrowUpRight size={14} /></Button>}
      {group !== null && <Button variant="primary" size="sm" onClick={() => openGraph(`type:${group}`)}>Open {typeLabel(group).toLowerCase()} <ArrowUpRight size={14} /></Button>}
    </Inspector>
  );

  return (
    <Board nodes={nodes} wires={wires} sequence={[0, 1]} gapX={grouped ? 300 : 280} gapY={12} stack={grouped} transitive={false} calm selected={selected} onSelect={onSelect}
           onOpen={(id) => { if (id.startsWith("sub:")) openGraph(id.slice(4)); if (id.startsWith("type:")) openGraph(id); }}
           toolbar={toolbar} inspector={inspector} note={hidden > 0 ? `${num(CAP)} of ${num(CAP + hidden)} shown` : undefined} />
  );
}

/* ------------------------------------------------------------ one subject */
const LINK_WORD: Record<string, [string, string]> = { quotes: ["copies", "copied by"], amends: ["amends", "amended by"], retracts: ["withdraws", "withdrawn by"] };

function factLabel(f: LineageFact) {
  return `${attr(f.attribute)}${f.member ? ` ${f.member}` : ""}`;
}
function factValue(f: LineageFact, many: boolean) {
  if (f.status === "unknown") return "—";
  if (f.status === "disputed") return f.alternatives.map(value).join(" / ");
  if (many) return f.value ? "Present" : "Removed";
  return value(f.value);
}

function SubjectBoard({ lineage, catalog, selected, onSelect, toolbar }: {
  lineage: Lineage; catalog: Catalog; selected: string | null; onSelect: (id: string | null) => void; toolbar: ReactNode;
}) {
  const { openFact } = useMesh();
  const many = useMemo(() => new Set(catalog.attributes.filter((a) => a.cardinality === "many").map((a) => a.name)), [catalog]);

  const { nodes, wires, sequence } = useMemo(() => {
    const links = lineage.edges.filter((e) => LINK_WORD[e.kind]);
    const states = lineage.edges.filter((e) => e.kind === "states");
    const derives = lineage.edges.filter((e) => e.kind === "derives");
    const sourceOf = new Map(lineage.sources.map((s) => [s.id.slice(4), s]));
    const ids = new Set(lineage.observations.map((o) => o.id));
    // Evidence that copies, amends or withdraws another sits one column to its right.
    const depth = new Map<string, number>();
    const depthOf = (id: string, seen = new Set<string>()): number => {
      if (depth.has(id)) return depth.get(id)!;
      const ref = links.find((l) => l.from === id && ids.has(l.to));
      const d = ref && !seen.has(ref.to) ? depthOf(ref.to, new Set([...seen, id])) + 1 : 0;
      depth.set(id, d);
      return d;
    };
    const evidence = [...lineage.observations].sort((a, b) => a.recorded_at.localeCompare(b.recorded_at) || a.id.localeCompare(b.id));
    const maxDepth = Math.max(0, ...evidence.map((o) => depthOf(o.id)));
    const factCol = 2 + maxDepth, conclusionCol = factCol + 1;

    const nodes: BoardNode[] = [];
    for (const s of lineage.sources) {
      nodes.push({
        id: s.id, type: "source", column: 0, width: 226, label: `${s.name}, weight ${s.authority}`,
        title: <><SourceIcon kind={s.kind} size={14} />{s.name}</>,
        rows: [
          { kind: "line", content: <span className="muted">{kindLabel(s.kind)} · weight {s.authority}</span> },
          { kind: "out", socket: `${s.id}>`, tone: "said", label: "said" },
        ],
      });
    }
    for (const o of evidence) {
      const src = sourceOf.get(o.source);
      const refs = links.filter((l) => l.from === o.id && ids.has(l.to));
      const referencedBy = links.filter((l) => l.to === o.id && ids.has(l.from));
      const rows: Row[] = [
        { kind: "in", socket: `>${o.id}`, tone: "said", label: <>from {src?.name ?? o.source}</> },
        ...refs.map((l): Row => ({ kind: "in", socket: `>${o.id}#${l.kind}`, tone: "link",
                                   label: <>{LINK_WORD[l.kind][0]} {stamp(lineage.observations.find((x) => x.id === l.to)?.recorded_at)}</> })),
        { kind: "text", content: o.text ?? o.observation },
        ...states.filter((c) => c.from === o.id).map((c): Row => {
          const f = lineage.facts.find((x) => x.id === c.to);
          return { kind: "out", socket: `${o.id}>${c.claim}`, tone: toneOfStatus(c.status ?? ""),
                   label: <><b>{value(c.value)}</b>{f && lineage.facts.length > 1 ? <span className="faint"> {factLabel(f)}</span> : null}<span className="faint"> · {STATUS[c.status ?? ""]?.label ?? c.status}</span></> };
        }),
        ...(referencedBy.length ? [{ kind: "out", socket: `${o.id}>ref`, tone: "link",
                                     label: <>{[...new Set(referencedBy.map((l) => LINK_WORD[l.kind][1]))].join(", ")}</> } as Row] : []),
      ];
      nodes.push({
        id: o.id, type: "evidence", column: 1 + depthOf(o.id), width: 236, label: `Evidence from ${src?.name ?? o.source}, ${when(o.recorded_at)}`,
        title: stamp(o.recorded_at), aside: <span className="node-aside">{o.observation}</span>, rows,
      });
    }
    const factNode = (f: LineageFact, type: "fact" | "conclusion"): BoardNode => {
      const rule = derives.find((d) => d.to === f.id)?.rule;
      const feeds = derives.some((d) => d.from === f.id);
      const status = f.status === "accepted" ? "Accepted" : f.status === "disputed" ? "Disputed" : "No value now";
      return {
        id: f.id, type, column: type === "fact" ? factCol : conclusionCol, width: 244, label: `${factLabel(f)}: ${factValue(f, many.has(f.attribute))}`,
        title: factLabel(f), aside: Object.keys(f.context).length ? <span className="node-aside">{ctx(f.context)}</span> : undefined,
        rows: [
          { kind: "in", socket: `>${f.id}`, tone: type === "fact" ? "support" : "derive", label: type === "fact" ? "evidence" : `premise · rule ${rule ?? ""}` },
          { kind: "value", content: <><Tip content={factValue(f, many.has(f.attribute))}><span className={`node-big${f.status === "disputed" ? " bad" : f.status === "unknown" ? " none" : ""}${factValue(f, many.has(f.attribute)).length > 14 ? " long" : ""}`}>{factValue(f, many.has(f.attribute))}</span></Tip><span className="node-status">{status}</span></> },
          ...(feeds ? [{ kind: "out", socket: `${f.id}>`, tone: "derive", label: "derives" } as Row] : []),
        ],
      };
    };
    for (const f of lineage.facts) nodes.push(factNode(f, "fact"));
    for (const f of lineage.conclusions) nodes.push(factNode(f, "conclusion"));

    const wires: Wire[] = [];
    for (const e of lineage.edges) {
      if (e.kind === "said") wires.push({ from: `${e.from}>`, to: `>${e.to}`, tone: "said", width: 1.75 });
      else if (e.kind === "states") wires.push({ from: `${e.from}>${e.claim}`, to: `>${e.to}`, tone: toneOfStatus(e.status ?? "") });
      else if (e.kind === "derives") wires.push({ from: `${e.from}>`, to: `>${e.to}`, tone: "derive" });
      else if (ids.has(e.to)) wires.push({ from: `${e.to}>ref`, to: `>${e.from}#${e.kind}`, tone: "link", width: 1.75 });
    }
    // Evidence columns are stacked first (oldest at the top); sources, facts and conclusions follow their wires.
    const evidenceCols = Array.from({ length: maxDepth + 1 }, (_, i) => 1 + i);
    return { nodes, wires, sequence: [...evidenceCols, 0, factCol, conclusionCol] };
  }, [lineage, many]);

  const inspector = <LineageInspector lineage={lineage} id={selected} many={many} onClose={() => onSelect(null)}
                                      onOpen={(f) => openFact({ entity: lineage.entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) })} />;
  return <Board nodes={nodes} wires={wires} sequence={sequence} gapX={80} transitive selected={selected} onSelect={onSelect}
                toolbar={toolbar} inspector={inspector} />;
}

/* ------------------------------------------------------------- inspector */
function Inspector({ title, sub, onClose, children }: { title: ReactNode; sub?: ReactNode; onClose?: () => void; children: ReactNode }) {
  return (
    <aside className="inspector">
      <div className="inspector-head">
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="inspector-title truncate">{title}</div>
          {sub && <div className="inspector-sub">{sub}</div>}
        </div>
        {onClose && <button className="icon-btn" onClick={onClose} aria-label="Clear selection"><X size={15} /></button>}
      </div>
      <div className="inspector-body">{children}</div>
    </aside>
  );
}

function LineageInspector({ lineage, id, many, onOpen, onClose }: { lineage: Lineage; id: string | null; many: Set<string>; onOpen: (f: LineageFact) => void; onClose: () => void }) {
  const source = id ? lineage.sources.find((s) => s.id === id) : null;
  const obs = id ? lineage.observations.find((o) => o.id === id) : null;
  const fact = id ? [...lineage.facts, ...lineage.conclusions].find((f) => f.id === id) : null;
  const nameOf = (obsId: string) => {
    const o = lineage.observations.find((x) => x.id === obsId);
    const s = o && lineage.sources.find((x) => x.id === `src:${o.source}`);
    return o ? `${s?.name ?? o.source}, ${short(o.recorded_at)}` : obsId;
  };

  if (source) {
    const given = lineage.edges.filter((e) => e.kind === "said" && e.from === source.id).map((e) => e.to);
    return (
      <Inspector title={source.name} sub={`${kindLabel(source.kind)} · weight ${source.authority}`} onClose={onClose}>
        <div className="kv-list">{given.map((g) => <div key={g}><span>{nameOf(g)}</span></div>)}</div>
      </Inspector>
    );
  }
  if (obs) {
    const src = lineage.sources.find((s) => s.id === `src:${obs.source}`);
    const claims = lineage.edges.filter((e) => e.kind === "states" && e.from === obs.id);
    const out = lineage.edges.filter((e) => e.from === obs.id && LINK_WORD[e.kind]);
    const inc = lineage.edges.filter((e) => e.to === obs.id && LINK_WORD[e.kind]);
    return (
      <Inspector title={src?.name ?? obs.source} sub={<>arrived {when(obs.recorded_at)} · <span className="mono">{obs.observation}</span></>} onClose={onClose}>
        {obs.text && <div className="quote-block">“{obs.text}”</div>}
        <div className="kv-list">
          {claims.map((c) => {
            const f = lineage.facts.find((x) => x.id === c.to);
            const s = STATUS[c.status ?? ""] ?? { label: c.status ?? "", tone: "mute" as Tone };
            return <div key={c.claim}><span>{f ? factLabel(f) : "Claim"}: <b>{value(c.value)}</b></span><Badge tone={s.tone}>{s.label}</Badge></div>;
          })}
          {out.map((e) => <div key={`o${e.to}`}><span className="muted">{LINK_WORD[e.kind][0]} {nameOf(e.to)}</span></div>)}
          {inc.map((e) => <div key={`i${e.from}`}><span className="muted">{LINK_WORD[e.kind][1]} {nameOf(e.from)}</span></div>)}
        </div>
      </Inspector>
    );
  }
  if (fact) {
    const derived = lineage.conclusions.some((c) => c.id === fact.id);
    const premise = lineage.edges.find((e) => e.kind === "derives" && e.to === fact.id);
    const evidence = lineage.edges.filter((e) => e.kind === "states" && e.to === fact.id).length;
    return (
      <Inspector title={factLabel(fact)} sub={Object.keys(fact.context).length ? ctx(fact.context) : derived ? "Conclusion" : "Fact"} onClose={onClose}>
        <div className={`inspector-value${fact.status === "disputed" ? " bad" : fact.status === "unknown" ? " none" : ""}`}>{factValue(fact, many.has(fact.attribute))}</div>
        <p className="muted small">
          {derived ? `Worked out by rule ${premise?.rule ?? ""} from ${attr(lineage.facts.find((f) => f.id === premise?.from)?.attribute ?? "")}.${fact.status === "unknown" ? " The rule gives no value for the current premise." : ""}`
                   : `${evidence} piece${evidence === 1 ? "" : "s"} of evidence; ${STATUS[fact.status]?.label.toLowerCase() ?? fact.status}.`}
        </p>
        <Button size="sm" variant="primary" onClick={() => onOpen(fact)}>Open in Facts <ArrowUpRight size={14} /></Button>
      </Inspector>
    );
  }
  return null;
}
