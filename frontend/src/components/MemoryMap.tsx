// The memory map, memory by memory: every fact the memory holds now (saved, or disputed) and every claim in another
// state (planned, pending, needs context, hypothetical, rejected, overruled, corrected, withdrawn, a side of a
// dispute, a past value), in named, tinted frames grouped the way the domain pack groups subjects. Within a frame each
// fact stands right of the claims about it, wired in; a claim with no fact of its own stands alone. Sources have a
// frame of their own, coloured as in the overview's chart: hover one to trace everything it said.
import { ArrowUpRight, X } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import type { Catalog, MapFact, MapItem, MemoryMap as MapData } from "../api";
import { attr, ctx, nameOf, num, stamp, summary, typeLabel, typeRank, value } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { kindLabel, SourceIcon } from "../ui/brand";
import { Button } from "../ui/kit";
import { FRAME_GAP, FRAME_HEAD, FRAME_PAD, NODE_H, NODE_W, NodeScene, ROW_GAP, type Layout, type Link, type MFrame, type MNode } from "./MapBoard";

/* ----------------------------------------------------------------- states */
export const STATES: Record<string, { label: string; color: string; note: string }> = {
  saved: { label: "Saved", color: "--t-green", note: "Held now, backed by sources strong enough to decide" },
  disputed: { label: "Disputed", color: "--t-red", note: "Sources of equal weight disagree; the memory holds both sides" },
  planned: { label: "Planned", color: "--t-blue", note: "Announced for later: kept as a plan, not as a fact" },
  pending: { label: "Pending", color: "--t-amber", note: "Too weak to decide alone: waits for a stronger source" },
  needs_context: { label: "Needs context", color: "--t-lime", note: "Does not say which case it means (a backend, a model)" },
  hypothetical: { label: "Hypothetical", color: "--t-pink", note: "A what-if: never becomes a fact" },
  past: { label: "Past value", color: "--t-teal", note: "Held before the current value replaced it" },
  corrected: { label: "Corrected", color: "--t-violet", note: "Amended by the source that said it" },
  withdrawn: { label: "Withdrawn", color: "--t-slate", note: "Taken back by its source (a revert, a retraction)" },
  overruled: { label: "Overruled", color: "--t-orange", note: "Outweighed by a stronger source" },
  rejected: { label: "Rejected", color: "--t-gray", note: "From a source below the weight that counts" },
};
const ORDER = Object.keys(STATES);
const CAT = ["--cat-1", "--cat-2", "--cat-3", "--cat-4", "--cat-5", "--cat-6", "--cat-7", "--cat-8"];
/** A source's colour, as in the overview's chart: by evidence over the memory's life, eight hues, then grey. */
export function sourceColors(sources: { id: string; observations: number }[]): Map<string, string> {
  const ranked = [...sources].sort((a, b) => b.observations - a.observations || a.id.localeCompare(b.id));
  return new Map(ranked.map((s, i) => [s.id, i < 8 && s.observations > 0 ? CAT[i] : "--cat-other"]));
}

/* ----------------------------------------------------------------- words */
const shownValue = (v: unknown) => (typeof v === "number" ? num(v) : value(v));
function factLine(f: MapFact): string {
  const v = f.status === "disputed" ? f.alternatives.map(shownValue).join(" or ") : shownValue(f.value);
  return `${attr(f.attribute)}: ${v}`;
}
const hasContext = (c: Record<string, string>) => Object.keys(c).length > 0;
/** What a memory is about, in a node header: the member, else the context, else the subject or the attribute. */
function titleOf(m: { entity: string; attribute: string; context: Record<string, string>; member?: string }, shared: boolean): string {
  if (m.member) return m.member;
  if (hasContext(m.context)) return ctx(m.context);
  return shared ? nameOf(m.entity) : attr(m.attribute);
}
const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const dayOf = (iso: string | null | undefined) => (iso ? DAY.format(new Date(iso)) : "—");

/* ----------------------------------------------------------------- layout */
const WIRE_GAP = 72, ITEM_GAP = 16, LANE_GAP = 84, ITEM_ROWS = 10, BLOCK_GAP = ROW_GAP * 2, SOURCE_GAP = 56;
type Block = { w: number; h: number; place: (x: number, y: number) => void };
export type MemoryLayout = Layout & { counts: Map<string, number>; facts: Map<string, MapFact>; items: Map<string, MapItem>; colors: Map<string, string> };

