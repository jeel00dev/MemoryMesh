// The memory map: a node scene in the manner of a large Blender node tree, drawn on one canvas so a thousand
// nodes and their noodles stay smooth: far out, nodes are plain tiles and frames are labelled regions; closer in,
// nodes gain their text. Two scenes use it:
//   - subjects (MapBoard): every subject and every link between subjects; frames group subjects by team, by
//     namespace or by kind, as the domain pack says; noodles are the links the memory holds now, coloured by kind.
//   - memories (MemoryMap, components/MemoryMap.tsx): every fact the memory holds and every claim in another state.
// Hover traces a node's links; click opens the inspector; search jumps to any node; chips filter what is drawn.
import { Maximize2, Minus, Plus, Search, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent, type ReactNode } from "react";
import { ArrowUpRight } from "lucide-react";
import type { Catalog, CatalogFact, MemoryGraph } from "../api";
import { attr, ctx, nameOf, num, typeLabel, typeRank, value } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { Button, Tip } from "../ui/kit";

export type Tone = "" | "warn" | "bad";
export type MNode = {
  id: string; name: string; type: string; frame: string; x: number; y: number; w: number; h: number; lines: string[]; tone: Tone;
  /** a CSS colour variable for the header (memory nodes, whose header is tinted) or the dot (subjects) */
  color?: string; state?: string; label?: string; search?: string;
};
export type MFrame = { id: string; title: string; sub: string; x: number; y: number; w: number; h: number; tint?: string };
export type Link = { from: string; to: string; relation: string; attribute?: string; value?: unknown; contexts?: Record<string, string>[];
                     /** a CSS colour variable; otherwise the relation's colour */
                     color?: string };
export type Layout = {
  nodes: MNode[]; frames: MFrame[]; byId: Map<string, MNode>; rels: Link[];
  out: Map<string, Link[]>; inn: Map<string, Link[]>; bounds: { x: number; y: number; w: number; h: number };
  /** wires drawn only while one of their ends is traced (a source's many claims) */
  trace: Map<string, Link[]>;
};
export type Chip = { id: string; label: string; color: string; count: number };
type View = { x: number; y: number; k: number };

export const NODE_W = 200, HEAD = 22, LINE = 14, NODE_H = HEAD + 8 + 2 * LINE + 6, COL_GAP = 40, ROW_GAP = 12;
export const FRAME_PAD = 24, FRAME_HEAD = 48, FRAME_GAP = 110, BASE_ROWS = 14;
const DETAIL = 0.34; // below this zoom nodes are drawn as tiles, without text

/* ----------------------------------------------------------------- colours: kinds and links, from the five families */
export const TYPE_VAR: Record<string, string> = {
  team: "--yellow", person: "--gray-1", service: "--purple", api: "--green-2", datastore: "--green", topic: "--yellow-2",
  library: "--purple-2", advisory: "--red", image: "--purple", cluster: "--orange", region: "--orange", flag: "--red-2",
  alert: "--orange-2", incident: "--red", campaign: "--orange", op: "--purple", bug: "--red", issue: "--purple-2",
  patch: "--green", build: "--orange-2", environment: "--green-2", repository: "--gray-1", server: "--purple",
};
export const REL_VAR: Record<string, string> = {
  ownership: "--gray-1", dependency: "--purple", provides: "--green-2", data: "--green", supply: "--purple-2", runtime: "--orange",
  security: "--red", incident: "--orange-2", gates: "--red-2", watches: "--orange-2", checked: "--gray-2", finding: "--red",
  duplicate: "--purple-2", filed: "--purple", fixes: "--green", link: "--gray-1",
};
const REL_LABEL: Record<string, string> = {
  ownership: "Ownership", dependency: "Calls", provides: "Provides", data: "Data", supply: "Libraries", runtime: "Runs on",
  security: "Vulnerable", incident: "Incidents", gates: "Flags", watches: "Alerts", checked: "Checked by", finding: "Findings",
  duplicate: "Duplicates", filed: "Filed as", fixes: "Fixes", link: "Links",
};
/** The five colours (yellow, red, orange, purple, green), two steps each, and three greys: all the map may use. */
export const FAMILY = ["--green", "--green-2", "--yellow", "--yellow-2", "--orange", "--orange-2", "--red", "--red-2", "--purple",
                       "--purple-2", "--gray-1", "--gray-2", "--gray-3"];
export type Palette = Record<string, string>;
export function readPalette(): Palette {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string) => css.getPropertyValue(name).trim();
  const names = ["--board", "--board-dot", "--node-body", "--node-head", "--line", "--line-strong", "--text", "--text-2", "--text-3",
                 "--glow", "--warn", "--bad", "--frame-fill", "--frame-line", ...FAMILY, "--cat-1", "--cat-2", "--cat-3", "--cat-4",
                 "--cat-5", "--cat-6", "--cat-other", ...new Set([...Object.values(TYPE_VAR), ...Object.values(REL_VAR)])];
  return Object.fromEntries(names.map((n) => [n, v(n)]));
}

/* ----------------------------------------------------------------- layout */
const SEVERITY = ["mismatch", "new bug", "known issue", "minor", "fixed on nightly", "harness artifact", "accuracy only", "errors", "not a bug", "clean"];

