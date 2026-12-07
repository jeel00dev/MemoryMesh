// The guided tour: six steps over the real interface, on the memory that is open. A spotlight cut into a dimmed
// screen springs from one part to the next, with a glass card beside it that says what the part does. Back and Next,
// the arrow keys and Enter move; Esc leaves. A first visit gets an invitation, never a tour it did not ask for.
import { ArrowLeft, ArrowRight, Compass, X } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import type { Catalog, FactRef } from "../api";
import { sameFact } from "../lib/format";
import { useMesh, type Page } from "../lib/mesh";
import { Button } from "../ui/kit";

type Side = "bottom" | "top" | "right";
type Step = { target: string; page?: Page; fact?: FactRef; side: Side; title: string; text: string };

const SEEN = "mm-tour"; // localStorage: the invitation was answered
const PAD = 8, GAP = 14, EDGE = 16;
const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** A fact with a story worth telling: settled, with a readable handful of evidence behind it. */
function storyFact(catalog: Catalog | null): FactRef | undefined {
  const facts = (catalog?.subjects ?? []).flatMap((s) => s.facts
    .filter((f) => f.status === "accepted" && !f.derived && !f.member).map((f) => ({ entity: s.entity, f })));
  const byEvidence = (a: { f: { evidence: number } }, b: { f: { evidence: number } }) => b.f.evidence - a.f.evidence;
  const pick = facts.filter(({ f }) => f.evidence <= 12).sort(byEvidence)[0] ?? facts.sort(byEvidence)[0];
  return pick && { entity: pick.entity, attribute: pick.f.attribute, context: pick.f.context };
}

function stepsFor(catalog: Catalog | null): Step[] {
  const fact = storyFact(catalog);
  const steps: (Step | null)[] = [
    { target: '[data-tour="tiles"]', page: "overview", side: "bottom", title: "What the memory holds",
      text: "Evidence from your sources and agents, and the facts decided from it. It updates live as agents write." },
    { target: '[data-tour="attention"]', page: "overview", side: "top", title: "Conflicts are kept, not overwritten",
      text: "When sources of equal weight disagree, both sides stay on record until someone settles it. Your check is evidence too, and Undo puts it back." },
    { target: '[data-tour="time"]', side: "bottom", title: "See it as it was",
      text: "Travel to any day: the facts, the disputes and what changed, as they were known then. Every belief keeps its time." },
    { target: '[data-tour="ask"]', side: "bottom", title: "Ask in plain words",
      text: "Search, or ask a question such as “Which backend is fastest?”. Answers name their sources and show how the question was read." },
    fact ? { target: '[data-tour="fact"]', page: "facts", fact, side: "bottom", title: "Every answer has a story",
             text: "What holds, since when, on whose word, and what was set aside and why. Below it, the timeline shows when it became true and when it was learned." } : null,
    { target: '[data-tour="connect"]', side: "right", title: "Give it to your agent",
      text: "Any MCP client gets eight tools: remember, recall, why, history, which, ask, changes and the catalog. The same verbs answer over HTTP." },
  ];
  return steps.filter((s): s is Step => s !== null);
}