const namespace = (entity: string) => (entity.includes("/") ? entity.split("/")[0] : entity.includes(".") ? entity.split(".")[0] : "");

export function buildMemoryLayout(catalog: Catalog, data: MapData): MemoryLayout {
  const spec = catalog.domain.map ?? { frame_type: null, frame_by: {}, columns: [], shared: [], headline: {} };
  const typeOf = new Map(data.subjects.map((s) => [s.entity, s.type ?? ""]));
  for (const s of catalog.subjects) if (!typeOf.has(s.entity)) typeOf.set(s.entity, s.type ?? "");
  const nsSize = new Map<string, number>();
  for (const [e, t] of typeOf) if (spec.frame_by[t] === "prefix") nsSize.set(namespace(e), (nsSize.get(namespace(e)) ?? 0) + 1);
  const frameOf = (entity: string): string => {
    const type = typeOf.get(entity) ?? "";
    if (spec.frame_type && type === spec.frame_type) return `team:${entity}`;
    if (spec.frame_by[type] === "prefix") {
      const ns = namespace(entity);
      if (ns && (entity.includes("/") || (nsSize.get(ns) ?? 0) >= 6)) return `ns:${ns}`;
    }
    const group = Object.entries(spec.groups ?? {}).find(([, types]) => types.includes(type));
    return group ? `group:${group[0]}` : `type:${type}`;
  };
  const colors = sourceColors(data.sources);
  const sourceName = new Map(data.sources.map((s) => [s.id, s.name]));
  const facts = new Map(data.facts.map((f) => [f.id, f]));
  const items = new Map(data.items.map((i) => [i.id, i]));
  const about = new Map<string, MapItem[]>();
  const loose = new Map<string, MapItem[]>();
  for (const i of data.items) {
    if (i.fact && facts.has(i.fact)) about.set(i.fact, [...(about.get(i.fact) ?? []), i]);
    else loose.set(i.entity, [...(loose.get(i.entity) ?? []), i]);
  }
  const subjectsOf = new Map<string, string[]>();
  for (const e of new Set([...data.facts.map((f) => f.entity), ...data.items.map((i) => i.entity)])) {
    const fr = frameOf(e);
    subjectsOf.set(fr, [...(subjectsOf.get(fr) ?? []), e]);
  }
  const counts = new Map<string, number>();
  const nodes: MNode[] = [], rels: Link[] = [], trace = new Map<string, Link[]>();
  const addTrace = (l: Link) => {
    trace.set(l.from, [...(trace.get(l.from) ?? []), l]);
    trace.set(l.to, [...(trace.get(l.to) ?? []), l]);
  };
  const rank = new Map(catalog.attributes.map((a, i) => [a.name, i]));

  // one frame's nodes, packed into lanes; positions relative to the frame
  const frames: (MFrame & { members: MNode[] })[] = [];
  const frameRank = (id: string) => (id.startsWith("src:") ? -1 : id.startsWith("team:") ? 0 : id.startsWith("ns:") ? 1 : id.startsWith("group:") ? 3 : 2);
  const tintOf = (id: string) => (id.startsWith("src:") ? undefined : id.startsWith("team:") ? "--t-blue" : id.startsWith("ns:") ? "--t-violet"
    : id.startsWith("group:") ? "--t-amber" : "--t-teal");
  for (const [frameId, entities] of subjectsOf) {
    const shared = entities.length > 1;
    const members: MNode[] = [];
    const tally = new Map<string, number>();
    const memo = (n: MNode) => { members.push(n); tally.set(n.state!, (tally.get(n.state!) ?? 0) + 1); counts.set(n.state!, (counts.get(n.state!) ?? 0) + 1); return n; };
    const itemNode = (i: MapItem): MNode => memo({
      id: `c:${i.id}`, name: titleOf(i, shared), type: typeOf.get(i.entity) ?? "", frame: frameId, x: 0, y: 0, w: NODE_W, h: NODE_H,
      lines: [`${STATES[i.state]?.label ?? i.state} · ${i.member && typeof i.value === "boolean" ? value(i.value) : shownValue(i.value)}`,
              `${sourceName.get(i.source) ?? i.source} · ${dayOf(i.recorded_at)}`],
      tone: i.state === "needs_context" ? "warn" : "", color: STATES[i.state]?.color, state: i.state, label: STATES[i.state]?.label,
      search: `${titleOf(i, true)} ${nameOf(i.entity)} ${attr(i.attribute)} ${STATES[i.state]?.label} ${sourceName.get(i.source)} ${i.text}`,
    });
    const factNode = (f: MapFact): MNode => {
      const state = f.status === "disputed" ? "disputed" : "saved";
      return memo({
        id: `f:${f.id}`, name: titleOf(f, shared), type: typeOf.get(f.entity) ?? "", frame: frameId, x: 0, y: 0, w: NODE_W, h: NODE_H,
        lines: [factLine(f), `${f.sources.length} source${f.sources.length === 1 ? "" : "s"} · since ${dayOf(f.since ?? f.first_recorded)}`],
        tone: f.status === "disputed" ? "bad" : "", color: STATES[state].color, state, label: STATES[state].label,
        search: `${titleOf(f, true)} ${nameOf(f.entity)} ${attr(f.attribute)} ${STATES[state].label} ${factLine(f)}`,
      });
    };
    const blocks: Block[] = [];
    const solos: MNode[] = [];
    const sortedEntities = [...entities].sort((a, b) => nameOf(a).localeCompare(nameOf(b), "en", { numeric: true }));
    for (const e of sortedEntities) {
      const own = data.facts.filter((f) => f.entity === e)
        .sort((a, b) => (rank.get(a.attribute) ?? 99) - (rank.get(b.attribute) ?? 99) || (a.first_recorded ?? "").localeCompare(b.first_recorded ?? ""));
      for (const f of own) {
        const fn = factNode(f);
        const its = (about.get(f.id) ?? []).sort((a, b) => a.recorded_at.localeCompare(b.recorded_at)).map(itemNode);
        for (const it of its) {
          const i = items.get(it.id.slice(2))!;
          rels.push({ from: it.id, to: fn.id, relation: i.state, color: STATES[i.state]?.color, attribute: i.attribute });
        }
        if (!its.length) { solos.push(fn); continue; }
        const cols = Math.ceil(its.length / ITEM_ROWS), rows = Math.ceil(its.length / cols);
        const h = rows * (NODE_H + ROW_GAP) - ROW_GAP;
        const factX = cols * (NODE_W + ITEM_GAP) - ITEM_GAP + WIRE_GAP;
        blocks.push({
          w: factX + NODE_W, h,
          place: (x, y) => {
            its.forEach((n, k) => { n.x = x + Math.floor(k / rows) * (NODE_W + ITEM_GAP); n.y = y + (k % rows) * (NODE_H + ROW_GAP); });
            fn.x = x + factX; fn.y = y + (h - NODE_H) / 2;
          },
        });
      }
      for (const i of (loose.get(e) ?? []).sort((a, b) => a.recorded_at.localeCompare(b.recorded_at))) solos.push(itemNode(i));
    }
    // facts with nothing else said about them, and claims with no fact of their own: two to a row
    for (let k = 0; k < solos.length; k += 2) {
      const pair = solos.slice(k, k + 2);
      blocks.push({ w: 2 * NODE_W + WIRE_GAP, h: NODE_H, place: (x, y) => pair.forEach((n, j) => { n.x = x + j * (NODE_W + WIRE_GAP); n.y = y; }) });
    }
    const area = blocks.reduce((a, b) => a + (b.w + LANE_GAP) * (b.h + BLOCK_GAP), 0);
    const limit = Math.max(...blocks.map((b) => b.h), Math.sqrt(area * 0.8));
    let x = 0, y = 0, laneW = 0, width = 0, height = 0;
    for (const b of blocks) {
      if (y > 0 && y + b.h > limit) { x += laneW + LANE_GAP; y = 0; laneW = 0; }
      b.place(FRAME_PAD + x, FRAME_HEAD + y);
      y += b.h + BLOCK_GAP;
      laneW = Math.max(laneW, b.w);
      width = Math.max(width, x + laneW);
      height = Math.max(height, y - BLOCK_GAP);
    }
    const kind = frameId.slice(0, frameId.indexOf(":")), key = frameId.slice(frameId.indexOf(":") + 1);
    const title = kind === "team" ? nameOf(key) : kind === "ns" || kind === "group" ? key : typeLabel(key);
    const sub = [...tally.entries()].sort((a, b) => ORDER.indexOf(a[0]) - ORDER.indexOf(b[0]))
      .map(([st, n]) => `${num(n)} ${STATES[st]?.label.toLowerCase() ?? st}`).join(" · ");
    frames.push({ id: frameId, title, sub, x: 0, y: 0, w: width + 2 * FRAME_PAD, h: FRAME_HEAD + height + FRAME_PAD, tint: tintOf(frameId), members });
  }

  // sources: their own frame, first; each traces what it said
  const said = new Map<string, number>(), kept = new Map<string, number>();
  for (const i of data.items) said.set(i.source, (said.get(i.source) ?? 0) + 1);
  for (const f of data.facts) for (const s of f.sources) kept.set(s, (kept.get(s) ?? 0) + 1);
  const srcNodes: MNode[] = [...data.sources].sort((a, b) => b.authority - a.authority || a.name.localeCompare(b.name)).map((s, k) => ({
    id: `s:${s.id}`, name: s.name, type: "source", frame: "src:sources", x: FRAME_PAD, y: FRAME_HEAD + k * (NODE_H + SOURCE_GAP), w: NODE_W, h: NODE_H,
    lines: [`${kindLabel(s.kind)} · weight ${s.authority}`, `${num(kept.get(s.id) ?? 0)} facts · ${num(said.get(s.id) ?? 0)} other claims`],
    tone: "", color: colors.get(s.id), label: "Source", search: `${s.name} ${kindLabel(s.kind)} source`,
  }));
  frames.push({ id: "src:sources", title: "Sources", sub: "hover one to trace it", x: 0, y: 0, w: NODE_W + 2 * FRAME_PAD,
                h: FRAME_HEAD + srcNodes.length * (NODE_H + SOURCE_GAP) - SOURCE_GAP + FRAME_PAD, members: srcNodes });
  for (const f of data.facts) for (const s of f.sources) addTrace({ from: `s:${s}`, to: `f:${f.id}`, relation: "said", color: colors.get(s) });
  for (const i of data.items) addTrace({ from: `s:${i.source}`, to: `c:${i.id}`, relation: "said", color: colors.get(i.source) });
  // a corrected claim also points at the fact its correction is about, wherever that is
  for (const i of data.items) if (i.corrected_to && facts.has(i.corrected_to)) {
    rels.push({ from: `c:${i.id}`, to: `f:${i.corrected_to}`, relation: "corrected", color: STATES.corrected.color, attribute: i.attribute });
  }

  // frames packed onto a skyline (each where it sits lowest), about twice as wide as tall overall, in the pack's
  // order; the sources stand in a column of their own on the left, where the wires they trace start
  frames.sort((a, b) => frameRank(a.id) - frameRank(b.id) || (frameRank(a.id) === 1 ? b.members.length - a.members.length : 0)
    || typeRank(a.id) - typeRank(b.id) || a.title.localeCompare(b.title));
  const sourcesFrame = frames.find((f) => f.id === "src:sources")!;
  const rest = frames.filter((f) => f !== sourcesFrame);
  const area = rest.reduce((a, f) => a + (f.w + FRAME_GAP) * (f.h + FRAME_GAP), 0);
  skyline(rest, Math.max(Math.sqrt(area * 1.9), Math.max(...rest.map((f) => f.w))), FRAME_GAP);
  for (const f of rest) f.x += sourcesFrame.w + FRAME_GAP * 1.6;
  for (const f of frames) for (const n of f.members) { n.x += f.x; n.y += f.y; nodes.push(n); }
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const out = new Map<string, Link[]>(), inn = new Map<string, Link[]>();
  for (const r of rels) {
    out.set(r.from, [...(out.get(r.from) ?? []), r]);
    inn.set(r.to, [...(inn.get(r.to) ?? []), r]);
  }
  const bounds = { x: 0, y: 0, w: Math.max(...frames.map((f) => f.x + f.w)), h: Math.max(...frames.map((f) => f.y + f.h)) };
  return { nodes, frames, byId, rels, out, inn, bounds, trace, counts, facts, items, colors };
}

