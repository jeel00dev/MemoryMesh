// Settle what the memory could not: pick the value you checked for a disputed or unverified fact (saved as evidence
// from you, at full weight, from when the conflict began; the other side stays on record, overruled), or give an open
// question the context its report left out (the report keeps its own source and weight).
import { Check, CircleHelp, Clock3, Scale, X } from "lucide-react";
import { Dialog } from "radix-ui";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { api, ApiError, type Exhibit } from "../api";
import { attr, ctx, nameOf, value } from "../lib/format";
import { useMesh, type SettleTarget } from "../lib/mesh";
import { Button, useToast } from "../ui/kit";
import { every } from "./Freshness";

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

type Option = { key: string; value: unknown; label: string; evidence: Exhibit[] };

export function SettleDialog() {
  const { settle, setSettle } = useMesh();
  return (
    <Dialog.Root open={settle !== null} onOpenChange={(open) => !open && setSettle(null)}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="dialog settle" aria-describedby="settle-desc">
          {settle?.kind === "fact" && <SettleFact target={settle} />}
          {settle?.kind === "question" && <AnswerQuestion target={settle} />}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Head({ icon, title, sub }: { icon: React.ReactNode; title: string; sub: string }) {
  return (
    <div className="dialog-head">
      <span className="dialog-icon">{icon}</span>
      <div className="grow">
        <Dialog.Title asChild><h2>{title}</h2></Dialog.Title>
        <p id="settle-desc">{sub}</p>
      </div>
      <Dialog.Close asChild><Button size="sm" icon variant="ghost" aria-label="Close"><X size={16} /></Button></Dialog.Close>
    </div>
  );
}

function SettleFact({ target }: { target: Extract<SettleTarget, { kind: "fact" }> }) {
  const { route, setSettle, bump, openFact, setRemember } = useMesh();
  const toast = useToast();
  const memory = route.memory!;
  const fact = target.fact;
  const recheck = target.recheck;
  const [evidence, setEvidence] = useState<Exhibit[] | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.history(memory, fact).then((h) => setEvidence(h.evidence)).catch((e: Error) => setError(e.message));
  }, [memory, fact]);

  // The sides of the open conflict, strongest first; a fact with members is a yes-or-no question.
  const options = useMemo<Option[]>(() => {
    if (!evidence) return [];
    const open = evidence.filter((e) => e.status === "disputed" || e.status === "unverified");
    // a re-check is about the value held now: only its evidence, and the value itself even if none is left
    const pool = recheck ? evidence.filter((e) => e.status === "accepted" && JSON.stringify(e.value) === JSON.stringify(recheck.value))
      : open.length ? open : evidence.filter((e) => e.status === "accepted");
    const sides = new Map<string, Option>();
    for (const e of pool) {
      const key = JSON.stringify(e.value);
      const label = fact.member ? (e.value === false ? "Does not hold" : "Holds") : value(e.value);
      if (!sides.has(key)) sides.set(key, { key, value: e.value, label, evidence: [] });
      sides.get(key)!.evidence.push(e);
    }
    if (recheck && !sides.size) {
      sides.set(JSON.stringify(recheck.value), { key: JSON.stringify(recheck.value), value: recheck.value,
                                                 label: fact.member ? "Holds" : value(recheck.value), evidence: [] });
    }
    if (fact.member && !recheck) {
      for (const v of [true, false]) {
        const key = JSON.stringify(v);
        if (!sides.has(key)) sides.set(key, { key, value: v, label: v ? "Holds" : "Does not hold", evidence: [] });
      }
    }
    const weight = (o: Option) => Math.max(0, ...o.evidence.map((e) => e.authority));
    return [...sides.values()].sort((a, b) => weight(b) - weight(a) || b.evidence.length - a.evidence.length);
  }, [evidence, fact.member, recheck]);

  const since = useMemo(() => {
    const open = (evidence ?? []).filter((e) => (e.status === "disputed" || e.status === "unverified") && e.true_from);
    return open.map((e) => e.true_from!).sort()[0] ?? null;
  }, [evidence]);
  const disputed = (evidence ?? []).some((e) => e.status === "disputed");
  const pick = options.find((o) => o.key === chosen) ?? (recheck && options.length === 1 ? options[0] : undefined);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!pick) return;
    setBusy(true);
    setError(null);
    try {
      const done = await api.settle(memory, { entity: fact.entity, attribute: fact.attribute, context: fact.context, member: fact.member,
                                              value: pick.value, note: note.trim() || undefined });
      // Undo withdraws your evidence (the engine's retraction rule): the conflict comes back exactly as it was.
      const undo = () => api.remember(memory, { source: "you", retracts: done.observation, text: "Withdrawn in the interface." })
        .then(() => { toast({ tone: "info", title: "Withdrawn", text: "Back to how it was before your check" }); bump(); })
        .catch((e: Error) => toast({ tone: "bad", title: "Could not withdraw", text: e.message }));
      toast({ tone: "ok", title: `${recheck ? "Confirmed" : "Settled"} · ${target.title}`, undo: 8000, tag: done.observation,
              text: recheck ? `${pick.label}, checked by you just now` : `${pick.label}, saved as evidence from you`,
              action: done.observation ? { label: "Undo", run: undo } : { label: "Open fact", run: () => openFact(fact) } });
      setSettle(null);
      bump();
    } catch (err) {
      const a = err as ApiError;
      setError([a.message, a.hint].filter(Boolean).join(" "));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit}>
      <Head icon={recheck ? <Clock3 size={17} /> : <Scale size={17} />} title={target.title}
            sub={recheck ? `Last confirmed ${recheck.confirmed ? DAY.format(new Date(recheck.confirmed)) : "long ago"}; it should be ${every(recheck.every).words}. Is it still true?`
              : disputed ? "Sources of equal weight disagree. Pick what you checked." : "Only weak evidence says this. Confirm what you checked."} />
      <div className="dialog-body">
        {evidence === null && !error && <div className="skeleton" style={{ height: 96 }} />}
        <div className="settle-options" role="radiogroup" aria-label="What you checked">
          {options.map((o) => {
            const sources = [...new Map(o.evidence.map((e) => [e.source_name, e.authority])).entries()];
            const quote = o.evidence.find((e) => e.text)?.text;
            return (
              <button type="button" key={o.key} role="radio" aria-checked={pick?.key === o.key}
                      className={`settle-option${pick?.key === o.key ? " on" : ""}`} onClick={() => setChosen(o.key)}>
                <span className="settle-check">{pick?.key === o.key && <Check size={13} strokeWidth={2.6} />}</span>
                <b>{o.label}</b>
                <span className="settle-sources">
                  {sources.length ? sources.map(([name, w]) => `${name} · ${w}`).join(", ") : "No source says so yet"}
                </span>
                {quote && <span className="settle-quote">“{quote}”</span>}
              </button>
            );
          })}
        </div>
        <label className="field"><span>How do you know? <span className="faint">· optional</span></span>
          <input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Checked on the host, read the release notes…" />
        </label>
        <p className="settle-note">
          {recheck ? "Saved as evidence from you, at full weight, as of now: the fact counts as confirmed again."
            : <>Saved as evidence from you, at full weight{since ? `, from ${DAY.format(new Date(since))}` : ""}. Nothing is overwritten:
                the other side stays on record, overruled, with its reason.</>}
        </p>
        {error && <p className="settle-error" role="alert">{error}</p>}
      </div>
      <div className="dialog-foot">
        {recheck
          ? <Button type="button" variant="ghost" onClick={() => { setSettle(null); openFact(fact); setRemember(true); }}>It changed…</Button>
          : <Dialog.Close asChild><Button type="button" variant="ghost">Cancel</Button></Dialog.Close>}
        <Button variant="primary" disabled={!pick || busy}>
          {busy ? (recheck ? "Confirming…" : "Settling…") : pick ? `${recheck ? "Still" : "Settle:"} ${pick.label}` : "Settle"}
        </Button>
      </div>
    </form>
  );
}

