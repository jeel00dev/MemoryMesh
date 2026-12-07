// The answer to a question asked in plain words, inside the command palette: the value first, then how the question
// was read, so a wrong reading is easy to spot. Every row opens its fact.
import { ArrowRight, ChevronRight, Cpu, Sparkles, Unplug } from "lucide-react";
import type { CSSProperties } from "react";
import type { Answer, Asked, FactRef } from "../api";
import { ACTION, attr, ctx, firstSentence, nameOf, stated, value } from "../lib/format";
import { Badge } from "../ui/kit";

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const day = (iso: string | null | undefined) => (iso ? DAY.format(new Date(iso)) : "");

function answersOf(asked: Asked): Answer[] {
  return asked.result?.answers ?? asked.result?.trails?.map((t) => t.answer) ?? [];
}

/** The fact Enter opens: the one answer, the fact whose history was asked, or the first subject of a list. */
export function primaryFact(asked: Asked | null): FactRef | null {
  const u = asked?.understood;
  if (!asked || !u) return null;
  if (u.verb === "which") {
    const s = asked.result?.subjects?.[0];
    return s ? { entity: s.entity, attribute: u.attribute, context: s.context } : null;
  }
  if (u.verb === "history" && u.entity) return { entity: u.entity, attribute: u.attribute, context: u.context, ...(u.member ? { member: u.member } : {}) };
  return answersOf(asked)[0]?.fact ?? null;
}

const sourcesOf = (a: Answer) => {
  const names = [...new Set(a.evidence.map((e) => e.source_name))];
  return names.length === 0 ? "" : names.length === 1 ? `per ${names[0]}` : `per ${names[0]} and ${names.length - 1} more`;
};
const shownOf = (a: Answer) => (a.fact.member ? stated(a.value, a.fact.member) : a.shown ?? value(a.value));

/** Questions worth asking next, in the same words the reader understands. */
export function followUps(asked: Asked): string[] {
  const u = asked.understood;
  if (!u || !u.entity) return [];
  const where = Object.values(u.context).join(" ");
  const subject = `${u.name}${u.member ? ` ${u.member}` : ""}`;
  const label = u.label.toLowerCase();
  if (u.verb === "rank") return [`Which ${Object.keys(asked.result?.answers?.[0]?.fact.context ?? {}).find((k) => !(k in u.context)) ?? "one"} is ${u.order === "desc" ? "slowest" : "fastest"}${where ? ` for ${where}` : ""}?`];
  const out = [];
  const first = answersOf(asked)[0];
  const now = u.verb === "history" ? (asked.result?.beliefs ?? []).find((b) => b.known_to === null && b.to === null) : undefined;
  const state = now ? (now.status === "disputed" ? "disputed" : u.member ? null : now.shown ?? value(now.value))
    : first?.status === "disputed" ? "disputed" : first?.status === "accepted" ? (first.fact.member ? null : first.shown ?? value(first.value)) : null;
  if (u.verb !== "why" && state) out.push(`Why is the ${label} of ${subject}${where ? ` in ${where}` : ""} ${state}?`);
  if (u.verb !== "history") out.push(`When did the ${label} of ${subject}${where ? ` in ${where}` : ""} change?`);
  return out;
}

