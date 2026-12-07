import { createContext, startTransition, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, contextParam, listen, own, type Catalog, type Context, type Decision, type FactRef, type Message } from "../api";
import { useToast } from "../ui/kit";
import { ACTION, attr, firstSentence, iso, ms, nameOf, setLabels, setNames, stated } from "./format";

export type Page = "overview" | "facts" | "graph" | "activity" | "connect";
export type Theme = "system" | "light" | "dark";
/** `filter` narrows the Facts list: "attention", "disputed", "derived" or "type:<type>". */
export type Route = { memory: string | null; page: Page; fact: FactRef | null; t: number | null; k: number | null;
                      subject: string | null; filter: string | null; view: string | null;
                      /** Time travel: the whole app shows the memory at this moment, as it was known then. */
                      at: number | null };

const PAGES: Page[] = ["overview", "facts", "graph", "activity", "connect"];

/* -------------------------------------------------------------- the URL */
function parse(hash: string): Route {
  const [path, query = ""] = hash.replace(/^#\/?/, "").split("?");
  const [memory, page] = path.split("/");
  const p = new URLSearchParams(query);
  const context: Record<string, string> = {};
  for (const pair of (p.get("context") ?? "").split(",").filter(Boolean)) {
    const [k, v] = pair.split(":");
    if (k && v) context[k] = v;
  }
  const fact = p.get("entity") && p.get("attribute")
    ? { entity: p.get("entity")!, attribute: p.get("attribute")!, context, ...(p.get("member") ? { member: p.get("member")! } : {}) }
    : null;
  return {
    memory: memory || null, page: PAGES.includes(page as Page) ? (page as Page) : "overview", fact,
    t: p.get("t") ? ms(p.get("t")) : null, k: p.get("k") ? ms(p.get("k")) : null,
    subject: p.get("subject"), filter: p.get("filter"), view: p.get("view"), at: p.get("at") ? ms(p.get("at")) : null,
  };
}
function format(r: Route): string {
  const p = new URLSearchParams();
  if (r.page === "facts" && r.fact) {
    p.set("entity", r.fact.entity);
    p.set("attribute", r.fact.attribute);
    if (Object.keys(r.fact.context).length) p.set("context", contextParam(r.fact.context));
    if (r.fact.member) p.set("member", r.fact.member);
    if (r.t !== null) p.set("t", iso(r.t));
    if (r.k !== null) p.set("k", iso(r.k));
  }
  if (r.page === "facts" && r.filter) p.set("filter", r.filter);
  if (r.page === "graph" && r.subject) p.set("subject", r.subject);
  if (r.page === "graph" && r.view) p.set("view", r.view);
  if (r.at !== null) p.set("at", iso(r.at));
  const q = p.toString();
  return `#/${r.memory ?? ""}/${r.page}${q ? `?${q}` : ""}`;
}

/* ------------------------------------------------------------ the store */
type Mesh = {
  route: Route;
  go: (page: Page) => void;
  openFact: (f: FactRef, t?: number | null, k?: number | null) => void;
  /** The Facts page with its list narrowed (see Route.filter), opening the first match. */
  openFacts: (filter: string | null) => void;
  /** null means "now": follow the latest clock as new evidence arrives. */
  setTimes: (t: number | null, k: number | null) => void;
  /** The graph page: the whole memory (null) or one subject's lineage. */
  openGraph: (subject: string | null, view?: string | null) => void;
  memories: string[] | null;
  /** Re-read the list of memories (after creating one). */
  reload: () => void;
  setMemory: (m: string) => void;
  catalog: Catalog | null;
  refresh: () => void;
  /** Refetch everything that depends on the memory's contents. */
  bump: () => void;
  problem: string | null;
  /** False while the server cannot be reached; everything is fetched again when it is back. */
  online: boolean;
  model: string;
  version: number;
  decisions: Decision[];
  inbox: Message[];
  theme: Theme;
  setTheme: (t: Theme) => void;
  remember: boolean;
  setRemember: (open: boolean) => void;
  /** Open, and how: "keys" when a shortcut opened it, so it appears at once (keyboard actions are not animated). */
  palette: boolean | "keys";
  /** The guided tour is open. */
  tour: boolean;
  setTour: (on: boolean) => void;
  setPalette: (open: boolean | "keys") => void;
  /** What the settle dialog is open for: a fact to decide, or an open question to answer. */
  settle: SettleTarget | null;
  setSettle: (target: SettleTarget | null) => void;
  /** Time travel: the moment the app shows (null: now). Scrubbing replaces the history entry; it does not add one. */
  asOf: number | null;
  setAsOf: (t: number | null) => void;
};

export type SettleTarget =
  | { kind: "fact"; fact: FactRef; title: string; recheck?: { confirmed: string | null; every: string; value: unknown } }
  | { kind: "question"; claim: string; title: string; attribute: string; value: unknown; source: string;
      text: string | null; question: string; context: Context; missing: string[] };

const MeshContext = createContext<Mesh | null>(null);
export const useMesh = () => useContext(MeshContext)!;

// Dark is the default. (The key changed with the warm palette, so an earlier choice doesn't carry over.)
const THEME_KEY = "mm-theme";

function useThemeState(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>((localStorage.getItem(THEME_KEY) as Theme) || "dark");
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      const dark = theme === "dark" || (theme === "system" && media.matches);
      document.documentElement.classList.toggle("dark", dark);
      document.documentElement.classList.toggle("light", !dark);
    };
    apply();
    localStorage.setItem(THEME_KEY, theme);
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [theme]);
  return [theme, setTheme];
}

