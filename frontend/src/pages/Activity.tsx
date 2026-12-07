// Activity: every decision, newest first, grouped by day. Pages are fetched from the server as you scroll,
// so a memory with thousands of decisions stays fast; filters and search run on the server too.
import { ArrowUpRight, ChevronRight, GitCommitVertical, Inbox, Search, Unplug } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type Decision, type Message } from "../api";
import { ACTION, attr, ctx, dayOf, dayStart, ms, num, short, stated, summary, timeOf, when, type Tone } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { SourceIcon, prettyKinds } from "../ui/brand";
import { Badge, Button, Empty, FullText, Reveal, Segmented, Tip, useRovingRows } from "../ui/kit";

const PAGE = 120;
const FILTERS: { id: string; label: string; actions: string[] | null }[] = [
  { id: "all", label: "All", actions: null },
  { id: "changes", label: "Changes", actions: ["record", "replace", "modify"] },
  { id: "confirmations", label: "Confirmations", actions: ["corroborate", "coexist"] },
  { id: "attention", label: "Needs attention", actions: ["defer"] },
  { id: "rejected", label: "Rejected", actions: ["reject"] },
];

export function ActivityPage() {
  const { route, version, inbox, catalog, asOf, bump } = useMesh();
  const until = asOf !== null ? new Date(asOf).toISOString() : undefined; // time travel: what was decided by then
  const memory = route.memory!;
  const [filter, setFilter] = useState("all");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<Decision[] | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const { ref: log, onKeyDown: onRowKey } = useRovingRows<HTMLDivElement>("button.activity-main"); // the log is one Tab stop; arrows move
  const actions = FILTERS.find((f) => f.id === filter)?.actions ?? undefined;
  const names = useMemo(() => new Map((catalog?.subjects ?? []).map((s) => [s.entity, s.name])), [catalog]);

  useEffect(() => {
    const id = window.setTimeout(() => setQuery(q.trim()), 250);
    return () => window.clearTimeout(id);
  }, [q]);

  // The first page, again whenever the filter, the search or the memory changes.
  useEffect(() => {
    let live = true;
    setBusy(true);
    api.ledger(memory, { limit: PAGE, actions, q: query || undefined, until }).then((r) => {
      if (!live) return;
      setRows(r.decisions);
      setCounts(r.counts);
      setDone(r.decisions.length < PAGE);
      setBusy(false);
      setFailed(null);
    }).catch((e: Error) => { if (live) { setBusy(false); setFailed(e.message); } });
    return () => { live = false; };
  }, [memory, filter, query, version, until]);

  const more = () => {
    if (!rows?.length || done || busy) return;
    setBusy(true);
    api.ledger(memory, { limit: PAGE, before: rows[rows.length - 1].seq, actions, q: query || undefined, until }).then((r) => {
      setRows((all) => [...(all ?? []), ...r.decisions.filter((d) => !all?.some((x) => x.seq === d.seq))]);
      setDone(r.decisions.length < PAGE);
      setBusy(false);
    }).catch(() => setBusy(false));
  };

  // Load the next page when the end of the list scrolls into view.
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = end.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => e.isIntersecting && more(), { rootMargin: "600px" });
    io.observe(el);
    return () => io.disconnect();
  });

  const days = useMemo(() => {
    const groups = new Map<number, Decision[]>();
    for (const d of rows ?? []) {
      const key = dayStart(ms(d.at));
      groups.set(key, [...(groups.get(key) ?? []), d]);
    }
    return [...groups.entries()].sort((a, b) => b[0] - a[0]);
  }, [rows]);

  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const countOf = (f: (typeof FILTERS)[number]) => (f.actions ? f.actions.reduce((n, a) => n + (counts[a] ?? 0), 0) : total);
  const pending = inbox.filter((m) => m.status !== "done");

  return (
    <>
      {pending.length > 0 && <InboxCard messages={pending} />}
      <div className="toolbar">
        <Segmented label="Filter decisions">
          {FILTERS.map((f) => (
            <button key={f.id} role="tab" aria-selected={filter === f.id} onClick={() => setFilter(f.id)}>
              {f.label}<span className="count">{num(countOf(f))}</span>
            </button>
          ))}
        </Segmented>
        <div className="grow" />
        <div className="search" style={{ width: 280 }}>
          <Search size={15} />
          <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by subject, source or reason" aria-label="Filter decisions" />
        </div>
      </div>

      <div className="card" style={{ overflow: "clip" }} role="log" aria-live="polite" aria-busy={busy} ref={log} onKeyDown={onRowKey}>
        {rows === null && !failed && <div className="skeleton" style={{ height: 320 }} />}
        {rows === null && failed && (
          <Empty icon={<Unplug size={18} />} title="Can't load the activity">
            {failed} It loads again by itself once the server is back. <Button size="sm" variant="ghost" onClick={bump}>Try now</Button>
          </Empty>
        )}
        {rows !== null && days.length === 0 && <Empty icon={<GitCommitVertical size={18} />} title="No decisions here" />}
        {days.map(([day, items]) => (
          <section key={day}>
            <div className="day-head"><span>{dayOf(day)}</span><span className="faint num">{num(items.length)}{!done && day === days[days.length - 1][0] ? "+" : ""}</span></div>
            {items.map((d) => <Row key={d.seq} d={d} name={d.fact ? names.get(d.fact.entity) : undefined}
                                   open={open === d.seq} onToggle={() => setOpen(open === d.seq ? null : d.seq)} />)}
          </section>
        ))}
        <div ref={end} className="list-end">
          {rows !== null && rows.length > 0 && (done ? <span className="faint small">{num(rows.length)} decision{rows.length === 1 ? "" : "s"} · the start of this memory</span>
            : <Button size="sm" variant="ghost" onClick={more} disabled={busy}>{busy ? "Loading…" : "Load more"}</Button>)}
        </div>
      </div>
    </>
  );
}