export function Tour() {
  const { tour, setTour, route, go, openFact, catalog } = useMesh();
  const steps = useMemo(() => stepsFor(catalog), [catalog]);
  const [i, setI] = useState(0);
  const [hole, setHole] = useState<DOMRect | null>(null);
  const [settled, setSettled] = useState(false); // the first placement appears in place; later ones spring
  const [size, setSize] = useState({ w: 340, h: 190 });
  const card = useRef<HTMLDivElement>(null);
  const opener = useRef<Element | null>(null);
  const step = steps[Math.min(i, steps.length - 1)];

  // Opening starts at the first step and remembers what had the focus, to give it back on leaving.
  useEffect(() => {
    if (tour) { opener.current = document.activeElement; setI(0); setHole(null); setSettled(false); }
    else if (opener.current instanceof HTMLElement) opener.current.focus({ preventScroll: true });
  }, [tour]);

  // Each step: go to its page, wait for its part, bring it into view and follow it while the page scrolls.
  useEffect(() => {
    if (!tour || !step) return;
    if (step.page === "facts" && step.fact && !(route.page === "facts" && route.fact && sameFact(route.fact, step.fact))) openFact(step.fact);
    else if (step.page && step.page !== "facts" && route.page !== step.page) go(step.page);
    let raf = 0, tries = 0, frames = 0;
    let el: Element | null = null;
    const measure = () => { if (el) setHole(el.getBoundingClientRect()); };
    const find = () => {
      el = document.querySelector(step.target);
      if (!el) { if (tries++ < 180) raf = requestAnimationFrame(find); return; }
      el.scrollIntoView({ block: "nearest", behavior: reduced() ? "auto" : "smooth" });
      const follow = () => { measure(); if (frames++ < 45) raf = requestAnimationFrame(follow); };
      follow();
    };
    find();
    window.addEventListener("resize", measure);
    document.addEventListener("scroll", measure, true);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("resize", measure); document.removeEventListener("scroll", measure, true); };
  }, [tour, i]); // eslint-disable-line react-hooks/exhaustive-deps -- a step moves the page once, not on every change of it

  useLayoutEffect(() => {
    if (card.current) setSize({ w: card.current.offsetWidth, h: card.current.offsetHeight });
  }, [tour, i]);
  useEffect(() => {
    if (!hole || settled) return;
    const id = requestAnimationFrame(() => setSettled(true));
    return () => cancelAnimationFrame(id);
  }, [hole, settled]);
  // the focus sits on Next, so Enter and Space move on
  useEffect(() => {
    if (tour) card.current?.querySelector<HTMLButtonElement>(".tour-next")?.focus({ preventScroll: true });
  }, [tour, i]);

  if (!tour || !step) return null;
  const finish = () => { localStorage.setItem(SEEN, "done"); setTour(false); };
  const next = () => (i < steps.length - 1 ? setI(i + 1) : finish());
  const back = () => { if (i > 0) setI(i - 1); };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    e.stopPropagation(); // the app's own shortcuts wait until the tour is over
    if (e.key === "Escape") { e.preventDefault(); finish(); }
    else if (e.key === "ArrowRight") { e.preventDefault(); next(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); back(); }
    else if (e.key === "Tab") { // the focus stays in the card
      const items = [...(card.current?.querySelectorAll<HTMLElement>("button") ?? [])];
      const at = items.indexOf(document.activeElement as HTMLElement);
      e.preventDefault();
      items[(at + (e.shiftKey ? -1 : 1) + items.length) % items.length]?.focus();
    }
  };

  // The spotlight, a little larger than its part, and the card on the side that has room.
  const vw = window.innerWidth, vh = window.innerHeight;
  const r = hole && { top: hole.top - PAD, left: hole.left - PAD, width: hole.width + 2 * PAD, height: hole.height + 2 * PAD };
  let pos = { left: (vw - size.w) / 2, top: (vh - size.h) / 2 };
  if (r) {
    const below = r.top + r.height + GAP + size.h <= vh - EDGE, above = r.top - GAP - size.h >= EDGE;
    const right = r.left + r.width + GAP + size.w <= vw - EDGE;
    let side: Side = step.side;
    if (side === "bottom" && !below) side = above ? "top" : "right";
    if (side === "top" && !above) side = below ? "bottom" : "right";
    if (side === "right" && !right) side = below ? "bottom" : "top";
    const x = (v: number) => Math.max(EDGE, Math.min(vw - size.w - EDGE, v));
    const y = (v: number) => Math.max(EDGE, Math.min(vh - size.h - EDGE, v));
    pos = side === "right" ? { left: r.left + r.width + GAP, top: y(r.top) }
      : side === "top" ? { left: x(r.left), top: y(r.top - GAP - size.h) }
      : { left: x(r.left), top: y(r.top + r.height + GAP) };
  }
  const still = settled ? "" : " still";

  return createPortal(
    <div className={`tour${r ? "" : " dim"}`} role="dialog" aria-modal="true" aria-labelledby="tour-title" aria-describedby="tour-text" onKeyDown={onKey}>
      {r && <div className={`tour-hole${still}`} style={{ top: r.top, left: r.left, width: r.width, height: r.height }} />}
      <div ref={card} className={`tour-card${still}`} style={{ transform: `translate(${Math.round(pos.left)}px, ${Math.round(pos.top)}px)` }}>
        <div className="tour-head">
          <span className="tour-step num">{i + 1} of {steps.length}</span>
          <button className="icon-btn" onClick={finish} aria-label="End the tour"><X size={15} /></button>
        </div>
        <div key={i} className="tour-body">
          <h2 id="tour-title">{step.title}</h2>
          <p id="tour-text">{step.text}</p>
        </div>
        <div className="tour-foot">
          <div className="tour-dots" aria-hidden="true">
            {steps.map((_, k) => <i key={k} className={k === i ? "on" : k < i ? "done" : undefined} />)}
          </div>
          <div className="grow" />
          {i > 0 && <Button size="sm" variant="ghost" onClick={back}><ArrowLeft size={14} /> Back</Button>}
          <Button size="sm" variant="primary" className="tour-next" onClick={next}>
            {i < steps.length - 1 ? <>Next <ArrowRight size={14} /></> : "Done"}
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** A first visit: an invitation in the corner, answered once (either way) per browser. */
export function TourInvite() {
  const { tour, setTour } = useMesh();
  const [open, setOpen] = useState(() => !localStorage.getItem(SEEN));
  if (!open || tour) return null;
  const answer = (take: boolean) => {
    localStorage.setItem(SEEN, take ? "taken" : "dismissed");
    setOpen(false);
    if (take) setTour(true);
  };
  return (
    <aside className="tour-invite" aria-label="Tour">
      <span className="tour-invite-icon"><Compass size={18} /></span>
      <div className="tour-invite-text">
        <b>New to MemoryMesh?</b>
        <span>Six steps through what it does, on this memory.</span>
      </div>
      <Button size="sm" variant="primary" onClick={() => answer(true)}>Take the tour</Button>
      <button className="icon-btn" onClick={() => answer(false)} aria-label="Not now"><X size={14} /></button>
    </aside>
  );
}