/** Place frames left to right, each at the lowest height where it fits within `width`. */
function skyline(frames: MFrame[], width: number, gap: number) {
  let sky = [{ x: 0, w: width, y: 0 }];
  for (const f of frames) {
    let best: { x: number; y: number } | null = null;
    for (const seg of sky) {
      if (seg.x > 0 && seg.x + f.w > width) continue;
      let y = 0;
      for (const s of sky) if (s.x < seg.x + f.w && s.x + s.w > seg.x) y = Math.max(y, s.y);
      if (!best || y < best.y - 1 || (Math.abs(y - best.y) <= 1 && seg.x < best.x)) best = { x: seg.x, y };
    }
    f.x = best!.x; f.y = best!.y;
    const x0 = f.x, x1 = f.x + f.w + gap, top = f.y + f.h + gap;
    const next: typeof sky = [];
    for (const s of sky) {
      if (s.x + s.w <= x0 || s.x >= x1) { next.push(s); continue; }
      if (s.x < x0) next.push({ x: s.x, w: x0 - s.x, y: s.y });
      if (s.x + s.w > x1) next.push({ x: x1, w: s.x + s.w - x1, y: s.y });
    }
    next.push({ x: x0, w: x1 - x0, y: top });
    sky = next.sort((a, b) => a.x - b.x);
  }
}

