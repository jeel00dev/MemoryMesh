// Freshness: for facts that should be confirmed every so often, how much of that window has passed since the last
// independent confirmation. A ring fills as the window runs out (quiet grey while fresh, the attention colour from
// three quarters on) and closes when the fact is stale: still the answer, just not heard of lately.
import { Tip } from "../ui/kit";

const UNIT: Record<string, [string, number]> = { m: ["minute", 60_000], h: ["hour", 3_600_000], d: ["day", 86_400_000], w: ["week", 604_800_000] };
const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

/** "7d" as milliseconds and as words ("every 7 days"). */
export function every(window: string): { ms: number; words: string } {
  const m = /^(\d+)\s*([mhdw])$/.exec(window.trim());
  if (!m) return { ms: 0, words: window };
  const n = Number(m[1]), [unit, ms] = UNIT[m[2]];
  return { ms: n * ms, words: `every ${n === 1 ? unit : `${n} ${unit}s`}` };
}

export function FreshnessRing({ confirmed, window, at, size = 14 }: {
  confirmed: string | null | undefined; window: string; at?: number; size?: number;
}) {
  const { ms, words } = every(window);
  const since = confirmed ? Date.parse(confirmed) : NaN;
  const now = at ?? Date.now();
  const used = ms && !Number.isNaN(since) ? Math.min(1, Math.max(0, (now - since) / ms)) : 1;
  const tone = used >= 1 ? "stale" : used >= 0.75 ? "due" : "fresh";
  const r = size / 2 - 1.5, c = 2 * Math.PI * r;
  const label = Number.isNaN(since) ? `Should be confirmed ${words}; not confirmed yet`
    : `Last confirmed ${DAY.format(since)}; should be confirmed ${words}${used >= 1 ? ". Stale" : ""}`;
  return (
    <Tip content={label}>
      <svg className={`fresh-ring ${tone}`} width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label}>
        <circle cx={size / 2} cy={size / 2} r={r} className="track" />
        <circle cx={size / 2} cy={size / 2} r={r} className="arc" strokeDasharray={`${c * used} ${c}`}
                transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      </svg>
    </Tip>
  );
}
