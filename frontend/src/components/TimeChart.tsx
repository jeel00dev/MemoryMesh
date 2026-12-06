// Two lanes on one calendar axis.
//   Value:    what was true over time, as believed at the "known at" moment (bands; the one being read is highlighted).
//   Evidence: when each piece of evidence arrived (dots); a playhead marks "known at", later evidence is greyed out.
// Drag in the top lane to choose the moment asked about, in the bottom lane to replay what was known.
// Both handles are keyboard sliders. Text uses text tokens; hues are the validated indigo/tomato pair.
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { Belief, Exhibit, History } from "../api";
import { dayOf, dayStart, ms, STATUS, value, when } from "../lib/format";

const MONTH = new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" });

const H = 184;
const PAD_L = 12;
const PAD_R = 12;
const LANE_A = { top: 26, bottom: 80 };
const LANE_B = { top: 118, bottom: 146 };
const AXIS_Y = 172;
const HOUR = 3600000;
const DAY = 86400000;

export type EvidenceTone = "support" | "dispute" | "other" | "plan";
export const toneOf = (e: Exhibit): EvidenceTone =>
  e.status === "accepted" || e.status === "corroborating" ? "support" : e.status === "disputed" ? "dispute" : e.status === "plan" ? "plan" : "other";

/** The belief that answers (true at t, known at k), if any. */
export function beliefAt(beliefs: Belief[], t: number, k: number): Belief | null {
  return beliefs.find((b) =>
    ms(b.known_from) <= k && (b.known_to === null || k < ms(b.known_to)) &&
    ms(b.from) <= t && (b.to === null || t < ms(b.to))) ?? null;
}

type Props = {
  history: History;
  t: number;
  k: number;
  latest: number;
  onChange: (t: number, k: number) => void;
  onPick?: (claim: string) => void;
};