function AnswerQuestion({ target }: { target: Extract<SettleTarget, { kind: "question" }> }) {
  const { route, catalog, setSettle, bump } = useMesh();
  const toast = useToast();
  const memory = route.memory!;
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // For each missing dimension, the values this memory has seen for the attribute, most used first.
  const known = useMemo(() => {
    const out: Record<string, string[]> = {};
    for (const dim of target.missing) {
      const counts = new Map<string, number>();
      for (const s of catalog?.subjects ?? []) {
        for (const f of s.facts) {
          if (f.attribute === target.attribute && f.context[dim]) counts.set(f.context[dim], (counts.get(f.context[dim]) ?? 0) + 1);
        }
      }
      out[dim] = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([v]) => v).slice(0, 12);
    }
    return out;
  }, [catalog, target]);
  const complete = target.missing.every((d) => picked[d]?.trim());

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!complete) return;
    setBusy(true);
    setError(null);
    const context = Object.fromEntries(target.missing.map((d) => [d, picked[d].trim()]));
    try {
      await api.settle(memory, { claim: target.claim, context });
      toast({ tone: "ok", title: `Filed under ${ctx(context)}`, text: `Still a report from ${target.source}, at its own weight` });
      setSettle(null);
      bump();
    } catch (err) {
      const a = err as ApiError;
      setError([a.message, a.hint].filter(Boolean).join(" "));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit}>
      <Head icon={<CircleHelp size={17} />} title={target.title} sub={target.question} />
      <div className="dialog-body">
        <div className="settle-report">
          <b>{value(target.value)}</b>
          {target.text && <span className="settle-quote">“{target.text}”</span>}
          <span className="settle-sources">{target.source}{Object.keys(target.context).length ? ` · ${ctx(target.context)}` : ""}</span>
        </div>
        {target.missing.map((dim) => (
          <div className="field" key={dim}>
            <span>{dim === "env" ? "Environment" : attr(dim) === dim ? dim[0].toUpperCase() + dim.slice(1) : attr(dim)}</span>
            <div className="settle-chips">
              {known[dim].map((v) => (
                <button type="button" key={v} className={`chip${picked[dim] === v ? " on" : ""}`} aria-pressed={picked[dim] === v}
                        onClick={() => setPicked((p) => ({ ...p, [dim]: v }))}>{nameOf(v)}</button>
              ))}
              <input className="input sm" placeholder={known[dim].length ? "Other…" : `Which ${dim}?`} aria-label={`Other ${dim}`}
                     value={known[dim].includes(picked[dim] ?? "") ? "" : picked[dim] ?? ""}
                     onChange={(e) => setPicked((p) => ({ ...p, [dim]: e.target.value }))} />
            </div>
          </div>
        ))}
        <p className="settle-note">
          The report is filed under what you choose, as an amendment. It stays a report from {target.source}, at its own
          weight: answering the question does not make it true.
        </p>
        {error && <p className="settle-error" role="alert">{error}</p>}
      </div>
      <div className="dialog-foot">
        <Dialog.Close asChild><Button type="button" variant="ghost">Cancel</Button></Dialog.Close>
        <Button variant="primary" disabled={!complete || busy}>
          {busy ? "Filing…" : complete ? `File under ${ctx(Object.fromEntries(target.missing.map((d) => [d, picked[d].trim()])))}` : "File it"}
        </Button>
      </div>
    </form>
  );
}
