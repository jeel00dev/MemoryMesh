// Time travel: one moment for the whole app, shown as it was known then.
//
// The header control opens the memory's life as a timeline: evidence per step drawn behind the track, and the
// moments that changed something as marks the playhead snaps to (a few pixels of magnetism, as in an editor's
// timeline). Drag, click, use the keys, or press Play to watch the year go by. While a moment is shown, a strip
// under the header names it and leads back to now, and the data colours recede (tokens.css, `.past`).
import { ChevronLeft, ChevronRight, History, Pause, Play, SkipBack, X } from "lucide-react";
import { Popover } from "radix-ui";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import NumberFlow from "@number-flow/react";
import { api, type Moment, type Timeline, type TimelinePoint } from "../api";
import { useMesh } from "../lib/mesh";
import { Button } from "../ui/kit";

const DAY = 86_400_000;
const SNAP_PX = 7;
const PLAY_EVERY = 340; // ms per step: each step's catalog answers in well under 100 ms
const short = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const long = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
const monthOf = new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" });
export const dayLabel = (t: number) => short.format(new Date(t));
export const longLabel = (t: number) => long.format(new Date(t));

type Time = {
  timeline: Timeline | null; start: number | null; end: number; step: number;
  playing: boolean; toggle: () => void; pause: () => void;
  jump: (t: number | null) => void; stepBy: (n: number) => void;
  /** The timeline point a moment falls in (the latest at or before it). */
  pointAt: (t: number | null) => TimelinePoint | null;
};
const TimeContext = createContext<Time | null>(null);
export const useTime = () => useContext(TimeContext)!;

export function TimeProvider({ children }: { children: ReactNode }) {
  const { route, version, asOf, setAsOf } = useMesh();
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [playing, setPlaying] = useState(false);
  const memory = route.memory;

  useEffect(() => {
    if (!memory) return;
    let live = true;
    api.timeline(memory).then((t) => live && setTimeline(t)).catch(() => {});
    return () => { live = false; };
  }, [memory, version]);
  useEffect(() => { setPlaying(false); }, [memory]);

  const start = timeline?.start ? Date.parse(timeline.start) : null;
  const end = timeline ? Date.parse(timeline.end) : Date.now();
  const step = timeline?.step === "1 day" ? DAY : 7 * DAY;
  const clamp = useCallback((t: number) => Math.min(end, Math.max(start ?? end, t)), [start, end]);
  const jump = useCallback((t: number | null) => setAsOf(t === null || t >= end ? null : clamp(t)), [setAsOf, clamp, end]);
  const stepBy = useCallback((n: number) => {
    const from = asOf ?? end;
    jump(from + n * step);
  }, [asOf, end, step, jump]);

  // Play: a step every PLAY_EVERY ms from the moment shown (or the start, from now), back to now at the end.
  const asOfRef = useRef(asOf);
  asOfRef.current = asOf;
  useEffect(() => {
    if (!playing || start === null) return;
    const id = window.setInterval(() => {
      const next = (asOfRef.current ?? start) + step;
      if (next >= end) { setPlaying(false); setAsOf(null); return; }
      setAsOf(next);
    }, PLAY_EVERY);
    return () => window.clearInterval(id);
  }, [playing, start, end, step, setAsOf]);
  const toggle = useCallback(() => {
    if (!playing && asOfRef.current === null && start !== null) setAsOf(start);
    setPlaying((p) => !p);
  }, [playing, start, setAsOf]);
  const pause = useCallback(() => setPlaying(false), []);

  const pointAt = useCallback((t: number | null) => {
    const points = timeline?.points ?? [];
    if (!points.length) return null;
    if (t === null) return points[points.length - 1];
    let found: TimelinePoint | null = null;
    for (const p of points) { if (Date.parse(p.at) <= t) found = p; else break; }
    return found ?? points[0];
  }, [timeline]);

  const value = useMemo<Time>(() => ({ timeline, start, end, step, playing, toggle, pause, jump, stepBy, pointAt }),
    [timeline, start, end, step, playing, toggle, pause, jump, stepBy, pointAt]);
  return <TimeContext.Provider value={value}>{children}</TimeContext.Provider>;
}

/* ----------------------------------------------------------------- header */
export function TimeControl() {
  const { asOf } = useMesh();
  const { jump, pause, start } = useTime();
  const [open, setOpen] = useState(false);
  if (start === null) return null;
  return (
    <div className={`time-control${asOf !== null ? " past" : ""}`} data-tour="time">
      <Popover.Root open={open} onOpenChange={setOpen}>
        <Popover.Trigger asChild>
          <button className="time-btn" aria-label={asOf !== null ? `Time travel: ${longLabel(asOf)}` : "Time travel: now"}>
            <History size={15} strokeWidth={1.8} />
            <span className="num">{asOf !== null ? dayLabel(asOf) : "Now"}</span>
          </button>
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content className="time-panel glass" side="bottom" align="end" sideOffset={10} collisionPadding={16}
                           onOpenAutoFocus={(e) => { e.preventDefault(); (e.currentTarget as HTMLElement).querySelector<HTMLElement>(".scrub")?.focus(); }}>
            <TimePanel />
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
      {asOf !== null && (
        <button className="time-clear" aria-label="Back to now" onClick={() => { pause(); jump(null); }}><X size={13} strokeWidth={2.2} /></button>
      )}
    </div>
  );
}

