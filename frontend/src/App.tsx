import { Activity, Check, ChevronsUpDown, LayoutGrid, ListTree, Monitor, Moon, Network, Plug, Plus, RotateCcw, Search, Sun, Unplug } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { useEffect, useState } from "react";
import { api } from "./api";
import { CommandPalette } from "./components/CommandPalette";
import { RememberDialog } from "./components/RememberDialog";
import { useMesh, type Page, type Theme } from "./lib/mesh";
import { ActivityPage } from "./pages/Activity";
import { ConnectPage } from "./pages/Connect";
import { FactsPage } from "./pages/Facts";
import { GraphPage } from "./pages/Graph";
import { OverviewPage } from "./pages/Overview";
import { Mark } from "./ui/brand";
import { Button, Dot, Kbd, MOD, Tip, useToast } from "./ui/kit";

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

  // Keyboard: ⌘K or / searches, N remembers. Never while typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && (e.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName));
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette(true); return; }
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "/") { e.preventDefault(); setPalette(true); }
      if (e.key.toLowerCase() === "n") { e.preventDefault(); setRemember(true); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setPalette, setRemember]);

  if (mesh.problem && !mesh.catalog) return <Offline message={mesh.problem} />;
  if (mesh.memories && mesh.memories.length === 0) return <FirstRun />;

  const title = NAV.find((n) => n.page === route.page)!.label;
  return (
    <div className="shell">
      <Sidebar />
      <main className="main">
        <header className="header">
          <h1>{title}</h1>
          <div className="grow" />
          <Button variant="secondary" className="search-btn" onClick={() => setPalette(true)}>
            <Search size={15} /> Search facts and pages <Kbd>{MOD} K</Kbd>
          </Button>
          <Tip content={<span>Add evidence <Kbd>N</Kbd></span>}>
            <Button variant="primary" onClick={() => setRemember(true)}><Plus size={16} /> Remember</Button>
          </Tip>
        </header>
        <div className="content">
          {route.page === "overview" && <OverviewPage />}
          {route.page === "facts" && <FactsPage />}
          {route.page === "graph" && <GraphPage />}
          {route.page === "activity" && <ActivityPage />}
          {route.page === "connect" && <ConnectPage />}
        </div>
      </main>
      <RememberDialog />
      <CommandPalette />
    </div>
  );
}

function Sidebar() {
  const { route, go, catalog, decisions } = useMesh();
  const facts = catalog?.subjects.reduce((n, s) => n + s.facts.length, 0);
  const counts: Partial<Record<Page, number | undefined>> = { facts, activity: catalog?.counts.decisions ?? decisions.length };
  return (
    <aside className="sidebar">
      <div className="brand"><Mark /><span className="brand-name">MemoryMesh</span></div>
      <MemorySwitcher />
      <nav aria-label="Main">
        {NAV.map(({ page, label, icon: Icon }) => (
          <button key={page} className="nav-item" aria-current={route.page === page ? "page" : undefined} onClick={() => go(page)}>
            <Icon size={16} strokeWidth={1.75} />
            {label}
            {counts[page] !== undefined && <span className="count">{counts[page]}</span>}
          </button>
        ))}
      </nav>
      <div className="sidebar-foot">
        <ModelStatus />
        <ThemeSwitch />
      </div>
    </aside>
  );
}

function MemorySwitcher() {
  const { memories, route, setMemory, catalog } = useMesh();
  const name = route.memory ?? "—";
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button className="switcher" aria-label="Switch memory">
          <span className="glyph">{name.slice(0, 1)}</span>
          <span className="grow stack">
            <span className="truncate" style={{ fontWeight: 600, fontSize: 13.5 }}>{name}</span>
            <span className="truncate faint small">{catalog?.domain.pack ?? "memory"}</span>
          </span>
          <ChevronsUpDown size={15} color="var(--text-3)" />
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content className="menu" align="start" sideOffset={6}>
          <DropdownMenu.Label className="menu-label">Memories</DropdownMenu.Label>
          {(memories ?? []).map((m) => (
            <DropdownMenu.Item key={m} className="menu-item" onSelect={() => setMemory(m)}>
              <span className="glyph-sm">{m.slice(0, 1)}</span>{m}
              {m === route.memory && <Check size={15} style={{ marginLeft: "auto" }} />}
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
    <Tip side="right" content={ready ? "Free-text messages are read on this machine." : "Typed facts work. Messages wait in the inbox until a local model runs."}>
      <div className="status-line">
        <Dot tone={ready ? "ok" : "mute"} />
        <span className="grow truncate">{ready ? "Local model ready" : "Local model offline"}</span>
      </div>
    </Tip>
  );
}

function ThemeSwitch() {
  const { theme, setTheme } = useMesh();
  const options: { value: Theme; icon: typeof Sun; label: string }[] = [
    { value: "light", icon: Sun, label: "Light" }, { value: "dark", icon: Moon, label: "Dark" }, { value: "system", icon: Monitor, label: "System" },
  ];
  return (
    <div className="segmented theme" role="radiogroup" aria-label="Theme">
      {options.map(({ value, icon: Icon, label }) => (
        <Tip key={value} content={label}>
          <button role="radio" aria-checked={theme === value} aria-selected={theme === value} aria-label={label} onClick={() => setTheme(value)}>
            <Icon size={14} />
          </button>
        </Tip>
      ))}
    </div>
  );
}

function FirstRun() {
  const { reload } = useMesh();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [connect, setConnect] = useState(false);
  const load = async () => {
    setBusy(true);
    try {
      await api.loadDemo("fleet");
      window.history.replaceState(null, "", "#/fleet/overview");
      reload();
    } catch (e) {
      toast({ tone: "bad", title: "Could not load the demo", text: (e as Error).message });
      setBusy(false);
    }
  };
  return (
    <div className={`first-run${connect ? " wide" : ""}`}>
      <Mark size={44} />
      <h1>Memory that knows what changed, and when</h1>
      <p>Load a week of fleet operations to explore, or connect an agent and start remembering.</p>
      <div className="row" style={{ justifyContent: "center" }}>
        <Button variant="primary" onClick={load} disabled={busy}>{busy ? "Loading…" : "Load the fleet demo"}</Button>
        {!connect && <Button variant="secondary" onClick={() => setConnect(true)}>Connect an agent</Button>}
      </div>
      {connect && <div style={{ marginTop: 32, textAlign: "left" }}><ConnectPage /></div>}
    </div>
  );
}

function Offline({ message }: { message: string }) {
  return (
    <div className="first-run">
      <span className="big-icon"><Unplug size={22} /></span>
      <h1>Can't reach MemoryMesh</h1>
      <p>{message}</p>
      <Button variant="secondary" onClick={() => window.location.reload()}><RotateCcw size={15} /> Try again</Button>
    </div>
  );
}
