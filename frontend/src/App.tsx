import { Activity, BookText, Check, ChevronsUpDown, Compass, Cpu, Download, FileUp, LayoutGrid, ListTree, Monitor, Moon, Network, Plug, Plus, RotateCcw, Search, Sun, Trash2, Unplug } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { useEffect, useLayoutEffect, useRef, useState, ViewTransition, type MouseEvent } from "react";
import { api } from "./api";
import { CommandPalette } from "./components/CommandPalette";
import { DeleteDialog, exportMemory, ImportDialog } from "./components/MemoryDialogs";
import { RememberDialog } from "./components/RememberDialog";
import { SettleDialog } from "./components/SettleDialog";
import { TimeControl, TimeProvider, TimeStrip } from "./components/TimeTravel";
import { Tour, TourInvite } from "./components/Tour";
import { useMesh, type Page, type Theme } from "./lib/mesh";
import { ActivityPage } from "./pages/Activity";
import { ConnectPage } from "./pages/Connect";
import { FactsPage } from "./pages/Facts";
import { GraphPage } from "./pages/Graph";
import { OverviewPage } from "./pages/Overview";
import { Mark } from "./ui/brand";
import { Button, Kbd, Tip, useToast } from "./ui/kit";

const NAV: { page: Page; label: string; icon: typeof LayoutGrid }[] = [
  { page: "overview", label: "Overview", icon: LayoutGrid },
  { page: "facts", label: "Facts", icon: ListTree },
  { page: "graph", label: "Graph", icon: Network },
  { page: "activity", label: "Activity", icon: Activity },
  { page: "connect", label: "Connect", icon: Plug },
];

export function App() {
  const mesh = useMesh();
  const { route, setPalette, setRemember } = mesh;
  // A new page starts at its top (set before the view transition captures it).
  const panel = useRef<HTMLElement>(null);
  useLayoutEffect(() => { panel.current?.scrollTo({ top: 0 }); }, [route.page, route.memory]);

  // Keyboard: ⌘K or / searches, N remembers. Never while typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && (e.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName));
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette("keys"); return; }
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "/") { e.preventDefault(); setPalette("keys"); }
      if (e.key.toLowerCase() === "n") { e.preventDefault(); setRemember(true); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setPalette, setRemember]);

  if (mesh.problem && !mesh.catalog) return <Offline message={mesh.problem} />;
  if (mesh.memories && mesh.memories.length === 0) return <FirstRun />;

  const title = NAV.find((n) => n.page === route.page)!.label;
  return (
    <TimeProvider>
    <div className="shell">
      <Rail />
      {/* moving to another page crossfades the panel (page changes run as transitions); nothing else animates it */}
      <ViewTransition default="none" update="page-swap">
      <main ref={panel} className={`panel page-${route.page}${mesh.asOf !== null ? " past" : ""}`}>
        <header className="header">
          <h1>{title}</h1>
          <div className="grow" />
          <TimeControl />
          <button className="search-btn" data-tour="ask" onClick={() => setPalette(true)} aria-keyshortcuts="Control+K Meta+K">
            <Search size={15} /> <span>Search or ask</span>
          </button>
          <Tip content={<span>Add evidence <Kbd>N</Kbd></span>}>
            <Button variant="primary" onClick={() => setRemember(true)}><Plus size={16} /> Remember</Button>
          </Tip>
        </header>
        <TimeStrip />
        <ConnectionStrip />
        <div className="content">
          {route.page === "overview" && <OverviewPage />}
          {route.page === "facts" && <FactsPage />}
          {route.page === "graph" && <GraphPage />}
          {route.page === "activity" && <ActivityPage />}
          {route.page === "connect" && <ConnectPage />}
        </div>
      </main>
      </ViewTransition>
      <RememberDialog />
      <SettleDialog />
      <CommandPalette />
      <Tour />
      {route.page === "overview" && mesh.catalog && <TourInvite />}
    </div>
    </TimeProvider>
  );
}

