// A memory as a file: export it, rebuild it from an export (its evidence is replayed, so it decides the same way),
// or delete it after typing its name.
import { Download, FileUp, Trash2, X } from "lucide-react";
import { Dialog } from "radix-ui";
import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { num } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { Button, useToast } from "../ui/kit";

type Toast = ReturnType<typeof useToast>;
type ExportDoc = { format?: string; version?: number; memory?: string; domain?: string; exported_at?: string;
                   counts?: { observations: number; claims: number; subjects: number }; observations?: unknown[] };

/** Download everything needed to rebuild the memory, as `<name>.memorymesh.json`. */
export async function exportMemory(name: string, toast: Toast) {
  try {
    const doc = await api.exportMemory(name);
    const url = URL.createObjectURL(new Blob([JSON.stringify(doc)], { type: "application/json" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: `${name}.memorymesh.json` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast({ tone: "ok", title: `Exported ${name}`, text: `${num(doc.counts.observations)} pieces of evidence, ready to import anywhere` });
  } catch (e) {
    toast({ tone: "bad", title: "Could not export", text: (e as Error).message });
  }
}

function Head({ icon, title, sub, tone }: { icon: React.ReactNode; title: string; sub: string; tone?: "bad" }) {
  return (
    <div className="dialog-head">
      <span className={`dialog-icon${tone ? ` ${tone}` : ""}`}>{icon}</span>
      <div className="grow">
        <Dialog.Title asChild><h2>{title}</h2></Dialog.Title>
        <Dialog.Description asChild><p>{sub}</p></Dialog.Description>
      </div>
      <Dialog.Close asChild><Button size="sm" icon variant="ghost" aria-label="Close"><X size={16} /></Button></Dialog.Close>
    </div>
  );
}

export function ImportDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { memories, reload, setMemory } = useMesh();
  const toast = useToast();
  const [doc, setDoc] = useState<ExportDoc | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);

  useEffect(() => { if (open) { setDoc(null); setName(""); setError(null); setBusy(false); } }, [open]);

  const read = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    try {
      const parsed = JSON.parse(await file.text()) as ExportDoc;
      if (parsed.format !== "memorymesh.export") throw new Error("not an export");
      setDoc(parsed);
      const base = parsed.memory ?? file.name.replace(/\.memorymesh\.json$|\.json$/, "");
      setName((memories ?? []).includes(base) ? `${base}-copy` : base);
    } catch {
      setDoc(null);
      setError("This file is not a MemoryMesh export. Export one from the memory menu, or with `mm export`.");
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!doc || !name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api.importMemory(name.trim(), doc);
      toast({ tone: "ok", title: `Imported ${r.memory}`, text: `${num(r.claims)} claims about ${num(r.subjects)} subjects, rebuilt from its evidence` });
      onOpenChange(false);
      reload();
      setMemory(r.memory);
    } catch (err) {
      const a = err as ApiError;
      setError([a.message, a.hint].filter(Boolean).join(" "));
      setBusy(false);
    }
  };

  const count = doc?.observations?.length ?? doc?.counts?.observations ?? 0;
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="dialog">
          <form onSubmit={submit}>
            <Head icon={<FileUp size={17} />} title="Import a memory"
                  sub="Rebuilds a memory from an export file. Its evidence is replayed in order, so it decides exactly as before." />
            <div className="dialog-body">
              <label className={`drop${over ? " over" : ""}${doc ? " done" : ""}`}
                     onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
                     onDrop={(e) => { e.preventDefault(); setOver(false); read(e.dataTransfer.files[0]); }}>
                <input type="file" accept=".json,application/json" hidden onChange={(e) => read(e.target.files?.[0])} />
                {doc ? (
                  <>
                    <b>{doc.memory}</b>
                    <span>{doc.domain} · {num(count)} pieces of evidence{doc.exported_at ? ` · exported ${new Date(doc.exported_at).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}` : ""}</span>
                  </>
                ) : (
                  <><FileUp size={20} /><b>Choose an export, or drop it here</b><span>A .memorymesh.json file</span></>
                )}
              </label>
              {doc && (
                <label className="field"><span>Name</span>
                  <input className="input" value={name} onChange={(e) => setName(e.target.value.toLowerCase())} autoFocus
                         pattern="[a-z0-9][a-z0-9._\-]{0,62}" title="Lowercase letters, digits, dots, dashes or underscores" />
                </label>
              )}
              {error && <p className="settle-error" role="alert">{error}</p>}
            </div>
            <div className="dialog-foot">
              <Dialog.Close asChild><Button type="button" variant="ghost">Cancel</Button></Dialog.Close>
              <Button variant="primary" disabled={!doc || !name.trim() || busy}>
                {busy ? `Replaying ${num(count)} pieces of evidence…` : "Import"}
              </Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function DeleteDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { route, catalog, reload } = useMesh();
  const toast = useToast();
  const name = route.memory ?? "";
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { if (open) { setTyped(""); setBusy(false); setError(null); } }, [open]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (typed !== name) return;
    setBusy(true);
    try {
      const r = await api.deleteMemory(name);
      toast({ tone: "ok", title: `Deleted ${r.deleted}`, text: `${num(r.observations)} pieces of evidence and ${num(r.claims)} claims removed` });
      onOpenChange(false);
      reload();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  const counts = catalog?.tenant === name ? catalog.counts : null;
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="dialog">
          <form onSubmit={submit}>
            <Head icon={<Trash2 size={17} />} tone="bad" title={`Delete ${name}?`}
                  sub={`This removes ${counts ? `its ${num(counts.observations)} pieces of evidence, ${num(counts.claims)} claims and every decision` : "everything in it"}. It cannot be undone.`} />
            <div className="dialog-body">
              <div className="row" style={{ justifyContent: "space-between" }}>
                <span className="muted small">Keep a copy you can import later.</span>
                <Button type="button" size="sm" variant="secondary" onClick={() => exportMemory(name, toast)}><Download size={14} /> Export first</Button>
              </div>
              <label className="field"><span>Type <b>{name}</b> to confirm</span>
                <input className="input" value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus autoComplete="off" spellCheck={false} />
              </label>
              {error && <p className="settle-error" role="alert">{error}</p>}
            </div>
            <div className="dialog-foot">
              <Dialog.Close asChild><Button type="button" variant="ghost">Cancel</Button></Dialog.Close>
              <Button variant="danger" disabled={typed !== name || busy}>{busy ? "Deleting…" : `Delete ${name}`}</Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