function headline(catalog: Catalog, facts: CatalogFact[], attributes: string[]): string[] {
  const refOf = new Map(catalog.attributes.map((a) => [a.name, a]));
  const out: string[] = [];
  for (const name of attributes) {
    const mine = facts.filter((f) => f.attribute === name && !f.member);
    if (!mine.length) continue;
    const spec = refOf.get(name);
    const show = (f: CatalogFact) => f.status === "disputed" ? f.alternatives.map(value).join(" / ")
      : f.status === "unknown" ? "—" : spec?.ref && typeof f.value === "string" ? nameOf(f.value) : value(f.value);
    if (mine.length > 1 && spec?.scope_refs && Object.keys(spec.scope_refs).length) {
      // one verdict per campaign: the worst, and how many campaigns looked
      const worst = [...mine].sort((a, b) => SEVERITY.indexOf(String(a.value)) - SEVERITY.indexOf(String(b.value)))[0];
      out.push(`${show(worst)} · ${mine.length} checks`);
      continue;
    }
    const preferred = mine.find((f) => f.context.env === "prod" && (!f.context.region || f.context.region === "us-east-1"))
      ?? mine.find((f) => f.context.env === "prod") ?? mine[0];
    out.push(show(preferred));
  }
  return out.slice(0, 2);
}

export function buildLayout(catalog: Catalog, graph: MemoryGraph, flagged: Map<string, Tone>): Layout {
  const spec = catalog.domain.map ?? { frame_type: null, frame_by: {}, columns: [], shared: [], headline: {} };
  const subjects = [...catalog.subjects];
  const known = new Set(subjects.map((s) => s.entity));
  for (const s of graph.subjects) if (!known.has(s.entity)) subjects.push({ entity: s.entity, name: s.name, type: s.type, facts: [] });
  const typeOf = new Map(subjects.map((s) => [s.entity, s.type ?? ""]));
  const rels: Link[] = graph.relations.filter((r) => typeOf.has(r.from) && typeOf.has(r.to));
  const out = new Map<string, Link[]>(), inn = new Map<string, Link[]>();
  for (const r of rels) {
    out.set(r.from, [...(out.get(r.from) ?? []), r]);
    inn.set(r.to, [...(inn.get(r.to) ?? []), r]);
  }
  // A namespace is the id's leading segment ("linalg", "nn.functional", "torch.ops"); small ones fold into the main frame.
  const namespace = (entity: string) => {
    const parts = entity.split(".");
    if (parts.length < 2) return "";
    return parts[0] === "nn" || parts[0] === "torch" ? parts.slice(0, 2).join(".") : parts[0];
  };
  const nsSize = new Map<string, number>();
  for (const s of subjects) if (spec.frame_by[s.type ?? ""] === "prefix") nsSize.set(namespace(s.entity), (nsSize.get(namespace(s.entity)) ?? 0) + 1);
  const frameOf = (entity: string, type: string): string => {
    if (spec.frame_type && type === spec.frame_type) return `team:${entity}`;
    const by = spec.frame_by[type];
    if (by === "prefix") {
      const ns = namespace(entity);
      return `ns:${ns && (nsSize.get(ns) ?? 0) >= 6 ? ns : "torch"}`;
    }
    if (Array.isArray(by) && spec.frame_type) {
      let cur = entity;
      for (const a of by) {
        const r = (out.get(cur) ?? []).find((x) => x.attribute === a);
        if (!r) { cur = ""; break; }
        cur = r.to;
      }
      if (cur && typeOf.get(cur) === spec.frame_type) return `team:${cur}`;
    }
    const group = Object.entries(spec.groups ?? {}).find(([, types]) => types.includes(type));
    return group ? `group:${group[0]}` : `type:${type}`;
  };

  // nodes, grouped by frame
  const groups = new Map<string, MNode[]>();
  for (const s of subjects) {
    const type = s.type ?? "";
    const frame = frameOf(s.entity, type);
    const node: MNode = { id: s.entity, name: s.name, type, frame, x: 0, y: 0, w: NODE_W, h: NODE_H,
                          lines: headline(catalog, s.facts, spec.headline[type] ?? []), tone: flagged.get(s.entity) ?? "" };
    groups.set(frame, [...(groups.get(frame) ?? []), node]);
  }
  const colOrder = (t: string) => { const i = spec.columns.indexOf(t); return i < 0 ? 100 + typeRank(t) : i; };
  const frameRank = (id: string) => {
    if (id.startsWith("team:")) return 0;
    if (id.startsWith("ns:")) return 1;
    if (id.startsWith("group:")) return 90;
    const t = id.slice(5); const i = spec.shared.indexOf(t);
    return 2 + (i < 0 ? 50 + typeRank(t) : i);
  };
  const frameIds = [...groups.keys()].sort((a, b) => frameRank(a) - frameRank(b)
    || (a.startsWith("ns:") ? (groups.get(b)!.length - groups.get(a)!.length) : 0)
    || nameOf(a.slice(a.indexOf(":") + 1)).localeCompare(nameOf(b.slice(b.indexOf(":") + 1))));

  // each frame: its kinds left to right in the pack's order; long columns wrap so frames stay roughly square
  const frames: MFrame[] = [];
  for (const id of frameIds) {
    const members = groups.get(id)!;
    const byType = new Map<string, MNode[]>();
    for (const n of members) byType.set(n.type, [...(byType.get(n.type) ?? []), n]);
    const types = [...byType.keys()].sort((a, b) => colOrder(a) - colOrder(b));
    const biggest = Math.max(...[...byType.values()].map((l) => l.length));
    const rows = biggest > 3 * BASE_ROWS ? Math.ceil(Math.sqrt((biggest * NODE_W) / NODE_H) * 0.9) : BASE_ROWS;
    let x = FRAME_PAD, height = 0;
    for (const t of types) {
      const list = byType.get(t)!.sort((a, b) => a.name.localeCompare(b.name, "en", { numeric: true }));
      for (let i = 0; i < list.length; i++) {
        const col = Math.floor(i / rows), row = i % rows;
        list[i].x = x + col * (NODE_W + COL_GAP);
        list[i].y = FRAME_HEAD + row * (NODE_H + ROW_GAP);
        height = Math.max(height, FRAME_HEAD + (row + 1) * (NODE_H + ROW_GAP));
      }
      x += Math.ceil(list.length / rows) * (NODE_W + COL_GAP);
    }
    const kind = id.slice(0, id.indexOf(":")), key = id.slice(id.indexOf(":") + 1);
    const title = kind === "team" ? nameOf(key) : kind === "ns" || kind === "group" ? key : typeLabel(key);
    const counts = types.map((t) => `${byType.get(t)!.length} ${typeLabel(t, byType.get(t)!.length !== 1).toLowerCase()}`).join(" · ");
    frames.push({ id, title, sub: counts, x: 0, y: 0, w: x - COL_GAP + FRAME_PAD, h: height + FRAME_PAD - ROW_GAP });
  }
  // shelves of frames, about twice as wide as tall overall
  const area = frames.reduce((a, f) => a + (f.w + FRAME_GAP) * (f.h + FRAME_GAP), 0);
  const limit = Math.max(Math.sqrt(area * 1.9), Math.max(...frames.map((f) => f.w)));
  let fx = 0, fy = 0, shelf = 0;
  for (const f of frames) {
    if (fx > 0 && fx + f.w > limit) { fx = 0; fy += shelf + FRAME_GAP; shelf = 0; }
    f.x = fx; f.y = fy;
    fx += f.w + FRAME_GAP;
    shelf = Math.max(shelf, f.h);
  }
  const frameById = new Map(frames.map((f) => [f.id, f]));
  const nodes: MNode[] = [];
  for (const [id, members] of groups) {
    const f = frameById.get(id)!;
    for (const n of members) { n.x += f.x; n.y += f.y; nodes.push(n); }
  }
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const bounds = { x: 0, y: 0, w: Math.max(...frames.map((f) => f.x + f.w)), h: Math.max(...frames.map((f) => f.y + f.h)) };
  return { nodes, frames, byId, rels, out, inn, bounds, trace: new Map() };
}

