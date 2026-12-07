import { Activity, CornerDownLeft, LayoutGrid, ListTree, Monitor, Moon, Network, Plug, Plus, Search, Sparkles, Sun } from "lucide-react";
import { Dialog, VisuallyHidden } from "radix-ui";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { api, type ApiError, type Asked, type FactRef } from "../api";
import { attr, ctx, value } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { Kbd } from "../ui/kit";
import { AskAnswer, primaryFact } from "./AskAnswer";

const QUESTION = /\?\s*$|^(what|which|why|how|when|who|whose|where|is|are|was|were|does|do|did|has|have|can|tell)\b/i;

type Item = { id: string; group: string; label: ReactNode; text: string; hint?: string; icon: ReactNode; run: () => void };

export function CommandPalette() {
  const mesh = useMesh();
  const { palette, setPalette, catalog, go, openFact, openGraph, setRemember, setTheme } = mesh;
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const [asked, setAsked] = useState<Asked | null>(null);
  const [asking, setAsking] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const memory = mesh.route.memory;

  useEffect(() => { if (palette) { setQ(""); setActive(0); setAsked(null); setAsking(false); } }, [palette]);

  // Only the latest question may answer: editing the text while one is on its way drops it. A question the words
  // cannot read goes to the local model, which takes a while on a CPU: after a moment the palette says so and offers
  // to cancel.
  const latest = useRef(0);
  const abort = useRef<AbortController | null>(null);
  const [slow, setSlow] = useState(false);
  const ask = (question = q) => {
    if (!memory || !question.trim()) return;
    const mine = ++latest.current;
    abort.current?.abort();
    const controller = (abort.current = new AbortController());
    setAsking(true);
    setAsked(null);
    setSlow(false);
    const timer = window.setTimeout(() => latest.current === mine && setSlow(true), 1200);
    api.ask(memory, question.trim(), controller.signal)
      .then((r) => { if (latest.current === mine) setAsked(r); })
      .catch((e: ApiError) => { if (latest.current === mine && e.name !== "AbortError") setAsked({ question, text: e.message, understood: null, offline: e.code === "offline" }); })
      .finally(() => { window.clearTimeout(timer); if (latest.current === mine) { setAsking(false); setSlow(false); } });
  };
  const cancel = () => { latest.current++; abort.current?.abort(); setAsking(false); setSlow(false); };
  const askNext = (question: string) => { setQ(question); setActive(0); ask(question); };
  useEffect(() => { if (!palette) abort.current?.abort(); }, [palette]); // closing stops a question still on its way
  const open = (f: FactRef) => { setPalette(false); openFact(f); };

  const items = useMemo<Item[]>(() => {
    const close = (f: () => void) => () => { setPalette(false); f(); };
    const pages: Item[] = [
      { id: "p-overview", group: "Go to", label: "Overview", text: "overview home", icon: <LayoutGrid size={16} />, run: close(() => go("overview")) },
      { id: "p-facts", group: "Go to", label: "Facts", text: "facts subjects", icon: <ListTree size={16} />, run: close(() => go("facts")) },
      { id: "p-graph", group: "Go to", label: "Graph", text: "graph lineage provenance network memory", icon: <Network size={16} />, run: close(() => openGraph(null)) },
      { id: "p-activity", group: "Go to", label: "Activity", text: "activity decisions ledger", icon: <Activity size={16} />, run: close(() => go("activity")) },
      { id: "p-connect", group: "Go to", label: "Connect", text: "connect mcp api agent setup", icon: <Plug size={16} />, run: close(() => go("connect")) },
    ];
    const actions: Item[] = [
      { id: "a-remember", group: "Actions", label: "Remember something", text: "remember add evidence fact message new", hint: "N", icon: <Plus size={16} />, run: close(() => setRemember(true)) },
      { id: "a-light", group: "Actions", label: "Light theme", text: "theme light", icon: <Sun size={16} />, run: close(() => setTheme("light")) },
      { id: "a-dark", group: "Actions", label: "Dark theme", text: "theme dark", icon: <Moon size={16} />, run: close(() => setTheme("dark")) },
      { id: "a-system", group: "Actions", label: "System theme", text: "theme system auto", icon: <Monitor size={16} />, run: close(() => setTheme("system")) },
    ];
    const facts: Item[] = (catalog?.subjects ?? []).flatMap((s) => s.facts.map((f) => {
      const ref: FactRef = { entity: s.entity, attribute: f.attribute, context: f.context, ...(f.member ? { member: f.member } : {}) };
      const where = [ctx(f.context), f.member].filter(Boolean).join(" · ");
      return {
        id: `f-${s.entity}-${f.attribute}-${where}`, group: "Facts",
        label: <><b>{s.entity}</b><span className="muted"> · {attr(f.attribute)}{where ? ` · ${where}` : ""}</span></>,
        text: `${s.entity} ${s.name} ${attr(f.attribute)} ${f.attribute} ${where} ${value(f.value)}`.toLowerCase(),
        hint: f.status === "disputed" ? "disputed" : value(f.value),
        icon: <ListTree size={16} />, run: close(() => openFact(ref)),
      };
    }));
    const lineages: Item[] = (catalog?.subjects ?? []).map((s) => ({
      id: `l-${s.entity}`, group: "Lineage graphs", label: <><b>{s.name}</b><span className="muted"> · sources, evidence and conclusions</span></>,
      text: `${s.entity} ${s.name} graph lineage provenance`.toLowerCase(), icon: <Network size={16} />, run: close(() => openGraph(s.entity)),
    }));
    return [...pages, ...actions, ...facts, ...lineages];
  }, [catalog, go, openFact, openGraph, setPalette, setRemember, setTheme]);

  // Questions worth asking about this memory, from what it holds: a dispute to explain, a fact with a history, a
  // fleet-wide question, a ranking when it holds numbers. Shown before anything is typed.
  const suggestions = useMemo<string[]>(() => {
    if (!catalog) return [];
    const out: string[] = [];
    const facts = catalog.subjects.flatMap((s) => s.facts.map((f) => ({ s, f })));
    const label = (a: string) => attr(a).toLowerCase();
    const disputed = facts.find(({ f }) => f.status === "disputed" && !f.member);
    const changing = facts.filter(({ f }) => f.status === "accepted" && !f.member && !f.derived).sort((a, b) => b.f.evidence - a.f.evidence)[0];
    const stale = facts.find(({ f }) => f.stale && !f.member && Object.keys(f.context).length === 0) ?? facts.find(({ f }) => f.stale && !f.member);
    const numeric = catalog.attributes.find((a) => a.context.length > 1 && facts.some(({ f }) => f.attribute === a.name && typeof f.value === "number"));
    if (changing) out.push(`When did the ${label(changing.f.attribute)} of ${changing.s.name} change?`);
    if (disputed) out.push(`Why is the ${label(disputed.f.attribute)} of ${disputed.s.name} disputed${Object.keys(disputed.f.context).length ? ` (${ctx(disputed.f.context).replace(" · ", ", ")})` : ""}?`);
    if (numeric) {
      const sample = facts.find(({ f }) => f.attribute === numeric.name && typeof f.value === "number")!;
      out.push(`Which ${numeric.context[0]} is fastest for ${sample.f.context[numeric.context[1]] ?? ""}?`.replace(" for ?", "?"));
    }
    if (stale) out.push(`Is the ${label(stale.f.attribute)} of ${stale.s.name} still ${value(stale.f.value)}?`);
    return out.slice(0, 4);
  }, [catalog]);

  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = items.filter((i) => words.every((w) => i.text.includes(w) || i.id.toLowerCase().includes(w)));
    if (!words.length) {
      const asks: Item[] = suggestions.map((s, i) => ({ id: `s-${i}`, group: "Try asking", label: s, text: s, icon: <Sparkles size={16} />,
                                                        run: () => askNext(s) }));
      return [...asks, ...hits.filter((i) => i.group !== "Facts" && i.group !== "Lineage graphs"), ...hits.filter((i) => i.group === "Facts").slice(0, 6)];
    }
    // Anything typed can be asked: first when it reads like a question, after the matches otherwise.
    const asking: Item = { id: "ask", group: "Ask", icon: <Sparkles size={16} />, text: "", hint: "answer",
                           label: <>Ask <span className="muted">“{q.trim()}”</span></>, run: () => {} };
    return QUESTION.test(q.trim()) || hits.length === 0 ? [asking, ...hits.slice(0, 40)] : [...hits.slice(0, 40), asking];
  }, [items, q, suggestions]); // eslint-disable-line react-hooks/exhaustive-deps

  // Typing starts over: the first match is active and an earlier answer goes. Set in the handler, never in an effect,
  // so fast typing (or a held key) cannot chain renders.
  const type = (text: string) => { latest.current++; abort.current?.abort(); setQ(text); setActive(0); setAsked(null); setAsking(false); setSlow(false); };
  useEffect(() => {
    list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const answering = asking || asked !== null;
  const run = (item: Item | undefined) => (item?.id === "ask" ? ask() : item?.run());
  const onKey = (e: KeyboardEvent) => {
    if (answering) {
      const fact = primaryFact(asked);
      if (e.key === "Enter" && fact) { e.preventDefault(); open(fact); }
      return;
    }
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(shown.length - 1, a + 1)); }
    if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
    if (e.key === "Enter") { e.preventDefault(); run(shown[active]); }
  };

  let lastGroup = "";
  return (
    <Dialog.Root open={!!palette} onOpenChange={setPalette}>
      <Dialog.Portal>
        <Dialog.Overlay className={`overlay${palette === "keys" ? " instant" : ""}`} />
        <Dialog.Content className={`dialog palette${palette === "keys" ? " instant" : ""}`} aria-describedby={undefined} onKeyDown={onKey}
                        onEscapeKeyDown={(e) => { if (answering) { e.preventDefault(); setAsked(null); setAsking(false); } }}>
          <VisuallyHidden.Root><Dialog.Title>Search</Dialog.Title></VisuallyHidden.Root>
          <div className="palette-input">
            <Search size={17} color="var(--text-3)" />
            <input autoFocus value={q} onChange={(e) => type(e.target.value)} placeholder="Search, or ask a question…"
                   aria-label="Search" aria-controls="palette-list" aria-activedescendant={shown[active]?.id} role="combobox" aria-expanded="true" />
            <Kbd>Esc</Kbd>
          </div>
          {asking && (
            <div className="ask-loading" role="status">
              <span className="ask-pulse" />
              {slow ? <span>Asking the local model. On a CPU this can take a minute.</span> : <span>Reading your question…</span>}
              {slow && <button className="link-btn" onClick={cancel}>Cancel</button>}
            </div>
          )}
          {asked && <AskAnswer asked={asked} onOpen={open} onAsk={askNext} />}
          <div className="palette-list" id="palette-list" role="listbox" ref={list} hidden={answering}>
            {shown.length === 0 && <div className="empty small">Nothing matches “{q}”.</div>}
            {shown.map((item, index) => {
              const head = item.group !== lastGroup ? <div className="palette-group" key={`g-${item.group}`}>{item.group}</div> : null;
              lastGroup = item.group;
              return [
                head,
                <button key={item.id} id={item.id} role="option" aria-selected={index === active} data-index={index} data-active={index === active}
                        className={`palette-item${item.id === "ask" ? " ask-item" : ""}`} onMouseMove={() => setActive(index)} onClick={() => run(item)}>
                  {item.icon}
                  <span className="truncate">{item.label}</span>
                  {item.hint && <span className="hint">{item.hint}</span>}
                  {index === active && <CornerDownLeft size={14} style={{ marginLeft: item.hint ? 4 : "auto" }} />}
                </button>,
              ];
            })}
          </div>
          <div className="palette-foot">
            {answering
              ? <>{primaryFact(asked) && <span><Kbd>↵</Kbd> open fact</span>}<span><Kbd>Esc</Kbd> back</span></>
              : <><span><Kbd>↑</Kbd><Kbd>↓</Kbd> move</span><span><Kbd>↵</Kbd> {shown[active]?.id === "ask" ? "ask" : "open"}</span><span><Kbd>N</Kbd> remember</span></>}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