export function TimeChart({ history, t, k, latest, onChange, onPick }: Props) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  const [drag, setDrag] = useState<"t" | "k" | null>(null);
  const [tip, setTip] = useState<{ x: number; y: number; e: Exhibit } | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(320, Math.round(entry.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Domain: whole days from the earliest evidence to the clock (or a pending plan, up to a week ahead).
  const [start, end] = useMemo(() => {
    const times: number[] = [latest];
    for (const b of history.beliefs) times.push(ms(b.from));
    for (const e of history.evidence) {
      times.push(ms(e.recorded_at));
      if (e.true_from) {
        const f = ms(e.true_from);
        if (f <= latest + 7 * DAY) times.push(f);
      }
    }
    const lo = dayStart(Math.min(...times.filter(Number.isFinite)));
    const hi = dayStart(Math.max(...times.filter(Number.isFinite))) + DAY;
    return [lo, hi];
  }, [history, latest]);

  const plotW = width - PAD_L - PAD_R;
  const x = (time: number) => PAD_L + ((Math.min(Math.max(time, start), end) - start) / (end - start)) * plotW;
  const timeAt = (px: number) => start + ((Math.min(Math.max(px, PAD_L), PAD_L + plotW) - PAD_L) / plotW) * (end - start);

  const arrivals = useMemo(() => [...new Set(history.evidence.map((e) => ms(e.recorded_at)))].sort((a, b) => a - b), [history]);
  const boundaries = useMemo(() => [...new Set(history.beliefs.flatMap((b) => [ms(b.from), b.to ? ms(b.to) : NaN]).filter(Number.isFinite))], [history]);

  const snapK = (time: number) => {
    let best = time, dist = Infinity;
    for (const a of [...arrivals, latest]) {
      const d = Math.abs(x(a) - x(time));
      if (d < dist) { dist = d; best = a; }
    }
    if (dist <= 12) return best;
    return Math.min(latest, Math.round(time / (15 * 60000)) * 15 * 60000);
  };
  const snapT = (time: number) => {
    for (const b of [latest, ...boundaries]) if (Math.abs(x(b) - x(time)) <= 6) return b;
    return Math.round(time / (15 * 60000)) * 15 * 60000;
  };

  const point = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    return { px: e.clientX - box.left, py: e.clientY - box.top };
  };
  const move = (which: "t" | "k", px: number) => {
    const time = timeAt(px);
    if (which === "t") onChange(Math.min(end - 1, snapT(time)), k);
    else onChange(t, Math.max(start, snapK(time)));
  };
  const down = (e: PointerEvent<SVGSVGElement>) => {
    const { px, py } = point(e);
    const which = py < (LANE_A.bottom + LANE_B.top) / 2 ? "t" : "k";
    setDrag(which);
    e.currentTarget.setPointerCapture(e.pointerId);
    move(which, px);
  };

  const keyT = (e: KeyboardEvent) => {
    const step = e.shiftKey ? DAY : HOUR;
    const next = e.key === "ArrowRight" ? t + step : e.key === "ArrowLeft" ? t - step : e.key === "Home" ? start : e.key === "End" ? latest : null;
    if (next === null) return;
    e.preventDefault();
    onChange(Math.min(end - 1, Math.max(start, next)), k);
  };
  const keyK = (e: KeyboardEvent) => {
    const stops = [...arrivals.filter((a) => a < latest), latest];
    let next: number | null = null;
    if (e.key === "ArrowRight") next = stops.find((a) => a > k) ?? latest;
    if (e.key === "ArrowLeft") next = [...stops].reverse().find((a) => a < k) ?? stops[0];
    if (e.key === "Home") next = stops[0];
    if (e.key === "End") next = latest;
    if (next === null) return;
    e.preventDefault();
    onChange(t, next);
  };

  const kx = x(k);
  const tx = x(t);

  // Beliefs as known at k, and the one being read.
  const known = history.beliefs.filter((b) => ms(b.known_from) <= k && (b.known_to === null || k < ms(b.known_to)));
  const reading = beliefAt(history.beliefs, t, k);

  // Evidence dots, nudged into rows so none overlap.
  const dots = useMemo(() => {
    const placed: { e: Exhibit; cx: number; row: number }[] = [];
    const sorted = [...history.evidence].sort((a, b) => ms(a.recorded_at) - ms(b.recorded_at));
    for (const e of sorted) {
      const cx = x(ms(e.recorded_at));
      let row = 0;
      while (placed.some((p) => p.row === row && Math.abs(p.cx - cx) < 13)) row++;
      placed.push({ e, cx, row });
    }
    return placed;
  }, [history, width, start, end]);
  const rowY = (row: number) => (LANE_B.top + LANE_B.bottom) / 2 + (row === 0 ? 0 : row % 2 ? -11 : 11) * Math.ceil(row / 2);

  const plans = history.evidence.filter((e) => e.status === "plan" && e.true_from);

  const days: number[] = [];
  for (let d = start; d <= end; d += DAY) days.push(d);
  // beyond two months, one line per month (labelled with its name, and the year in January) instead of one per day
  const long = days.length > 62;
  const marks = long ? days.filter((d) => new Date(d).getUTCDate() === 1) : days;
  const every = Math.max(1, Math.ceil(marks.length / Math.max(1, plotW / (long ? 64 : 84))));
  const tick = (d: number) => {
    if (!long) return dayOf(d).replace(/ \w+$/, "");
    const t = new Date(d);
    return t.getUTCMonth() === 0 ? String(t.getUTCFullYear()) : MONTH.format(t);
  };

  return (
    <div ref={wrap} style={{ position: "relative" }}>
      <svg className={`chart${drag ? " dragging" : ""}`} width={width} height={H} role="group"
           aria-label="Value over time and when evidence arrived" onPointerDown={down}
           onPointerMove={(e) => drag && move(drag, point(e).px)} onPointerUp={() => setDrag(null)} onPointerCancel={() => setDrag(null)}>
        <defs>
          <linearGradient id="mm-fade" x1="0" x2="1" y1="0" y2="0">
            <stop offset="0" style={{ stopColor: "var(--card)", stopOpacity: 0 }} />
            <stop offset="1" style={{ stopColor: "var(--card)", stopOpacity: 1 }} />
          </linearGradient>
        </defs>

        {/* day grid (month grid for long histories) */}
        {marks.map((d, i) => (
          <g key={d}>
            <line x1={x(d)} x2={x(d)} y1={LANE_A.top - 4} y2={LANE_B.bottom + 8} stroke="var(--line)" />
            {i % every === 0 && d < end && (
              <text className="tick" x={x(d) + 4} y={AXIS_Y}>{tick(d)}</text>
            )}
          </g>
        ))}

        {/* lane titles */}
        <text className="lane" x={PAD_L} y={16}>Value</text>
        <text className="lane" x={PAD_L} y={LANE_B.top - 10}>Evidence received</text>

        {/* value lane */}
        {known.length === 0 && (
          <text className="note" x={PAD_L + plotW / 2} y={(LANE_A.top + LANE_A.bottom) / 2 + 4} textAnchor="middle">Nothing known yet</text>
        )}
        {known.map((b, i) => {
          const x0 = x(ms(b.from)) + 1;
          const x1 = (b.to ? x(ms(b.to)) : PAD_L + plotW) - 1;
          const w = Math.max(2, x1 - x0);
          const active = b === reading;
          const dispute = b.status === "disputed";
          const fill = dispute ? "var(--belief-dispute)" : active ? "var(--belief)" : "var(--belief-old)";
          const edge = dispute ? "var(--mark-dispute)" : active ? "var(--mark)" : "var(--mark-neutral)";
          const label = dispute ? b.alternatives.map(value).join(" / ") : value(b.value);
          // keep the label clear of the reading line
          const labelX = tx >= x0 - 2 && tx < x0 + 72 && x1 - tx > 60 ? tx + 8 : x0 + 8;
          return (
            <g key={i}>
              <rect x={x0} y={LANE_A.top} width={w} height={LANE_A.bottom - LANE_A.top} rx={4} fill="var(--card)" />
              <rect x={x0} y={LANE_A.top} width={w} height={LANE_A.bottom - LANE_A.top} rx={4} fill={fill} />
              <rect x={x0} y={LANE_A.top} width={w} height={2} rx={1} fill={edge} />
              {!b.to && <rect x={Math.max(x0, x1 - 48)} y={LANE_A.top} width={Math.min(48, w)} height={LANE_A.bottom - LANE_A.top} fill="url(#mm-fade)" />}
              {w > 34 && <text className="label" x={labelX} y={LANE_A.top + 22}>{label}</text>}
              {x1 - labelX > 112 && <text className="note" x={labelX} y={LANE_A.top + 40}>{b.exact === false ? "seen from " : "from "}{when(b.from)}</text>}
            </g>
          );
        })}

        {/* plans: small flags on the value lane */}
        {plans.map((e) => (
          <g key={e.claim} transform={`translate(${x(ms(e.true_from!))}, ${LANE_A.top - 2})`}
             onPointerEnter={(ev) => setTip({ x: ev.clientX, y: ev.clientY, e })} onPointerLeave={() => setTip(null)}>
            <line y1={0} y2={LANE_A.bottom - LANE_A.top + 4} stroke="var(--text-3)" strokeDasharray="2 3" />
            <path d="M0 -8 L9 -4.5 L0 -1 Z" fill="var(--warn)" />
          </g>
        ))}

        {/* evidence lane: what had not arrived yet at k is shaded */}
        {kx < PAD_L + plotW && (
          <rect x={kx} y={LANE_B.top - 6} width={PAD_L + plotW - kx} height={LANE_B.bottom - LANE_B.top + 12} fill="var(--well)" opacity={0.7} rx={4} />
        )}
        {dots.map(({ e, cx, row }) => {
          const tone = toneOf(e);
          const later = ms(e.recorded_at) > k;
          const fill = tone === "support" ? "var(--mark)" : tone === "dispute" ? "var(--mark-dispute)" : tone === "plan" ? "var(--card)" : "var(--mark-neutral)";
          return (
            <g key={e.claim} opacity={later ? 0.3 : 1} style={{ cursor: "pointer" }}
               onPointerEnter={(ev) => setTip({ x: ev.clientX, y: ev.clientY, e })} onPointerLeave={() => setTip(null)}
               onPointerDown={(ev) => { ev.stopPropagation(); onPick?.(e.claim); }}>
              <circle cx={cx} cy={rowY(row)} r={12} fill="transparent" />
              <circle cx={cx} cy={rowY(row)} r={6} fill={fill} stroke="var(--card)" strokeWidth={2} />
              {tone === "plan" && <circle cx={cx} cy={rowY(row)} r={4.5} fill="none" stroke="var(--text-3)" strokeWidth={1.5} />}
            </g>
          );
        })}

        {/* known-at playhead */}
        <g className="handle" tabIndex={0} role="slider" aria-label="Known at" aria-valuemin={start} aria-valuemax={latest} aria-valuenow={k}
           aria-valuetext={k >= latest ? "Latest" : when(k)} onKeyDown={keyK}>
          <line x1={kx} x2={kx} y1={LANE_B.top - 10} y2={LANE_B.bottom + 10} stroke="var(--text)" strokeWidth={1.5} />
          <rect x={kx - 5} y={LANE_B.bottom + 6} width={10} height={10} rx={3} fill="var(--text)" />
          <rect className="focus-ring" x={kx - 9} y={LANE_B.top - 12} width={18} height={LANE_B.bottom - LANE_B.top + 30} rx={6} />
        </g>

        {/* true-at reading line */}
        <g className="handle" tabIndex={0} role="slider" aria-label="True at" aria-valuemin={start} aria-valuemax={end} aria-valuenow={t}
           aria-valuetext={when(t)} onKeyDown={keyT}>
          <line x1={tx} x2={tx} y1={LANE_A.top - 8} y2={LANE_A.bottom + 4} stroke="var(--glow)" strokeWidth={2} />
          <circle cx={tx} cy={LANE_A.top - 9} r={5} fill="var(--glow)" stroke="var(--card)" strokeWidth={2} />
          <rect className="focus-ring" x={tx - 9} y={LANE_A.top - 18} width={18} height={LANE_A.bottom - LANE_A.top + 26} rx={6} />
        </g>
      </svg>
      {tip && <EvidenceTip x={tip.x} y={tip.y} e={tip.e} known={ms(tip.e.recorded_at) <= k} />}
    </div>
  );
}

function EvidenceTip({ x, y, e, known }: { x: number; y: number; e: Exhibit; known: boolean }) {
  const s = STATUS[e.status] ?? { label: e.status };
  const left = Math.min(x + 14, window.innerWidth - 300);
  return (
    <div className="chart-tip" style={{ left, top: y + 14 }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="v">{e.kind === "planned" ? "Plan · " : ""}{value(e.value)}</span>
        <span className="muted">{s.label}</span>
      </div>
      <div style={{ fontWeight: 500, marginTop: 2 }}>{e.source_name}</div>
      <div className="muted">Arrived {when(e.recorded_at)}{known ? "" : " · not known yet"}</div>
      {e.true_from && <div className="muted">{e.kind === "planned" ? "Planned for" : "True from"} {when(e.true_from)}</div>}
    </div>
  );
}