/* ----------------------------------------------------------------- drawing */
function roundRect(c: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  c.beginPath();
  c.moveTo(x + r, y);
  c.arcTo(x + w, y, x + w, y + h, r);
  c.arcTo(x + w, y + h, x, y + h, r);
  c.arcTo(x, y + h, x, y, r);
  c.arcTo(x, y, x + w, y, r);
  c.closePath();
}

const nodeHidden = (n: MNode | undefined, hidden: Set<string>) => !n || (!!n.state && hidden.has(n.state));
const linkHidden = (r: Link, L: Layout, hidden: Set<string>) =>
  hidden.has(r.relation) || nodeHidden(L.byId.get(r.from), hidden) || nodeHidden(L.byId.get(r.to), hidden);

function draw(canvas: HTMLCanvasElement, L: Layout, v: View, P: Palette, focusId: string | null, focus: Set<string> | null,
              selected: string | null, hidden: Set<string>) {
  const c = canvas.getContext("2d");
  if (!c) return;
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.width / dpr, H = canvas.height / dpr;
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.fillStyle = P["--board"];
  c.fillRect(0, 0, W, H);
  // dot grid in screen space
  const step = 24 * v.k;
  if (step >= 9) {
    c.fillStyle = P["--board-dot"];
    const ox = ((v.x % step) + step) % step, oy = ((v.y % step) + step) % step;
    for (let x = ox; x < W; x += step) for (let y = oy; y < H; y += step) c.fillRect(x - 0.6, y - 0.6, 1.2, 1.2);
  }
  // the visible world
  const vx0 = -v.x / v.k, vy0 = -v.y / v.k, vx1 = vx0 + W / v.k, vy1 = vy0 + H / v.k, m = 60;
  const visible = (x: number, y: number, w: number, h: number) => x + w > vx0 - m && x < vx1 + m && y + h > vy0 - m && y < vy1 + m;
  c.setTransform(dpr * v.k, 0, 0, dpr * v.k, dpr * v.x, dpr * v.y);
  const px = 1 / v.k; // one screen pixel in world units

  // frames, tinted when they say what they hold (Blender's coloured frames)
  for (const f of L.frames) {
    if (!visible(f.x, f.y, f.w, f.h)) continue;
    roundRect(c, f.x, f.y, f.w, f.h, 18);
    c.fillStyle = P["--frame-fill"];
    c.fill();
    if (f.tint) {
      c.globalAlpha = 0.055;
      c.fillStyle = P[f.tint];
      c.fill();
      c.globalAlpha = 0.32;
      c.strokeStyle = P[f.tint];
    } else c.strokeStyle = P["--frame-line"];
    c.lineWidth = px;
    c.stroke();
    c.globalAlpha = 1;
    if (v.k >= 0.22) {
      let tx = f.x + FRAME_PAD;
      if (f.tint) {
        c.fillStyle = P[f.tint];
        roundRect(c, tx, f.y + 15, 16, 16, 4);
        c.fill();
        tx += 26;
      }
      c.fillStyle = P["--text"];
      c.font = `600 ${18}px "Inter Variable", Inter, system-ui, sans-serif`;
      c.fillText(f.title, tx, f.y + 29);
      c.fillStyle = P["--text-3"];
      c.font = `500 ${12}px "Inter Variable", Inter, system-ui, sans-serif`;
      const tw = c.measureText(f.title).width * 1.5;
      c.fillText(clip(c, f.sub, Math.max(40, f.w - (tx - f.x) - tw - 40)), tx + tw + 14, f.y + 29);
    }
  }

  // noodles: quiet by kind, then the traced ones on top
  const lit: Link[] = [];
  const groups = new Map<string, Path2D>();
  const ends = (r: Link) => {
    const a = L.byId.get(r.from)!, b = L.byId.get(r.to)!;
    // left to right when the target lies to the right; otherwise leave and arrive on the facing sides
    const forward = b.x >= a.x + a.w * 0.5;
    const x1 = forward ? a.x + a.w : a.x, x2 = forward ? b.x : b.x + b.w;
    return { x1, y1: a.y + HEAD / 2, x2, y2: b.y + HEAD / 2, dir: forward ? 1 : -1 };
  };
  const curve = (p: Path2D | CanvasRenderingContext2D, r: Link) => {
    const { x1, y1, x2, y2, dir } = ends(r);
    const dx = Math.max(50, Math.abs(x2 - x1) * 0.45);
    p.moveTo(x1, y1);
    p.bezierCurveTo(x1 + dx * dir, y1, x2 - dx * dir, y2, x2, y2);
  };
  for (const r of L.rels) {
    if (linkHidden(r, L, hidden)) continue;
    const { x1, y1, x2, y2 } = ends(r);
    if (Math.max(x1, x2) < vx0 - m || Math.min(x1, x2) > vx1 + m || Math.max(y1, y2) < vy0 - m || Math.min(y1, y2) > vy1 + m) continue;
    if (focusId && (r.from === focusId || r.to === focusId)) { lit.push(r); continue; }
    const far = Math.abs(x2 - x1) + Math.abs(y2 - y1) > 1400;
    const key = `${r.color ?? REL_VAR[r.relation] ?? "--gray-1"}${far ? "|far" : ""}`;
    let p = groups.get(key);
    if (!p) { p = new Path2D(); groups.set(key, p); }
    curve(p, r);
  }
  c.lineCap = "round";
  for (const [key, p] of groups) {
    const far = key.endsWith("|far");
    c.strokeStyle = P[far ? key.slice(0, -4) : key];
    c.globalAlpha = (focus ? 0.05 : v.k < DETAIL ? 0.16 : 0.32) * (far ? 0.45 : 1);
    c.lineWidth = 1.2 * px;
    c.stroke(p);
  }
  c.globalAlpha = 1;
  if (focusId) for (const r of L.trace.get(focusId) ?? []) if (!linkHidden(r, L, hidden)) lit.push(r);
  for (const r of lit) {
    c.beginPath();
    curve(c, r);
    c.strokeStyle = P[r.color ?? REL_VAR[r.relation] ?? "--gray-1"];
    c.lineWidth = 2.2 * px;
    c.stroke();
  }

  // nodes
  const detail = v.k >= DETAIL;
  for (const n of L.nodes) {
    if (!visible(n.x, n.y, n.w, n.h) || nodeHidden(n, hidden)) continue;
    const dim = !!focus && !focus.has(n.id);
    const alpha = dim ? 0.2 : 1;
    c.globalAlpha = alpha;
    const kind = P[n.color ?? TYPE_VAR[n.type] ?? "--gray-1"];
    roundRect(c, n.x, n.y, n.w, n.h, 9);
    if (!detail) {
      c.fillStyle = P["--node-head"];
      c.fill();
      c.fillStyle = kind;
      if (n.state) { c.fillRect(n.x, n.y, n.w, n.h * 0.42); }  // a memory: its state, the header
      else { c.globalAlpha = alpha * 0.9; c.fillRect(n.x, n.y + n.h / 2 - 3, n.w, 6); c.globalAlpha = alpha; }
      if (n.tone) {
        c.fillStyle = P[n.tone === "bad" ? "--bad" : "--warn"];
        c.beginPath(); c.arc(n.x + n.w - 14, n.y + 14, 9, 0, Math.PI * 2); c.fill();
      }
      if (n.id === selected) { roundRect(c, n.x - 4, n.y - 4, n.w + 8, n.h + 8, 12); c.lineWidth = 3 * px; c.strokeStyle = P["--glow"]; c.stroke(); }
      continue;
    }
    c.fillStyle = P["--node-body"];
    c.fill();
    c.lineWidth = px;
    c.strokeStyle = n.id === selected ? P["--glow"] : n.tone ? P[n.tone === "bad" ? "--bad" : "--warn"] : P["--line-strong"];
    if (n.id === selected) c.lineWidth = 2.5 * px;
    c.stroke();
    // header: neutral with a dot for subjects; tinted with the state for memories
    c.save();
    roundRect(c, n.x, n.y, n.w, n.h, 9);
    c.clip();
    c.fillStyle = P["--node-head"];
    c.fillRect(n.x, n.y, n.w, HEAD);
    if (n.state) {
      c.globalAlpha = alpha * 0.34;
      c.fillStyle = kind;
      c.fillRect(n.x, n.y, n.w, HEAD);
      c.globalAlpha = alpha;
    }
    c.restore();
    c.fillStyle = kind;
    c.beginPath(); c.arc(n.x + 11, n.y + HEAD / 2, 3.5, 0, Math.PI * 2); c.fill();
    c.fillStyle = P["--text"];
    c.font = `600 11.5px "Inter Variable", Inter, system-ui, sans-serif`;
    c.fillText(clip(c, n.name, n.w - (n.tone ? 40 : 28)), n.x + 21, n.y + 15);
    if (n.tone) {
      c.fillStyle = P[n.tone === "bad" ? "--bad" : "--warn"];
      c.beginPath(); c.arc(n.x + n.w - 11, n.y + HEAD / 2, 3.5, 0, Math.PI * 2); c.fill();
    }
    c.font = `400 11px "Inter Variable", Inter, system-ui, sans-serif`;
    c.fillStyle = P["--text-2"];
    n.lines.forEach((line, i) => c.fillText(clip(c, line, n.w - 20), n.x + 10, n.y + HEAD + 15 + i * LINE));
    // sockets where links leave and arrive
    c.fillStyle = P["--line-strong"];
    if (L.inn.has(n.id)) { c.beginPath(); c.arc(n.x, n.y + HEAD / 2, 3.2, 0, Math.PI * 2); c.fill(); }
    if (L.out.has(n.id)) { c.beginPath(); c.arc(n.x + n.w, n.y + HEAD / 2, 3.2, 0, Math.PI * 2); c.fill(); }
  }
  c.globalAlpha = 1;

  // far out, frame titles stay readable at a fixed screen size
  if (v.k < 0.22) {
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    for (const f of L.frames) {
      const sx = f.x * v.k + v.x, sy = f.y * v.k + v.y;
      if (sx > W || sy > H || sx + f.w * v.k < 0 || sy + f.h * v.k < 0) continue;
      c.font = `600 13px "Inter Variable", Inter, system-ui, sans-serif`;
      const label = clip(c, f.title, Math.max(96, f.w * v.k - 12));
      c.fillStyle = P["--board"];
      c.globalAlpha = 0.85;
      c.fillRect(sx + 6, sy + 5, c.measureText(label).width + 10 + (f.tint ? 14 : 0), 20);
      c.globalAlpha = 1;
      let tx = sx + 11;
      if (f.tint) { c.fillStyle = P[f.tint]; c.fillRect(tx, sy + 10, 9, 9); tx += 14; }
      c.fillStyle = P["--text"];
      c.fillText(label, tx, sy + 19);
    }
  }
}