function TimePanel() {
  const { asOf, catalog } = useMesh();
  const { timeline, playing, toggle, jump, pause, stepBy, start, end } = useTime();
  // the same counts as the overview's tiles: facts with an answer or a dispute, and the disputes among them
  const held = (catalog?.subjects ?? []).flatMap((s) => s.facts).filter((f) => f.status !== "unknown");
  const disputed = held.filter((f) => f.status === "disputed").length;
  // The moments around the playhead: the latest before it and the first after it.
  const all = timeline?.moments ?? [];
  const at = asOf ?? end;
  const before = all.filter((m) => Date.parse(m.at) <= at).slice(0, 4);
  const after = all.filter((m) => Date.parse(m.at) > at).slice(-2);
  const moments = [...after, ...before];
  return (
    <div className={`time-panel-body${asOf !== null ? " past-moment" : ""}`}>
      <div className="time-head">
        <div>
          <div className="eyebrow">Time travel</div>
          <div className="time-moment num">{asOf !== null ? longLabel(asOf) : "Now"}</div>
          <div className="muted small">{asOf !== null ? "The whole memory as it was known then" : "Drag the timeline, or press Play to watch the year go by"}</div>
        </div>
        <div className="time-stats">
          <span><NumberFlow value={held.length} /> <span className="muted">facts</span></span>
          <span className={disputed ? "bad" : ""}><NumberFlow value={disputed} /> <span className="muted">disputed</span></span>
        </div>
      </div>
      <Scrubber />
      <div className="time-controls">
        <Button size="sm" icon variant="ghost" aria-label="Back to the start" onClick={() => { pause(); jump(start); }}><SkipBack size={15} /></Button>
        <Button size="sm" icon variant="ghost" aria-label="A step back" onClick={() => { pause(); stepBy(-1); }}><ChevronLeft size={16} /></Button>
        <Button size="sm" variant="secondary" className="time-play" onClick={toggle} aria-pressed={playing}>
          {playing ? <Pause size={14} /> : <Play size={14} />} {playing ? "Pause" : "Play the year"}
        </Button>
        <Button size="sm" icon variant="ghost" aria-label="A step forward" onClick={() => { pause(); stepBy(1); }}><ChevronRight size={16} /></Button>
        <div className="grow" />
        <Button size="sm" variant={asOf !== null ? "primary" : "ghost"} onClick={() => { pause(); jump(null); }} disabled={asOf === null}>Back to now</Button>
      </div>
      {moments.length > 0 && (
        <div className="time-moments">
          <div className="eyebrow">Moments that changed something</div>
          {moments.map((m) => <MomentRow key={`${m.at}-${m.name}-${m.label}`} moment={m} onJump={() => { pause(); jump(Date.parse(m.at) + 1000); }} active={asOf !== null && Math.abs(asOf - Date.parse(m.at)) < 2000} />)}
          <div className="faint small" style={{ padding: "6px 10px 0" }}>{dayLabel(start ?? end)} to {dayLabel(end)}</div>
        </div>
      )}
    </div>
  );
}

function MomentRow({ moment, onJump, active }: { moment: Moment; onJump: () => void; active: boolean }) {
  return (
    <button className={`moment${active ? " on" : ""}`} onClick={onJump}>
      <span className="moment-date num">{dayLabel(Date.parse(moment.at))}</span>
      <span className="truncate"><b>{moment.name}</b><span className="muted"> · {moment.label}</span></span>
      {moment.value && <span className="moment-value">{moment.value}</span>}
    </button>
  );
}