/* ------------------------------------------------------------------ rail */
// Icons only; the rail widens over the page on hover or keyboard focus to show labels.
// It stays open while one of its menus is open, so the pointer can travel into the menu.
// Picking a page closes it at once ("resting") until the pointer leaves; hovering again opens it.
function Rail() {
  const { route, go, catalog, setTour } = useMesh();
  const [menus, setMenus] = useState(0);
  const [resting, setResting] = useState(false);
  const hold = (open: boolean) => setMenus((n) => Math.max(0, n + (open ? 1 : -1)));
  const facts = catalog?.subjects.reduce((n, s) => n + s.facts.length, 0);
  const counts: Partial<Record<Page, number | undefined>> = { facts, activity: catalog?.counts.decisions };
  const pick = (page: Page, e: MouseEvent<HTMLButtonElement>) => {
    go(page);
    // A pointer click lets the rail fold away; keyboard activation (detail 0) keeps focus for the next key.
    if (e.detail > 0) { e.currentTarget.blur(); setResting(true); }
  };
  const navBox = useRef<HTMLDivElement>(null);
  const [navPill, setNavPill] = useState<{ y: number; h: number } | null>(null);
  useLayoutEffect(() => {
    const el = navBox.current;
    if (!el) return;
    const place = () => {
      const on = el.querySelector<HTMLElement>(':scope > [aria-current="page"]');
      setNavPill(on ? { y: on.offsetTop, h: on.offsetHeight } : null);
    };
    place();
    const watch = new MutationObserver(place);
    watch.observe(el, { subtree: true, attributes: true, attributeFilter: ["aria-current"] });
    const size = new ResizeObserver(place);
    size.observe(el);
    return () => { watch.disconnect(); size.disconnect(); };
  }, []);
  return (
    <nav className={`rail${menus ? " held" : ""}${resting ? " resting" : ""}`} aria-label="Main" onPointerLeave={() => setResting(false)}>
      <div className="rail-inner">
        <div className="rail-brand">
          <Mark size={30} />
          <span className="rail-label brand-name">MemoryMesh</span>
        </div>
        <MemorySwitcher onOpenChange={hold} />
        <div className="rail-sep" />
        {/* the page shown is carried by a raised glass pill that slides between the pages on a spring */}
        <div ref={navBox} className="rail-nav">
          {navPill && <span className="rail-pill" aria-hidden="true" style={{ transform: `translateY(${navPill.y}px)`, height: navPill.h }} />}
          {NAV.map(({ page, label, icon: Icon }) => (
            <button key={page} className="rail-item" aria-current={route.page === page ? "page" : undefined} onClick={(e) => pick(page, e)} aria-label={label}
                    data-tour={page === "connect" ? "connect" : undefined}>
              <Icon size={19} strokeWidth={1.6} />
              <span className="rail-label">{label}</span>
              {counts[page] !== undefined && <span className="rail-count">{counts[page]?.toLocaleString("en-US")}</span>}
            </button>
          ))}
        </div>
        <div className="grow" />
        <button className="rail-item" onClick={() => setTour(true)} aria-label="Take the tour">
          <Compass size={19} strokeWidth={1.6} />
          <span className="rail-label">Take the tour</span>
        </button>
        <a className="rail-item" href="/docs" target="_blank" rel="noreferrer" aria-label="API reference">
          <BookText size={19} strokeWidth={1.6} />
          <span className="rail-label">API reference</span>
        </a>
        <ThemeMenu onOpenChange={hold} />
        <ModelStatus />
      </div>
    </nav>
  );
}