function clip(c: CanvasRenderingContext2D, text: string, width: number): string {
  if (c.measureText(text).width <= width) return text;
  let lo = 0, hi = text.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (c.measureText(`${text.slice(0, mid)}…`).width <= width) lo = mid; else hi = mid - 1;
  }
  return `${text.slice(0, lo)}…`;
}

/* ----------------------------------------------------------------- the scene */
/** The canvas, its controls and its overlays, for any layout. `inspector` renders the selected node's panel. */
export function NodeScene({ layout: L, toolbar, chips, hidden, onToggle, inspector, tip, noun, onOpen }: {
  layout: Layout; toolbar: ReactNode; chips: Chip[]; hidden: Set<string>; onToggle: (id: string) => void;
  inspector: (node: MNode, close: () => void, focusOn: (id: string) => void) => ReactNode;
  tip: (node: MNode) => ReactNode; noun: string; onOpen: (node: MNode) => void;
}) {
  const { theme } = useMesh();
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const mini = useRef<HTMLCanvasElement>(null);
  const view = useRef<View>({ x: 0, y: 0, k: 0.1 });
  const palette = useRef<Palette>({});
  const hover = useRef<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [zoom, setZoom] = useState(0.1);
  const [tipAt, setTip] = useState<{ x: number; y: number; n: MNode } | null>(null);
  const frame = useRef(0);

  const focusSet = useCallback((id: string | null) => {
    if (!id) return null;
    const s = new Set([id]);
    for (const r of L.out.get(id) ?? []) if (!linkHidden(r, L, hidden)) s.add(r.to);
    for (const r of L.inn.get(id) ?? []) if (!linkHidden(r, L, hidden)) s.add(r.from);
    for (const r of L.trace.get(id) ?? []) if (!linkHidden(r, L, hidden)) { s.add(r.from); s.add(r.to); }
    return s;
  }, [L, hidden]);

  const render = useCallback(() => {
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => {
      const cv = canvas.current;
      if (!cv) return;
      const focusId = hover.current ?? selected;
      draw(cv, L, view.current, palette.current, focusId, focusSet(focusId), selected, hidden);
      drawMini();
      setZoom(view.current.k);
    });
  }, [L, selected, hidden, focusSet]);
  const latest = useRef(render);
  latest.current = render;

  const drawMini = () => {
    const cv = mini.current, main = canvas.current;
    if (!cv || !main) return;
    const c = cv.getContext("2d")!;
    const dpr = window.devicePixelRatio || 1;
    const W = cv.clientWidth, H = cv.clientHeight;
    if (cv.width !== W * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.clearRect(0, 0, W, H);
    const s = Math.min((W - 12) / L.bounds.w, (H - 12) / L.bounds.h);
    const ox = (W - L.bounds.w * s) / 2, oy = (H - L.bounds.h * s) / 2;
    const P = palette.current;
    for (const f of L.frames) {
      c.fillStyle = P["--frame-fill"];
      c.strokeStyle = f.tint ? P[f.tint] : P["--frame-line"];
      c.globalAlpha = f.tint ? 0.5 : 1;
      c.fillRect(ox + f.x * s, oy + f.y * s, f.w * s, f.h * s);
      c.strokeRect(ox + f.x * s, oy + f.y * s, f.w * s, f.h * s);
      c.globalAlpha = 1;
    }
    for (const n of L.nodes) {
      if (!n.tone) continue;
      c.fillStyle = P[n.tone === "bad" ? "--bad" : "--warn"];
      c.fillRect(ox + n.x * s - 1, oy + n.y * s - 1, 3, 3);
    }
    const v = view.current, mw = main.clientWidth, mh = main.clientHeight;
    c.strokeStyle = P["--glow"];
    c.lineWidth = 1.5;
    c.strokeRect(ox + (-v.x / v.k) * s, oy + (-v.y / v.k) * s, (mw / v.k) * s, (mh / v.k) * s);
  };

  const fit = useCallback(() => {
    const el = wrap.current;
    if (!el) return;
    const W = el.clientWidth, H = el.clientHeight;
    // leave the search bar above and the controls below clear
    const k = Math.min((W - 60) / L.bounds.w, (H - 210) / L.bounds.h, 1.1);
    view.current = { k, x: (W - L.bounds.w * k) / 2, y: 76 + (H - 210 - L.bounds.h * k) / 2 };
    render();
  }, [L, render]);

  const animateTo = (target: View) => {
    const from = { ...view.current };
    const start = performance.now();
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / 380), e = 1 - (1 - t) ** 3;
      view.current = { x: from.x + (target.x - from.x) * e, y: from.y + (target.y - from.y) * e, k: from.k + (target.k - from.k) * e };
      latest.current();
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };
  const focusOn = (id: string, k = 0.95) => {
    const n = L.byId.get(id), el = wrap.current;
    if (!n || !el) return;
    setSelected(id);
    animateTo({ k, x: el.clientWidth * 0.42 - (n.x + n.w / 2) * k, y: el.clientHeight / 2 - (n.y + n.h / 2) * k });
  };

  // size, theme and fonts
  useEffect(() => {
    const el = wrap.current, cv = canvas.current;
    if (!el || !cv) return;
    const resize = () => {
      const dpr = window.devicePixelRatio || 1;
      cv.width = Math.round(el.clientWidth * dpr);
      cv.height = Math.round(el.clientHeight * dpr);
      render();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    resize();
    return () => ro.disconnect();
  }, [render]);
  useEffect(() => { palette.current = readPalette(); render(); }, [theme, render]);
  useEffect(() => { setSelected(null); document.fonts?.ready.then(() => render()); fit(); }, [L]);
  useEffect(() => { render(); }, [selected, hidden, render]);

  // wheel zoom around the pointer
  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const px = e.clientX - r.left, py = e.clientY - r.top;
      const v = view.current;
      const k = Math.min(2.4, Math.max(0.03, v.k * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015))));
      view.current = { k, x: px - (px - v.x) * (k / v.k), y: py - (py - v.y) * (k / v.k) };
      setTip(null);
      render();
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [render]);

  const drag = useRef<{ sx: number; sy: number; ox: number; oy: number; moved: boolean } | null>(null);
  const toWorld = (e: { clientX: number; clientY: number }) => {
    const r = canvas.current!.getBoundingClientRect();
    const v = view.current;
    return { x: (e.clientX - r.left - v.x) / v.k, y: (e.clientY - r.top - v.y) / v.k, sx: e.clientX - r.left, sy: e.clientY - r.top };
  };
  const nodeAt = (wx: number, wy: number) => {
    for (let i = L.nodes.length - 1; i >= 0; i--) {
      const n = L.nodes[i];
      if (wx >= n.x && wx <= n.x + n.w && wy >= n.y && wy <= n.y + n.h && !nodeHidden(n, hidden)) return n;
    }
    return null;
  };
  const frameAt = (wx: number, wy: number) => L.frames.find((f) => wx >= f.x && wx <= f.x + f.w && wy >= f.y && wy <= f.y + FRAME_HEAD) ?? null;

  const onDown = (e: PointerEvent<HTMLCanvasElement>) => {
    drag.current = { sx: e.clientX, sy: e.clientY, ox: view.current.x, oy: view.current.y, moved: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onMove = (e: PointerEvent<HTMLCanvasElement>) => {
    const d = drag.current;
    if (d) {
      const dx = e.clientX - d.sx, dy = e.clientY - d.sy;
      if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
      if (d.moved) {
        view.current = { ...view.current, x: d.ox + dx, y: d.oy + dy };
        setTip(null);
        render();
        return;
      }
    }
    const w = toWorld(e);
    const n = nodeAt(w.x, w.y);
    if ((n?.id ?? null) !== hover.current) {
      hover.current = n?.id ?? null;
      render();
    }
    setTip(n ? { x: w.sx, y: w.sy, n } : null);
  };
  const onUp = (e: PointerEvent<HTMLCanvasElement>) => {
    const d = drag.current;
    drag.current = null;
    if (d && d.moved) return;
    const w = toWorld(e);
    const n = nodeAt(w.x, w.y);
    setSelected(n ? (n.id === selected ? null : n.id) : null);
  };
  const onDouble = (e: MouseEvent<HTMLCanvasElement>) => {
    const w = toWorld(e);
    const n = nodeAt(w.x, w.y);
    if (n) { onOpen(n); return; }
    const f = frameAt(w.x, w.y) ?? L.frames.find((x) => w.x >= x.x && w.x <= x.x + x.w && w.y >= x.y && w.y <= x.y + x.h);
    const el = wrap.current;
    if (f && el) {
      const k = Math.min(1, (el.clientWidth - 80) / f.w, (el.clientHeight - 160) / f.h);
      animateTo({ k, x: (el.clientWidth - f.w * k) / 2 - f.x * k, y: 80 + (el.clientHeight - 160 - f.h * k) / 2 - f.y * k });
    }
  };
  const zoomBy = (f: number) => {
    const el = wrap.current;
    if (!el) return;
    const px = el.clientWidth / 2, py = el.clientHeight / 2, v = view.current;
    const k = Math.min(2.4, Math.max(0.03, v.k * f));
    animateTo({ k, x: px - (px - v.x) * (k / v.k), y: py - (py - v.y) * (k / v.k) });
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).tagName === "INPUT") return;
    const v = view.current;
    if (e.key === "+" || e.key === "=") zoomBy(1.3);
    else if (e.key === "-") zoomBy(1 / 1.3);
    else if (e.key === "0") fit();
    else if (e.key === "Escape") setSelected(null);
    else if (e.key.startsWith("Arrow")) {
      const d = 120;
      view.current = { ...v, x: v.x + (e.key === "ArrowLeft" ? d : e.key === "ArrowRight" ? -d : 0), y: v.y + (e.key === "ArrowUp" ? d : e.key === "ArrowDown" ? -d : 0) };
      render();
    } else return;
    e.preventDefault();
  };
  const onMini = (e: MouseEvent<HTMLCanvasElement>) => {
    const cv = mini.current, el = wrap.current;
    if (!cv || !el) return;
    const r = cv.getBoundingClientRect();
    const s = Math.min((cv.clientWidth - 12) / L.bounds.w, (cv.clientHeight - 12) / L.bounds.h);
    const ox = (cv.clientWidth - L.bounds.w * s) / 2, oy = (cv.clientHeight - L.bounds.h * s) / 2;
    const wx = (e.clientX - r.left - ox) / s, wy = (e.clientY - r.top - oy) / s;
    const k = Math.max(view.current.k, 0.4);
    animateTo({ k, x: el.clientWidth / 2 - wx * k, y: el.clientHeight / 2 - wy * k });
  };
  const shown = L.nodes.filter((n) => !nodeHidden(n, hidden)).length;

  return (
    <div ref={wrap} className="map-wrap" tabIndex={0} onKeyDown={onKey}
         aria-label={`Memory map: ${num(L.nodes.length)} ${noun} in ${L.frames.length} frames, ${num(L.rels.length)} links. Search to open one.`}>
      <canvas ref={canvas} className="map-canvas" role="img" aria-label={`Map of ${noun} and their links`}
              onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerLeave={() => { hover.current = null; setTip(null); render(); }}
              onDoubleClick={onDouble} />
      <div className="board-float top-left map-top" onPointerDown={(e) => e.stopPropagation()}>
        {toolbar}
        <MapSearch layout={L} noun={noun} hidden={hidden} onPick={(id) => focusOn(id)} />
      </div>
      {selected && L.byId.get(selected) && (
        <div className="board-float top-right" onPointerDown={(e) => e.stopPropagation()}>
          {inspector(L.byId.get(selected)!, () => setSelected(null), (id) => focusOn(id))}
        </div>
      )}
      {tipAt && !drag.current && (
        <div className="chart-tip map-tip" style={{ left: tipAt.x + 16, top: tipAt.y + 14 }}>{tip(tipAt.n)}</div>
      )}
      <div className="board-float bottom-left map-bottom" onPointerDown={(e) => e.stopPropagation()}>
        <div className="zoom">
          <Tip content="Zoom out (−)"><button onClick={() => zoomBy(1 / 1.3)} aria-label="Zoom out"><Minus size={15} /></button></Tip>
          <span className="pct num">{Math.round(zoom * 100)}%</span>
          <Tip content="Zoom in (+)"><button onClick={() => zoomBy(1.3)} aria-label="Zoom in"><Plus size={15} /></button></Tip>
          <span className="zoom-sep" />
          <Tip content="Fit everything (0)"><button onClick={fit} aria-label="Fit to view"><Maximize2 size={14} /></button></Tip>
          <span className="zoom-sep" />
          <span className="zoom-note">{num(shown)}{shown !== L.nodes.length ? ` of ${num(L.nodes.length)}` : ""} {noun} · {num(L.rels.length)} links · {L.frames.length} frames</span>
        </div>
        <div className="map-filters">
          {chips.map((k) => (
            <button key={k.id} className={`map-chip${hidden.has(k.id) ? " off" : ""}`} onClick={() => onToggle(k.id)} aria-pressed={!hidden.has(k.id)}>
              <i style={{ background: `var(${k.color})` }} />{k.label}<span className="num">{num(k.count)}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="board-float bottom-right minimap-card" onPointerDown={(e) => e.stopPropagation()}>
        <canvas ref={mini} className="minimap" onClick={onMini} aria-label="Overview: click to move there" />
      </div>
    </div>
  );
}

/* ----------------------------------------------------------------- the subject map */
export function MapBoard({ catalog, graph, flagged, toolbar, onOpenFacts, onOpenLineage }: {
  catalog: Catalog; graph: MemoryGraph; flagged: Map<string, Tone>; toolbar: ReactNode;
  onOpenFacts: (entity: string) => void; onOpenLineage: (entity: string) => void;
}) {
  const L = useMemo(() => buildLayout(catalog, graph, flagged), [catalog, graph, flagged]);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const chips = useMemo(() => {
    const count = new Map<string, number>();
    for (const r of L.rels) count.set(r.relation, (count.get(r.relation) ?? 0) + 1);
    return [...count.entries()].sort((a, b) => b[1] - a[1])
      .map(([k, n]) => ({ id: k, label: REL_LABEL[k] ?? k, color: REL_VAR[k] ?? "--gray-1", count: n }));
  }, [L]);
  const toggle = (k: string) => setHidden((h) => { const n = new Set(h); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  return (
    <NodeScene layout={L} toolbar={toolbar} chips={chips} hidden={hidden} onToggle={toggle} noun="subjects"
               onOpen={(n) => onOpenLineage(n.id)}
               inspector={(node, close, focusOn) => (
                 <MapInspector node={node} catalog={catalog} layout={L} onClose={close} onFocus={focusOn}
                               onOpenFacts={onOpenFacts} onOpenLineage={onOpenLineage} />
               )}
               tip={(n) => (
                 <>
                   <div className="map-tip-title">{n.name}</div>
                   <div className="faint small">{typeLabel(n.type, false)} · {L.frames.find((f) => f.id === n.frame)?.title}</div>
                   {n.lines.map((l, i) => <div key={i} className="small">{l}</div>)}
                   <div className="faint small">{(L.out.get(n.id) ?? []).length} links out · {(L.inn.get(n.id) ?? []).length} in</div>
                 </>
               )} />
  );
}

function MapSearch({ layout, noun, hidden, onPick }: { layout: Layout; noun: string; hidden: Set<string>; onPick: (id: string) => void }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const hits = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    return layout.nodes.filter((n) => !nodeHidden(n, hidden) && words.every((w) => (n.search ?? `${n.id} ${n.name} ${n.type}`).toLowerCase().includes(w))).slice(0, 8);
  }, [layout, q, hidden]);
  return (
    <div className="map-search">
      <div className="search">
        <Search size={15} />
        <input className="input" value={q} placeholder={`Find any of ${num(layout.nodes.length)} ${noun}`} aria-label={`Find one of the ${noun}`}
               onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
               onKeyDown={(e) => { if (e.key === "Enter" && hits[0]) { onPick(hits[0].id); setOpen(false); } if (e.key === "Escape") setOpen(false); }} />
      </div>
      {open && hits.length > 0 && (
        <div className="map-results">
          {hits.map((n) => (
            <button key={n.id} className="menu-item" onClick={() => { onPick(n.id); setOpen(false); }}>
              <span className="map-dot" style={{ background: `var(${n.color ?? TYPE_VAR[n.type] ?? "--gray-1"})` }} />
              <span className="truncate">{n.name}</span><span className="picker-type">{n.label ?? typeLabel(n.type, false)}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Production in the first region before anything else, when a fact holds in several contexts. */
const preference = (f: CatalogFact) => (f.context.env && f.context.env !== "prod" ? 2 : 0) + (f.context.region && f.context.region !== "us-east-1" ? 1 : 0);

function MapInspector({ node, catalog, layout, onClose, onFocus, onOpenFacts, onOpenLineage }: {
  node: MNode; catalog: Catalog; layout: Layout; onClose: () => void; onFocus: (id: string) => void;
  onOpenFacts: (entity: string) => void; onOpenLineage: (entity: string) => void;
}) {
  const subject = catalog.subjects.find((s) => s.entity === node.id);
  const labels = new Map(catalog.attributes.map((a) => [a.name, a]));
  const rank = new Map(catalog.attributes.map((a, i) => [a.name, i]));
  // the subject's own facts in the pack's order (links are listed below them), one context each
  const seen = new Set<string>();
  const facts = (subject?.facts ?? [])
    .filter((f) => !labels.get(f.attribute)?.ref && !f.member && !Object.keys(labels.get(f.attribute)?.scope_refs ?? {}).length)
    .sort((a, b) => Number(a.derived) - Number(b.derived) || (rank.get(a.attribute) ?? 99) - (rank.get(b.attribute) ?? 99)
      || preference(a) - preference(b))
    .filter((f) => !seen.has(f.attribute) && !!seen.add(f.attribute))
    .slice(0, 9);
  const shown = (f: CatalogFact) => f.status === "disputed" ? f.alternatives.map(value).join(" / ") : f.status === "unknown" ? "—"
    : f.attribute.endsWith(".cost") && typeof f.value === "number" ? `$${num(f.value)}` : value(f.value);
  const group = (list: Link[], key: "to" | "from") => {
    const by = new Map<string, Link[]>();
    for (const r of list) by.set(r.attribute ?? r.relation, [...(by.get(r.attribute ?? r.relation) ?? []), r]);
    return [...by.entries()].map(([a, rs]) => ({ attribute: a, items: rs.map((r) => ({ id: r[key], value: r.value })) }));
  };
  const outs = group(layout.out.get(node.id) ?? [], "to");
  const ins = group(layout.inn.get(node.id) ?? [], "from");
  return (
    <aside className="inspector map-inspector">
      <div className="inspector-head">
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="inspector-title">{node.name}</div>
          <div className="inspector-sub">{typeLabel(node.type, false)} · {layout.frames.find((f) => f.id === node.frame)?.title}</div>
        </div>
        <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={15} /></button>
      </div>
      <div className="inspector-body">
        {facts.length > 0 && (
          <div className="kv-list">
            {facts.map((f) => (
              <div key={`${f.attribute}|${ctx(f.context)}`}>
                <span className="muted truncate">{attr(f.attribute)}{Object.keys(f.context).length ? ` · ${ctx(f.context)}` : ""}</span>
                <b className={f.status === "disputed" ? "bad-text" : f.derived && f.value === true ? "warn-text" : ""}>{shown(f)}</b>
              </div>
            ))}
          </div>
        )}
        {[...outs.map((g) => ({ ...g, dir: "out" })), ...ins.map((g) => ({ ...g, dir: "in" }))].map((g) => (
          <div key={`${g.dir}${g.attribute}`} className="map-rel">
            <div className="props-sub">{g.dir === "out" ? attr(g.attribute) : `${attr(g.attribute)} (from)`} <span className="faint num">{g.items.length}</span></div>
            <div className="map-rel-items">
              {g.items.slice(0, 12).map((it) => (
                <button key={it.id} className="chip map-rel-chip" onClick={() => onFocus(it.id)}>
                  {nameOf(it.id)}{it.value !== undefined && <span className="chip-ctx">{value(it.value)}</span>}
                </button>
              ))}
              {g.items.length > 12 && <span className="faint small">+{g.items.length - 12} more</span>}
            </div>
          </div>
        ))}
        <div className="row">
          <Button size="sm" variant="primary" onClick={() => onOpenFacts(node.id)}>Facts <ArrowUpRight size={14} /></Button>
          <Button size="sm" variant="secondary" onClick={() => onOpenLineage(node.id)}>Lineage</Button>
        </div>
      </div>
    </aside>
  );
}