/* ----------------------------------------------------------------- the scene */
export function MemoryMap({ catalog, data, toolbar, onOpenLineage }: {
  catalog: Catalog; data: MapData; toolbar: ReactNode; onOpenLineage: (entity: string) => void;
}) {
  const { openFact } = useMesh();
  const L = useMemo(() => buildMemoryLayout(catalog, data), [catalog, data]);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const chips = useMemo(() => ORDER.filter((s) => L.counts.get(s))
    .map((s) => ({ id: s, label: STATES[s].label, color: STATES[s].color, count: L.counts.get(s)! })), [L]);
  const toggle = (k: string) => setHidden((h) => { const n = new Set(h); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const open = (n: MNode) => {
    const m = n.id.startsWith("f:") ? L.facts.get(n.id.slice(2)) : n.id.startsWith("c:") ? L.items.get(n.id.slice(2)) : null;
    if (m) openFact({ entity: m.entity, attribute: m.attribute, context: m.context, ...(m.member ? { member: m.member } : {}) });
  };
  return (
    <NodeScene layout={L} toolbar={toolbar} chips={chips} hidden={hidden} onToggle={toggle} noun="memories" onOpen={open}
               inspector={(node, close, focusOn) => (
                 <MemoryInspector node={node} layout={L} data={data} onClose={close} onFocus={focusOn} onOpen={open} onOpenLineage={onOpenLineage} />
               )}
               tip={(n) => {
                 const st = n.state ? STATES[n.state] : null;
                 return (
                   <>
                     <div className="map-tip-title">{n.name}</div>
                     <div className="faint small">{st ? st.label : "Source"} · {L.frames.find((f) => f.id === n.frame)?.title}</div>
                     {n.lines.map((l, i) => <div key={i} className="small">{l}</div>)}
                   </>
                 );
               }} />
  );
}

/* ----------------------------------------------------------------- inspector */
function StateBadge({ state }: { state: string }) {
  const st = STATES[state];
  return <span className="state-badge"><i style={{ background: `var(${st?.color ?? "--t-gray"})` }} />{st?.label ?? state}</span>;
}

function MemoryInspector({ node, layout: L, data, onClose, onFocus, onOpen, onOpenLineage }: {
  node: MNode; layout: MemoryLayout; data: MapData; onClose: () => void; onFocus: (id: string) => void;
  onOpen: (n: MNode) => void; onOpenLineage: (entity: string) => void;
}) {
  const frame = L.frames.find((f) => f.id === node.frame)?.title;
  const source = (id: string) => data.sources.find((s) => s.id === id);
  let body: ReactNode = null, entity: string | null = null;
  if (node.id.startsWith("s:")) {
    const s = source(node.id.slice(2))!;
    const by = new Map<string, number>();
    for (const i of data.items) if (i.source === s.id) by.set(i.state, (by.get(i.state) ?? 0) + 1);
    const facts = data.facts.filter((f) => f.sources.includes(s.id)).length;
    if (facts) by.set("saved", facts);
    const total = [...by.values()].reduce((a, b) => a + b, 0);
    body = (
      <>
        <div className="kv-list">
          <div><span className="muted">Kind</span><b><SourceIcon kind={s.kind} size={13} /> {kindLabel(s.kind)}</b></div>
          <div><span className="muted">Weight</span><b className="num">{s.authority}</b></div>
          <div><span className="muted">Observations</span><b className="num">{num(s.observations)}</b></div>
        </div>
        <div className="props-sub">What became of what it said</div>
        <div className="state-bars">
          {ORDER.filter((st) => by.get(st)).map((st) => (
            <div key={st} className="state-bar"><StateBadge state={st} /><span className="state-track"><span style={{ width: `${(by.get(st)! / total) * 100}%`, background: `var(${STATES[st].color})` }} /></span><b className="num">{num(by.get(st)!)}</b></div>
          ))}
        </div>
      </>
    );
  } else if (node.id.startsWith("f:")) {
    const f = L.facts.get(node.id.slice(2))!;
    entity = f.entity;
    const its = (L.inn.get(node.id) ?? []).map((r) => L.byId.get(r.from)!).filter(Boolean);
    body = (
      <>
        <div className="kv-list">
          <div><span className="muted">Subject</span><b className="truncate">{nameOf(f.entity)}</b></div>
          <div><span className="muted">{attr(f.attribute)}</span><b className={f.status === "disputed" ? "bad-text" : ""}>{f.status === "disputed" ? f.alternatives.map(shownValue).join(" or ") : shownValue(f.value)}</b></div>
          {hasContext(f.context) && <div><span className="muted">Context</span><b className="truncate">{ctx(f.context)}</b></div>}
          <div><span className="muted">Holds since</span><b>{dayOf(f.since)}</b></div>
        </div>
        <div className="props-sub">Sources <span className="faint num">{f.sources.length}</span></div>
        <div className="map-rel-items">
          {f.sources.map((s) => <button key={s} className="chip map-rel-chip" onClick={() => onFocus(`s:${s}`)}><i className="chip-dot" style={{ background: `var(${L.colors.get(s)})` }} />{source(s)?.name ?? s}</button>)}
        </div>
        {its.length > 0 && (
          <>
            <div className="props-sub">Also said about it <span className="faint num">{its.length}</span></div>
            <div className="mem-list">
              {its.slice(0, 8).map((n) => (
                <button key={n.id} className="mem-row" onClick={() => onFocus(n.id)}>
                  <i style={{ background: `var(${n.color})` }} /><span className="truncate">{n.lines[0]}</span><span className="faint truncate">{n.lines[1]}</span>
                </button>
              ))}
              {its.length > 8 && <span className="faint small">+{its.length - 8} more</span>}
            </div>
          </>
        )}
      </>
    );
  } else {
    const i = L.items.get(node.id.slice(2))!;
    entity = i.entity;
    const s = source(i.source);
    body = (
      <>
        <p className="state-note">{STATES[i.state]?.note}</p>
        <div className="kv-list">
          <div><span className="muted">Subject</span><b className="truncate">{nameOf(i.entity)}</b></div>
          <div><span className="muted">{attr(i.attribute)}</span><b>{i.member && typeof i.value === "boolean" ? value(i.value) : shownValue(i.value)}</b></div>
          {hasContext(i.context) && <div><span className="muted">Context</span><b className="truncate">{ctx(i.context)}</b></div>}
          <div><span className="muted">Source</span><b className="truncate"><i className="chip-dot" style={{ background: `var(${L.colors.get(i.source)})` }} />{s?.name ?? i.source}<span className="faint"> · {s?.authority}</span></b></div>
          <div><span className="muted">Recorded</span><b>{stamp(i.recorded_at)}</b></div>
        </div>
        {i.reason && !["corrected", "withdrawn"].includes(i.state) && (
          <div className="state-reason">{summary(i.reason).replace(/\s*\b(?:in|by)\s+[A-Z]\d{3,}\b/g, "").replace(/\b[A-Z]\d{3,}\b/g, "a later report")}</div>
        )}
        {i.text && <blockquote className="quote-block">{i.text}</blockquote>}
        <div className="row" style={{ flexWrap: "wrap" }}>
          {i.fact && L.byId.has(`f:${i.fact}`) && <Button size="sm" variant="secondary" onClick={() => onFocus(`f:${i.fact}`)}>The fact it is about</Button>}
          {i.corrected_to && L.byId.has(`f:${i.corrected_to}`) && <Button size="sm" variant="secondary" onClick={() => onFocus(`f:${i.corrected_to}`)}>What it was corrected to</Button>}
        </div>
      </>
    );
  }
  return (
    <aside className="inspector map-inspector">
      <div className="inspector-head">
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="inspector-title truncate">{node.name}</div>
          <div className="inspector-sub">{node.state ? <StateBadge state={node.state} /> : "Source"} · {frame}</div>
        </div>
        <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={15} /></button>
      </div>
      <div className="inspector-body">
        {body}
        {entity && (
          <div className="row">
            <Button size="sm" variant="primary" onClick={() => onOpen(node)}>Open in Facts <ArrowUpRight size={14} /></Button>
            <Button size="sm" variant="secondary" onClick={() => onOpenLineage(entity!)}>Lineage</Button>
          </div>
        )}
      </div>
    </aside>
  );
}