/* --------------------------------------------------------------- scrubber */
function Scrubber() {
  const { asOf } = useMesh();
  const { timeline, start, end, step, jump, pause, stepBy } = useTime();
  const track = useRef<HTMLDivElement>(null);
  const [dragging, setDragging] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const span = Math.max(1, end - (start ?? end));
  const x = (t: number) => ((t - (start ?? end)) / span) * 100;
  const points = timeline?.points ?? [];
  const peak = Math.max(1, ...points.map((p) => p.evidence));
  const moments = timeline?.moments ?? [];
  const at = asOf ?? end;

  // Months along the bottom: the first of each month inside the span.
  const months = useMemo(() => {
    if (start === null) return [];
    const out: number[] = [];
    const d = new Date(start);
    let t = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1);
    while (t < end) { out.push(t); const m = new Date(t); t = Date.UTC(m.getUTCFullYear(), m.getUTCMonth() + 1, 1); }
    return out;
  }, [start, end]);

  // A moment under the pointer pulls the playhead to it (so a change is easy to land on).
  const timeAt = (clientX: number, snap: boolean) => {
    const box = track.current!.getBoundingClientRect();
    const f = Math.min(1, Math.max(0, (clientX - box.left) / box.width));
    let t = (start ?? end) + f * span;
    if (snap) {
      const px = (m: Moment) => Math.abs(((Date.parse(m.at) - (start ?? end)) / span) * box.width - (clientX - box.left));
      const near = moments.reduce<Moment | null>((best, m) => (px(m) < SNAP_PX && (!best || px(m) < px(best)) ? m : best), null);
      if (near) t = Date.parse(near.at) + 1000;
    }
    return t;
  };
  const onDown = (e: PointerEvent<HTMLDivElement>) => {
    pause();
    track.current!.setPointerCapture(e.pointerId);
    setDragging(true);
    jump(timeAt(e.clientX, true));
  };
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    setHover(timeAt(e.clientX, true));
    if (dragging) jump(timeAt(e.clientX, true));
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const keys: Record<string, () => void> = {
      ArrowLeft: () => stepBy(e.shiftKey ? -4 : -1), ArrowRight: () => stepBy(e.shiftKey ? 4 : 1),
      PageUp: () => stepBy(-4), PageDown: () => stepBy(4),
      Home: () => jump(start), End: () => jump(null),
    };
    if (keys[e.key]) { e.preventDefault(); pause(); keys[e.key](); }
  };

  return (
    <div className="scrub-wrap">
      <div ref={track} className={`scrub${dragging ? " dragging" : ""}`} role="slider" tabIndex={0}
           aria-label="Moment" aria-valuemin={start ?? end} aria-valuemax={end} aria-valuenow={at}
           aria-valuetext={asOf !== null ? longLabel(asOf) : "Now"}
           onPointerDown={onDown} onPointerMove={onMove} onPointerUp={() => setDragging(false)}
           onPointerLeave={() => setHover(null)} onKeyDown={onKey}>
        <svg className="scrub-bars" viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">
          {points.map((p, i) => {
            const t = Date.parse(p.at);
            const w = Math.max(1.5, (step / span) * 1000 - 2);
            const h = (p.evidence / peak) * 86;
            const left = Math.max(0, (x(t) / 100) * 1000 - w); // a step's bar ends at its point in time
            return <rect key={i} x={left} y={100 - h} width={Math.max(0.5, (x(t) / 100) * 1000 - left)} height={h} rx={1.5}
                         className={t <= at ? "seen" : ""} />;
          })}
        </svg>
        {moments.map((m) => (
          <span key={`${m.at}-${m.name}-${m.label}`} className="scrub-mark" style={{ left: `${x(Date.parse(m.at))}%` }} />
        ))}
        <span className="scrub-fill" style={{ width: `${x(at)}%` }} />
        <span className={`scrub-head${dragging ? " live" : ""}`} style={{ left: `${x(at)}%` }}>
          <span className="scrub-knob" />
        </span>
        {hover !== null && !dragging && <span className="scrub-hover" style={{ left: `${x(hover)}%` }} />}
      </div>
      <div className="scrub-months" aria-hidden="true">
        {months.filter((t) => x(t) < 94).map((t) => <span key={t} style={{ left: `${x(t)}%` }}>{monthOf.format(new Date(t))}</span>)}
        <span className="now" style={{ left: "100%" }}>Now</span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ strip */
/** Under the header while a moment is shown: which moment, how to move, and the way back. Sticky, so it is never
 *  scrolled out of sight (the lesson of wiki "old revision" notices). */
export function TimeStrip() {
  const { asOf, route } = useMesh();
  const { playing, toggle, stepBy, jump, pause } = useTime();
  if (asOf === null) return null;
  return (
    <div className="time-strip" role="status" aria-live="polite">
      <History size={15} strokeWidth={1.8} className="time-icon" />
      <span>Viewing <b className="num">{longLabel(asOf)}</b></span>
      <span className="muted">as known then</span>
      {route.page === "graph" && <span className="faint">· the graph shows the memory now</span>}
      <div className="grow" />
      <Button size="sm" icon variant="ghost" aria-label="A step back" onClick={() => { pause(); stepBy(-1); }}><ChevronLeft size={16} /></Button>
      <Button size="sm" icon variant="ghost" aria-label={playing ? "Pause" : "Play"} onClick={toggle}>{playing ? <Pause size={14} /> : <Play size={14} />}</Button>
      <Button size="sm" icon variant="ghost" aria-label="A step forward" onClick={() => { pause(); stepBy(1); }}><ChevronRight size={16} /></Button>
      <Button size="sm" variant="secondary" onClick={() => { pause(); jump(null); }}>Back to now</Button>
    </div>
  );
}
