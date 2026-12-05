import { ArrowUpRight, ChevronDown, ChevronRight, GitCommitVertical, Inbox, Search } from "lucide-react";
import { useMemo, useState } from "react";
import type { Decision, Message } from "../api";
import { ACTION, attr, ctx, dayOf, dayStart, ms, short, summary, timeOf, when, type Tone } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { SourceIcon } from "../ui/brand";
import { Badge, Button, Empty, Tip } from "../ui/kit";

const FILTERS: { id: string; label: string; actions: string[] | null }[] = [
  { id: "all", label: "All", actions: null },
  { id: "changes", label: "Changes", actions: ["record", "replace", "modify"] },
  { id: "confirmations", label: "Confirmations", actions: ["corroborate"] },
  { id: "attention", label: "Needs attention", actions: ["defer"] },
  { id: "rejected", label: "Rejected", actions: ["reject"] },
];

export function ActivityPage() {
  const { decisions, inbox } = useMesh();
  const [filter, setFilter] = useState("all");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<number | null>(null);

  const shown = useMemo(() => {
    const actions = FILTERS.find((f) => f.id === filter)?.actions;
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return decisions.filter((d) => (!actions || actions.includes(d.action)) &&
      words.every((w) => `${d.fact?.entity ?? ""} ${d.fact ? attr(d.fact.attribute) : ""} ${d.source ?? ""} ${d.reason}`.toLowerCase().includes(w)));
  }, [decisions, filter, q]);

  const days = useMemo(() => {
    const groups = new Map<number, Decision[]>();
    for (const d of shown) {
      const key = dayStart(ms(d.at));
      groups.set(key, [...(groups.get(key) ?? []), d]);
    }
    return [...groups.entries()].sort((a, b) => b[0] - a[0]);
  }, [shown]);

  const pending = inbox.filter((m) => m.status !== "done");

  return (
    <>
      {pending.length > 0 && <InboxCard messages={pending} />}
      <div className="toolbar">
        <div className="segmented" role="tablist" aria-label="Filter decisions">
          {FILTERS.map((f) => (
            <button key={f.id} role="tab" aria-selected={filter === f.id} onClick={() => setFilter(f.id)}>
              {f.label}
              <span className="count">{f.actions ? decisions.filter((d) => f.actions!.includes(d.action)).length : decisions.length}</span>
            </button>
          ))}
        </div>
        <div className="grow" />
        <div className="search" style={{ width: 260 }}>
          <Search size={15} />
          <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by subject or source" aria-label="Filter decisions" />
        </div>
      </div>

      <div className="card" style={{ overflow: "clip" }}>
        {days.length === 0 && <Empty icon={<GitCommitVertical size={18} />} title="No decisions here" />}
        {days.map(([day, items]) => (
          <section key={day}>
            <div className="day-head"><span>{dayOf(day)}</span><span className="faint">{items.length}</span></div>
            {items.map((d) => <Row key={d.seq} d={d} open={open === d.seq} onToggle={() => setOpen(open === d.seq ? null : d.seq)} />)}
          </section>
        ))}
      </div>
    </>
  );
}

function Row({ d, open, onToggle }: { d: Decision; open: boolean; onToggle: () => void }) {
  const { openFact } = useMesh();
  const a = ACTION[d.action] ?? { label: d.action, tone: "mute" as Tone };
  return (
    <div className={`activity-row${open ? " open" : ""}`}>
      <button className="activity-main" onClick={onToggle} aria-expanded={open}>
        <Tip content={when(d.at)}><span className="faint num activity-time">{timeOf(ms(d.at))}</span></Tip>
        <SourceIcon kind={d.source_kind} name={d.source ?? undefined} size={14} />
        <span className="activity-subject truncate">
          <b>{d.fact?.entity ?? "—"}</b>
          {d.fact && <span className="muted"> · {attr(d.fact.attribute)}{Object.keys(d.fact.context).length ? ` · ${ctx(d.fact.context)}` : ""}{d.fact.member ? ` · ${d.fact.member}` : ""}</span>}
        </span>
        <span className="activity-badge"><Badge tone={a.tone}>{a.label}</Badge></span>
        <span className="truncate muted grow">{summary(d.reason)}</span>
        {open ? <ChevronDown size={15} color="var(--text-3)" /> : <ChevronRight size={15} color="var(--text-3)" />}
      </button>
      {open && (
        <div className="activity-more">
          <p>{d.reason}</p>
          {d.effects.length > 0 && <ul className="effects">{d.effects.map((fx, i) => <li key={i}>{fx}</li>)}</ul>}
          {d.text && <div className="quote-block">“{d.text}”</div>}
          <div className="row" style={{ marginTop: 10 }}>
            <span className="faint small mono">{d.rule} · {d.observation} · {d.source ?? ""}</span>
            <div className="grow" />
            {d.fact && <Button size="sm" variant="secondary" onClick={() => openFact(d.fact!)}>Open fact <ArrowUpRight size={14} /></Button>}
          </div>
        </div>
      )}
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