export function AskAnswer({ asked, onOpen, onAsk }: { asked: Asked; onOpen: (f: FactRef) => void; onAsk?: (q: string) => void }) {
  const u = asked.understood;
  if (!u && asked.offline) {
    return (
      <div className="ask">
        <div className="ask-head"><Unplug size={14} /> Not reachable</div>
        <div className="ask-text">{asked.text} Nothing could be looked up.</div>
        <div className="ask-hint">The app reconnects by itself; ask again in a moment.</div>
      </div>
    );
  }
  if (!u) {
    return (
      <div className="ask">
        <div className="ask-head"><Sparkles size={14} /> {asked.missing ? "Almost" : "No match"}</div>
        <div className="ask-text">{asked.text.split(" Closest:")[0]}</div>
        {asked.suggestions && asked.suggestions.length > 0 ? (
          <div className="ask-rows">
            {asked.suggestions.map((s) => (
              <button key={`${s.entity}-${s.attribute}-${ctx(s.context)}-${s.member ?? ""}`} className="ask-row" onClick={() => onOpen(s)}>
                <span className="truncate"><b>{s.name}</b><span className="muted"> · {s.label}{Object.keys(s.context).length ? ` · ${ctx(s.context)}` : ""}{s.member ? ` · ${s.member}` : ""}</span></span>
                <ChevronRight size={15} className="faint" />
              </button>
            ))}
          </div>
        ) : (
          <div className="ask-hint">Name a subject and what you want to know, e.g. <i>“What port does the server use?”</i> or <i>“Which prod servers run an end-of-life Python?”</i></div>
        )}
      </div>
    );
  }

  const answers = answersOf(asked);
  const reading = (
    <div className="ask-read">
      <span>Read as</span>
      <span className="chip static">{u.verb}</span>
      {u.name && <span className="chip static">{u.name}</span>}
      <span className="chip static">{u.label}{u.member ? ` · ${u.member}` : ""}</span>
      {Object.keys(u.context).length > 0 && <span className="chip static">{ctx(u.context)}</span>}
      {u.verb === "which" && u.value !== undefined && u.value !== true && <span className="chip static">{value(u.value)}</span>}
      <span className="chip static">{u.true_at ? `${u.known_at ? "as known on" : "on"} ${day(u.true_at)}` : "now"}</span>
      {u.via === "model" && <span className="chip static"><Cpu size={12} /> read by the local model</span>}
    </div>
  );

  let body;
  if (u.verb === "rank") {
    const held = answers.filter((a) => a.status === "accepted" && typeof a.value === "number");
    const top = Math.max(1, ...held.map((a) => a.value as number));
    // what the ranking runs over: the context the question left open (the backend, when the model was named)
    const free = (a: Answer) => Object.entries(a.fact.context).filter(([k]) => !(k in u.context)).map(([, v]) => nameOf(v)).join(" · ") || nameOf(a.fact.entity);
    const lead = held[0];
    body = (
      <>
        {lead ? (
          <div className="ask-lead">
            <span className="ask-value sm">{free(lead)}</span>
            <span className="ask-text">{u.word ? `${u.word}, ` : ""}{shownOf(lead)} {u.label.toLowerCase()}</span>
          </div>
        ) : <div className="ask-value muted">Nothing settled to compare</div>}
        <div className="ask-subject">{nameOf(u.entity ?? "")} · {u.label}{Object.keys(u.context).length ? ` · ${ctx(u.context)}` : ""}</div>
        <div className="ask-rank" role="list">
          {answers.slice(0, 8).map((a, i) => (
            <button key={ctx(a.fact.context)} role="listitem" className={`ask-rank-row${a === lead ? " lead" : ""}`} onClick={() => onOpen(a.fact)}
                    style={{ "--w": a.status === "accepted" ? `${((a.value as number) / top) * 100}%` : "0%", "--i": i } as CSSProperties}>
              <span className="ask-rank-name truncate">{free(a)}</span>
              <span className="ask-rank-track"><span className="ask-rank-fill" /></span>
              <span className={`ask-rank-value num${a.status === "disputed" ? " bad" : ""}`}>
                {a.status === "accepted" ? shownOf(a) : a.status === "disputed" ? a.alternatives.map((x) => value(x.value)).join(" vs ") : "no answer"}
              </span>
            </button>
          ))}
        </div>
      </>
    );
  } else if (u.verb === "which") {
    const subjects = asked.result?.subjects ?? [];
    body = (
      <>
        <div className="ask-lead"><span className="ask-value sm">{subjects.length}</span><span className="ask-text">{asked.text.replace(/^\d+ /, "")}</span></div>
        <div className="ask-rows">
          {subjects.slice(0, 12).map((s) => (
            <button key={`${s.entity}-${ctx(s.context)}`} className="ask-row" onClick={() => onOpen({ entity: s.entity, attribute: u.attribute, context: s.context })}>
              <span className="truncate"><b>{nameOf(s.entity)}</b><span className="muted">{Object.keys(s.context).length ? ` · ${ctx(s.context)}` : ""}</span></span>
              <span className="faint small">{s.since ? `since ${day(s.since)}` : ""}</span>
            </button>
          ))}
        </div>
      </>
    );
  } else if (u.verb === "history") {
    const steps = (asked.result?.beliefs ?? []).filter((b) => b.known_to === null).sort((a, b) => a.from.localeCompare(b.from));
    body = (
      <>
        <div className="ask-subject">{u.name} · {u.label}{Object.keys(u.context).length ? ` · ${ctx(u.context)}` : ""}</div>
        <div className="ask-steps">
          {steps.map((b, i) => (
            <span key={`${b.from}-${i}`} className="ask-step-wrap">
              {i > 0 && <ArrowRight size={14} className="faint" />}
              <span className={`ask-step${b.status === "disputed" ? " bad" : ""}`}>
                <b>{b.status === "disputed" ? (b.alternatives as unknown[]).map(value).join(" vs ") : b.shown ?? value(b.value)}</b>
                <span>{b.status === "disputed" ? "disputed · " : ""}from {day(b.from)}</span>
              </span>
            </span>
          ))}
          {steps.length === 0 && <span className="ask-text">No settled value yet.</span>}
        </div>
      </>
    );
  } else if (answers.length === 1) {
    const a = answers[0];
    body = (
      <>
        {a.status === "accepted" ? (
          <div className="ask-value">{shownOf(a)}</div>
        ) : a.status === "disputed" ? (
          <div className="ask-sides">
            {a.alternatives.map((alt, i) => (
              <div key={i} className="ask-side">
                <b>{a.fact.member ? stated(alt.value, a.fact.member) : value(alt.value)}</b>
                <span>{[...new Set(alt.evidence.map((e) => e.source_name))].join(", ")}</span>
              </div>
            ))}
          </div>
        ) : <div className="ask-value muted">No answer yet</div>}
        <div className="ask-subject">
          {nameOf(a.fact.entity)} · {attr(a.fact.attribute)}{Object.keys(a.fact.context).length ? ` · ${ctx(a.fact.context)}` : ""}
          {a.status === "disputed" && <Badge tone="bad">Disputed</Badge>}
        </div>
        <div className="ask-meta">
          {a.status === "accepted" ? [a.since ? `since ${day(a.since)}` : "", sourcesOf(a)].filter(Boolean).join(" · ")
            : a.status === "disputed" ? `Sources of equal weight disagree${a.since ? ` since ${day(a.since)}` : ""}. Both sides are kept; nothing is overwritten.`
            : "Nothing strong enough has said so yet."}
        </div>
      </>
    );
  } else {
    body = (
      <>
        <div className="ask-text">{asked.text.split(". ")[0]}.</div>
        <div className="ask-rows">
          {answers.slice(0, 10).map((a, i) => (
            <button key={i} className="ask-row" onClick={() => onOpen(a.fact)}>
              <span className="truncate"><b>{a.fact.member ?? (ctx(a.fact.context) || nameOf(a.fact.entity))}</b></span>
              <span className={a.status === "disputed" ? "bad small" : "small"}>
                {a.status === "accepted" ? shownOf(a) : a.status === "disputed" ? `${a.alternatives.map((x) => value(x.value)).join(" vs ")} · disputed` : "no answer"}
              </span>
            </button>
          ))}
          {answers.length > 10 && <div className="faint small" style={{ padding: "4px 10px" }}>and {answers.length - 10} more</div>}
        </div>
      </>
    );
  }

  const because = u.verb === "why" ? asked.result?.trails?.[0]?.decisions.slice(-3) ?? [] : [];
  return (
    <div className="ask">
      <div className="ask-head"><Sparkles size={14} /> Answer</div>
      {body}
      {because.length > 0 && (
        <div className="ask-because">
          <div className="ask-head">Because</div>
          {because.map((d) => (
            <div key={d.seq} className="ask-reason">
              <span className={`act-word ${ACTION[d.action]?.tone ?? "mute"}`}>{ACTION[d.action]?.label ?? d.action}</span>
              <span className="ask-reason-text" title={d.reason}>{firstSentence(d.reason)}</span>
              <span className="faint">{d.source} · {day(d.at)}</span>
            </div>
          ))}
        </div>
      )}
      {onAsk && followUps(asked).length > 0 && (
        <div className="ask-next">
          {followUps(asked).map((q) => <button key={q} className="chip" onClick={() => onAsk(q)}>{q}</button>)}
        </div>
      )}
      {reading}
    </div>
  );
}
