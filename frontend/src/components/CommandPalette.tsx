import { Activity, CornerDownLeft, LayoutGrid, ListTree, Monitor, Moon, Network, Plug, Plus, Search, Sun } from "lucide-react";
import { Dialog, VisuallyHidden } from "radix-ui";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { FactRef } from "../api";
import { attr, ctx, value } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { Kbd } from "../ui/kit";

type Item = { id: string; group: string; label: ReactNode; text: string; hint?: string; icon: ReactNode; run: () => void };

export function CommandPalette() {
  const mesh = useMesh();
  const { palette, setPalette, catalog, go, openFact, openGraph, setRemember, setTheme } = mesh;
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => { if (palette) { setQ(""); setActive(0); } }, [palette]);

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

  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = items.filter((i) => words.every((w) => i.text.includes(w) || i.id.toLowerCase().includes(w)));
    return words.length ? hits.slice(0, 40)
      : hits.filter((i) => i.group !== "Facts" && i.group !== "Lineage graphs").concat(hits.filter((i) => i.group === "Facts").slice(0, 6));
  }, [items, q]);

  useEffect(() => { setActive(0); }, [q]);
  useEffect(() => {
    list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const onKey = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(shown.length - 1, a + 1)); }
    if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
    if (e.key === "Enter") { e.preventDefault(); shown[active]?.run(); }
  };

  let lastGroup = "";
  return (
    <Dialog.Root open={palette} onOpenChange={setPalette}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="dialog palette" aria-describedby={undefined} onKeyDown={onKey}>
          <VisuallyHidden.Root><Dialog.Title>Search</Dialog.Title></VisuallyHidden.Root>
          <div className="palette-input">
            <Search size={17} color="var(--text-3)" />
            <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search facts, pages and actions…"
                   aria-label="Search" aria-controls="palette-list" aria-activedescendant={shown[active]?.id} role="combobox" aria-expanded="true" />
            <Kbd>Esc</Kbd>
          </div>
          <div className="palette-list" id="palette-list" role="listbox" ref={list}>
            {shown.length === 0 && <div className="empty small">Nothing matches “{q}”.</div>}
            {shown.map((item, index) => {
              const head = item.group !== lastGroup ? <div className="palette-group" key={`g-${item.group}`}>{item.group}</div> : null;
              lastGroup = item.group;
              return [
                head,
                <button key={item.id} id={item.id} role="option" aria-selected={index === active} data-index={index} data-active={index === active}
                        className="palette-item" onMouseMove={() => setActive(index)} onClick={item.run}>
                  {item.icon}
                  <span className="truncate">{item.label}</span>
                  {item.hint && <span className="hint">{item.hint}</span>}
                  {index === active && <CornerDownLeft size={14} style={{ marginLeft: item.hint ? 4 : "auto" }} />}
                </button>,
              ];
            })}
          </div>
          <div className="palette-foot">
            <span><Kbd>↑</Kbd><Kbd>↓</Kbd> move</span><span><Kbd>↵</Kbd> open</span><span><Kbd>N</Kbd> remember</span>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