export function MeshProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const [route, setRoute] = useState<Route>(() => parse(window.location.hash));
  const [memories, setMemories] = useState<string[] | null>(null);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [online, setOnline] = useState(true);
  const wasOnline = useRef(true);
  const [model, setModel] = useState("off");
  const [version, setVersion] = useState(0);
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [inbox, setInbox] = useState<Message[]>([]);
  const [theme, setTheme] = useThemeState();
  const [remember, setRemember] = useState(false);
  const [palette, setPalette] = useState<boolean | "keys">(false);
  const [tour, setTour] = useState(false);
  const [settle, setSettle] = useState<SettleTarget | null>(null);
  const bump = useRef<number | undefined>(undefined);
  const memory = route.memory;
  const routeRef = useRef(route);
  routeRef.current = route;

  // URL <-> route. Page changes create history entries; moving the clocks does not.
  const navigate = useCallback((next: Route, push: boolean) => {
    // a new page or memory is a transition, so the panel crossfades; moving a clock or a selection is immediate
    const cur = routeRef.current;
    if (next.page !== cur.page || next.memory !== cur.memory) startTransition(() => setRoute(next));
    else setRoute(next);
    const target = format(next);
    if (target !== window.location.hash) window.history[push ? "pushState" : "replaceState"](null, "", target);
  }, []);
  useEffect(() => {
    const onHash = () => startTransition(() => setRoute(parse(window.location.hash)));
    window.addEventListener("popstate", onHash);
    return () => window.removeEventListener("popstate", onHash);
  }, []);

  const loadMemories = useCallback(() => {
    api.memories().then((r) => {
      const names = r.memories.map((m) => m.tenant);
      setMemories(names);
      setProblem(null);
      setRoute((cur) => {
        const preferred = ["llamacpp", "pytorch", "fleet"].find((n) => names.includes(n));
        const chosen = cur.memory && names.includes(cur.memory) ? cur.memory : preferred ?? names[0] ?? null;
        const next = { ...cur, memory: chosen };
        window.history.replaceState(null, "", format(next));
        return next;
      });
    }).catch(() => setProblem("MemoryMesh is not running. Start it with `uv run mm serve` in backend/."));
  }, []);
  useEffect(loadMemories, [loadMemories]);

  const asOf = route.at;
  // The catalog follows the moment; a slower earlier answer never overwrites a later one.
  const latestCatalog = useRef(0);
  const refresh = useCallback(() => {
    if (!memory) return;
    const mine = ++latestCatalog.current;
    api.catalog(memory, asOf !== null ? iso(asOf) : null)
      .then((c) => { if (mine !== latestCatalog.current) return; setLabels(c.attributes); setNames(c.subjects); setCatalog(c); setProblem(null); })
      .catch((e: ApiError) => { setProblem(e.message); if (e.code === "offline") { wasOnline.current = false; setOnline(false); } });
  }, [memory, asOf]);
  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => { setCatalog(null); }, [memory]);

  useEffect(() => {
    const check = () => api.health().then((h) => setModel(h.local_model)).catch(() => setModel("off"));
    check();
    const id = window.setInterval(check, 15000);
    return () => window.clearInterval(id);
  }, []);

  // Evidence from elsewhere (an agent over MCP, a script) is announced, gathered for a moment so that one piece of
  // evidence with several facts, or a burst, reads as one toast. What this window sent, and messages the local model
  // read (they have their own toast), are not news; a bulk load (a demo, an import) announces itself.
  const arriving = useRef<Decision[]>([]);
  const gather = useRef<number | undefined>(undefined);
  const viaInbox = useRef(new Set<string>());
  const announce = useCallback(() => {
    const fresh = arriving.current.filter((d) => !own.observations.has(d.observation) && !viaInbox.current.has(d.observation));
    arriving.current = [];
    const observations = new Set(fresh.map((d) => d.observation));
    if (fresh.length === 0 || observations.size > 25) return;
    const sources = [...new Set(fresh.map((d) => d.source ?? "A source"))];
    const facts = fresh.filter((d) => d.fact);
    const first = facts[0];
    const tally = new Map<string, number>();
    for (const d of fresh) tally.set(ACTION[d.action]?.label ?? d.action, (tally.get(ACTION[d.action]?.label ?? d.action) ?? 0) + 1);
    const counted = [...tally].map(([label, n]) => `${n} ${label.toLowerCase()}`).join(" · ");
    const open = (f: FactRef) => navigate({ ...routeRef.current, page: "facts", fact: f, t: null, k: null }, true);
    toast({
      tone: fresh.some((d) => d.action === "defer") ? "warn" : "info",
      title: observations.size === 1
        ? `${sources[0]} · ${facts.length === 1 ? `${nameOf(first.fact!.entity)} · ${attr(first.fact!.attribute)}` : `${facts.length} facts`}`
        : `${observations.size} pieces of evidence from ${sources[0]}${sources.length > 1 ? ` and ${sources.length - 1} more` : ""}`,
      text: facts.length === 1
        ? `${ACTION[first.action]?.label ?? first.action}${first.value !== undefined ? ` · ${stated(first.value, first.fact!.member)}` : ""}`
        : counted,
      action: facts.length === 1 ? { label: "Open fact", run: () => open(first.fact!) }
        : { label: "Activity", run: () => navigate({ ...routeRef.current, page: "activity", filter: null }, true) },
    });
  }, [navigate, toast]);

  // Live decisions: the activity feed grows, views that depend on the catalog refetch once things settle.
  useEffect(() => {
    if (!memory) return;
    api.ledger(memory, { limit: 120 }).then((r) => { setDecisions(r.decisions); setInbox(r.inbox); }).catch(() => {});
    return listen(memory, {
      decision: (d) => {
        setDecisions((all) => (all.some((x) => x.seq === d.seq) ? all : [d, ...all].slice(0, 300)));
        window.clearTimeout(bump.current);
        bump.current = window.setTimeout(() => { setVersion((v) => v + 1); refresh(); }, 300);
        arriving.current.push(d);
        window.clearTimeout(gather.current);
        gather.current = window.setTimeout(announce, 700);
      },
      state: (up) => {
        // back after a drop: fetch everything again, since decisions may have been made meanwhile
        if (up && !wasOnline.current) { setVersion((v) => v + 1); refresh(); }
        wasOnline.current = up;
        setOnline(up);
      },
      message: (m) => {
        setInbox((all) => [m, ...all.filter((x) => x.inbox !== m.inbox)].slice(0, 30));
        if (m.observation) viaInbox.current.add(m.observation);
        if (m.status === "done") toast({ tone: "ok", title: "Message read", text: m.note ?? undefined });
        if (m.status === "failed") toast({ tone: "bad", title: "Could not read a message", text: m.note ?? undefined });
      },
    });
  }, [memory, refresh, toast, announce]);

  const value = useMemo<Mesh>(() => ({
    route,
    go: (page) => navigate({ ...route, page, filter: page === route.page ? route.filter : null }, true),
    openFact: (f, t = null, k = null) => navigate({ ...route, page: "facts", fact: f, t, k }, true),
    openFacts: (filter) => navigate({ ...route, page: "facts", fact: null, t: null, k: null, filter }, true),
    setTimes: (t, k) => navigate({ ...route, t, k }, false),
    openGraph: (subject, view = null) => navigate({ ...route, page: "graph", subject, view }, true),
    memories,
    reload: loadMemories,
    setMemory: (m) => navigate({ memory: m, page: route.page, fact: null, t: null, k: null, subject: null, filter: null, view: null, at: null }, true),
    catalog, refresh, bump: () => { setVersion((v) => v + 1); refresh(); }, problem, online, model, version, decisions, inbox,
    theme, setTheme, remember, setRemember, palette, setPalette, tour, setTour, settle, setSettle,
    asOf, setAsOf: (t) => navigate({ ...routeRef.current, at: t === null ? null : Math.round(t) }, false),
  }), [route, navigate, memories, loadMemories, catalog, refresh, problem, online, model, version, decisions, inbox, theme, setTheme, remember, palette, tour, settle, asOf]);

  return <MeshContext.Provider value={value}>{children}</MeshContext.Provider>;
}

/** A decision as one line: "pay-api-01 · Default Python" and what happened. */
export function describe(d: Decision): { subject: string; what: string } {
  return {
    subject: d.fact ? `${d.fact.entity} · ${attr(d.fact.attribute)}` : d.observation,
    what: firstSentence(d.reason),
  };
}