function Row({ d, name, open, onToggle }: { d: Decision; name?: string; open: boolean; onToggle: () => void }) {
  const { openFact } = useMesh();
  const a = ACTION[d.action] ?? { label: d.action, tone: "mute" as Tone };
  return (
    <div className={`activity-row${open ? " open" : ""}`}>
      <button className="activity-main" onClick={onToggle} aria-expanded={open}>
        <Tip content={when(d.at)}><span className="faint num activity-time">{timeOf(ms(d.at))}</span></Tip>
        <SourceIcon kind={d.source_kind} name={d.source ?? undefined} size={14} />
        <span className="activity-subject truncate">
          <b>{name ?? d.fact?.entity ?? "—"}</b>
          {d.fact && <span className="muted"> · {attr(d.fact.attribute)}{Object.keys(d.fact.context).length ? ` · ${ctx(d.fact.context)}` : ""}{d.fact.member ? ` · ${d.fact.member}` : ""}</span>}
        </span>
        <span className="activity-badge"><Badge tone={a.tone}>{a.label}</Badge></span>
        <span className="activity-what truncate">
          {d.value !== undefined && <span className={`val sm${d.action === "reject" ? " struck" : ""}`} title={stated(d.value, d.fact?.member)}>{stated(d.value, d.fact?.member)}</span>}
          <span className="muted">{prettyKinds(summary(d.reason))}</span>
        </span>
        <ChevronRight size={15} color="var(--text-3)" className={`chev${open ? " open" : ""}`} />
      </button>
      <Reveal open={open}>
        <div className="activity-more">
          <p>{prettyKinds(d.reason)}</p>
          {d.effects.length > 0 && <ul className="effects">{d.effects.map((fx, i) => <li key={i}>{prettyKinds(fx)}</li>)}</ul>}
          {d.text && <FullText text={d.text} />}
          <div className="row" style={{ marginTop: 10 }}>
            <span className="faint small mono">{d.rule} · {d.observation} · {d.source ?? ""}</span>
            <div className="grow" />
            {d.fact && <Button size="sm" variant="secondary" onClick={() => openFact(d.fact!)}>Open fact <ArrowUpRight size={14} /></Button>}
          </div>
        </div>
      </Reveal>
    </div>
  );
}

function InboxCard({ messages }: { messages: Message[] }) {
  const label: Record<string, { text: string; tone: Tone }> = {
    queued: { text: "Queued", tone: "mute" }, waiting: { text: "Waiting for model", tone: "warn" },
    reading: { text: "Reading", tone: "accent" }, failed: { text: "Failed", tone: "bad" }, done: { text: "Read", tone: "ok" },
  };
  return (
    <div className="card">
      <div className="card-head"><Inbox size={15} color="var(--text-3)" /><h2>Inbox</h2><span className="sub">{messages.length}</span></div>
      {messages.map((m) => (
        <div key={m.inbox} className="card-row">
          <Badge tone={label[m.status].tone}>{label[m.status].text}</Badge>
          <span className="truncate grow">{m.text}</span>
          <span className="faint small num">{short(m.received_at)}</span>
        </div>
      ))}
    </div>
  );
}