function MemorySwitcher({ onOpenChange }: { onOpenChange: (open: boolean) => void }) {
  const { memories, route, setMemory, catalog } = useMesh();
  const toast = useToast();
  const [importing, setImporting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const name = route.memory ?? "—";
  return (
    <>
    <ImportDialog open={importing} onOpenChange={setImporting} />
    <DeleteDialog open={deleting} onOpenChange={setDeleting} />
    <DropdownMenu.Root onOpenChange={onOpenChange}>
      <DropdownMenu.Trigger asChild>
        <button className="rail-item memory" aria-label={`Memory: ${name}. Switch memory`}>
          <span className="memory-glyph">{name.slice(0, 1)}</span>
          <span className="rail-label stack">
            <span className="memory-name">{name}</span>
            <span className="memory-domain">{catalog?.domain.pack ?? "memory"}</span>
          </span>
          <ChevronsUpDown size={14} className="rail-label" />
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content className="menu" side="right" align="start" sideOffset={10}>
          <DropdownMenu.Label className="menu-label">Memories</DropdownMenu.Label>
          {(memories ?? []).map((m) => (
            <DropdownMenu.Item key={m} className="menu-item" onSelect={() => setMemory(m)}>
              <span className="memory-glyph sm">{m.slice(0, 1)}</span>{m}
              {m === route.memory && <Check size={15} style={{ marginLeft: "auto" }} />}
            </DropdownMenu.Item>
          ))}
          <DropdownMenu.Separator className="menu-sep" />
          {route.memory && (
            <DropdownMenu.Item className="menu-item" onSelect={() => exportMemory(route.memory!, toast)}>
              <Download size={15} /> Export {route.memory}
            </DropdownMenu.Item>
          )}
          <DropdownMenu.Item className="menu-item" onSelect={() => setImporting(true)}><FileUp size={15} /> Import a memory…</DropdownMenu.Item>
          {route.memory && (
            <DropdownMenu.Item className="menu-item danger" onSelect={() => setDeleting(true)}><Trash2 size={15} /> Delete {route.memory}…</DropdownMenu.Item>
          )}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
    </>
  );
}

function ThemeMenu({ onOpenChange }: { onOpenChange: (open: boolean) => void }) {
  const { theme, setTheme } = useMesh();
  const options: { value: Theme; icon: typeof Sun; label: string }[] = [
    { value: "dark", icon: Moon, label: "Dark" }, { value: "light", icon: Sun, label: "Light" }, { value: "system", icon: Monitor, label: "System" },
  ];
  const current = options.find((o) => o.value === theme) ?? options[0];
  const Icon = current.icon;
  return (
    <DropdownMenu.Root onOpenChange={onOpenChange}>
      <DropdownMenu.Trigger asChild>
        <button className="rail-item" aria-label={`Theme: ${current.label}`}>
          <Icon size={19} strokeWidth={1.6} />
          <span className="rail-label">Theme</span>
          <span className="rail-count">{current.label}</span>
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content className="menu" side="right" align="end" sideOffset={10}>
          {options.map(({ value, icon: OptionIcon, label }) => (
            <DropdownMenu.Item key={value} className="menu-item" onSelect={() => setTheme(value)}>
              <OptionIcon size={15} />{label}
              {theme === value && <Check size={15} style={{ marginLeft: "auto" }} />}
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

function ModelStatus() {
  const { model } = useMesh();
  const ready = model !== "off" && model !== "offline";
  return (
    <div className="rail-item static" role="status"
         aria-label={ready ? "Local model ready" : "Local model offline: typed facts work, messages wait in the inbox"}>
      <span className="icon-with-dot"><Cpu size={19} strokeWidth={1.6} /><span className={`status-dot${ready ? " ok" : ""}`} /></span>
      <span className="rail-label stack">
        <span>{ready ? "Local model ready" : "Local model offline"}</span>
        <span className="memory-domain">{ready ? "Messages are read on this machine" : "Messages wait in the inbox"}</span>
      </span>
    </div>
  );
}

/* ------------------------------------------------------- empty and error */
function FirstRun() {
  const { reload } = useMesh();
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [connect, setConnect] = useState(false);
  const load = async (name: "fleet" | "pytorch" | "llamacpp") => {
    setBusy(name);
    try {
      await api.loadDemo(name);
      window.history.replaceState(null, "", `#/${name}/overview`);
      reload();
    } catch (e) {
      toast({ tone: "bad", title: "Could not load the demo", text: (e as Error).message });
      setBusy(null);
    }
  };
  return (
    <div className="solo">
      <div className={`first-run${connect ? " wide" : ""}`}>
        <Mark size={48} />
        <h1>Memory that knows what changed, and when</h1>
        <p>Explore a year of llama.cpp development, eight days of a real bug hunt in PyTorch, or a week of fleet operations;
           or connect an agent and start remembering.</p>
        <div className="row" style={{ justifyContent: "center", flexWrap: "wrap" }}>
          <Button variant="primary" onClick={() => load("llamacpp")} disabled={!!busy}>{busy === "llamacpp" ? "Loading a year of llama.cpp…" : "Load the llama.cpp year"}</Button>
          <Button variant="secondary" onClick={() => load("pytorch")} disabled={!!busy}>{busy === "pytorch" ? "Loading 4,700 claims…" : "Load the PyTorch bug hunt"}</Button>
          <Button variant="secondary" onClick={() => load("fleet")} disabled={!!busy}>{busy === "fleet" ? "Loading…" : "Load the fleet demo"}</Button>
          {!connect && <Button variant="ghost" onClick={() => setConnect(true)}>Connect an agent</Button>}
        </div>
        {connect && <div style={{ marginTop: 32, textAlign: "left" }}><ConnectPage /></div>}
      </div>
    </div>
  );
}

/** While the server cannot be reached: what is on screen stays, and a strip says so. The live stream reconnects by
 *  itself, and everything is fetched again when it does. */
function ConnectionStrip() {
  const { online, bump } = useMesh();
  if (online) return null;
  return (
    <div className="conn-strip" role="status">
      <span className="conn-dot" />
      <span><b>Can't reach MemoryMesh.</b> <span className="muted">Showing what was loaded; it reconnects by itself.</span></span>
      <div className="grow" />
      <Button size="sm" variant="ghost" onClick={bump}>Try now</Button>
    </div>
  );
}

function Offline({ message }: { message: string }) {
  return (
    <div className="solo">
      <div className="first-run">
        <span className="big-icon"><Unplug size={22} /></span>
        <h1>Can't reach MemoryMesh</h1>
        <p>{message}</p>
        <Button variant="secondary" onClick={() => window.location.reload()}><RotateCcw size={15} /> Try again</Button>
      </div>
    </div>
  );
}
