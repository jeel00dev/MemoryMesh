import { CircleAlert, X } from "lucide-react";
import { Dialog } from "radix-ui";
import { useEffect, useMemo, useState, type FormEvent, type KeyboardEvent } from "react";
import { api, ApiError } from "../api";
import { ACTION, attr, summary } from "../lib/format";
import { useMesh } from "../lib/mesh";
import { Button, Dot, MOD, Segmented, useToast } from "../ui/kit";

type Mode = "fact" | "message";
type Kind = "observed" | "reported" | "planned";

export function RememberDialog() {
  const { remember, setRemember, catalog, route, bump, openFact, model } = useMesh();
  const toast = useToast();
  const [mode, setMode] = useState<Mode>("fact");
  const [entity, setEntity] = useState("");
  const [attribute, setAttribute] = useState("");
  const [val, setVal] = useState("");
  const [context, setContext] = useState<Record<string, string>>({});
  const [since, setSince] = useState("");
  const [kind, setKind] = useState<Kind>("observed");
  const [removed, setRemoved] = useState(false);
  const [source, setSource] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const attributes = useMemo(() => (catalog?.attributes ?? []).filter((a) => !a.derived), [catalog]);
  const sources = useMemo(() => [...(catalog?.sources ?? [])].sort((a, b) => b.authority - a.authority), [catalog]);
  const spec = attributes.find((a) => a.name === attribute);
  const contextValues = useMemo(() => {
    const seen: Record<string, Set<string>> = {};
    for (const s of catalog?.subjects ?? []) for (const f of s.facts) for (const [k, v] of Object.entries(f.context)) (seen[k] ??= new Set()).add(v);
    return Object.fromEntries(Object.entries(seen).map(([k, v]) => [k, [...v].sort()]));
  }, [catalog]);

  // Sensible starting values each time the dialog opens; the open fact, if any, fills the form.
  useEffect(() => {
    if (!remember || !catalog) return;
    setError(null);
    const fromRoute = route.fact && attributes.some((x) => x.name === route.fact!.attribute) ? route.fact.attribute : null;
    setAttribute((a) => fromRoute ?? (a || attributes[0]?.name || ""));
    if (route.fact) { setEntity(route.fact.entity); setContext(route.fact.context); }
    setSource((s) => s || sources[0]?.id || "");
  }, [remember, catalog, route.fact, attributes, sources]);

  useEffect(() => {
    if (mode === "message") setSource((s) => sources.find((x) => x.id === s && x.kind === "chat") ? s : (sources.find((x) => x.kind === "chat")?.id ?? s));
  }, [mode, sources]);

  const example = useMemo(() => {
    for (const subj of catalog?.subjects ?? []) for (const f of subj.facts) {
      if (f.attribute !== attribute) continue;
      if (f.member) return f.member;
      if (f.value !== null && f.value !== undefined && typeof f.value !== "boolean") return String(f.value);
    }
    return "";
  }, [catalog, attribute]);
  const ready = mode === "fact" ? !!(entity.trim() && attribute && val.trim() && source && (spec?.required_context ?? []).every((d) => context[d]))
                                : !!(text.trim() && source);

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!ready || busy || !route.memory) return;
    setBusy(true);
    setError(null);
    try {
      const body = mode === "fact"
        ? { source, facts: [{ entity: entity.trim(), attribute, value: val.trim(), context: pick(context, spec?.context ?? []),
                              since: since.trim() || undefined, kind, ...(spec?.cardinality === "many" && removed ? { present: false } : {}) }] }
        : { source, text: text.trim() };
      const result = await api.remember(route.memory, body);
      if (result.queued) {
        toast({ tone: "info", title: "Message queued",
                text: model === "offline" || model === "off" ? "It waits in the inbox until a local model runs." : "The local model is reading it." });
      } else {
        const d = result.decisions?.[0];
        if (d) {
          const verb = ACTION[d.action]?.label ?? d.action;
          const fact = d.fact;
          toast({ tone: d.action === "reject" || d.action === "defer" ? "warn" : "ok",
                  title: fact ? `${verb} · ${fact.entity}` : verb, text: summary(d.reason),
                  action: fact ? { label: "Open fact", run: () => openFact(fact) } : undefined });
        }
      }
      setVal(""); setText(""); setSince(""); setRemoved(false);
      setRemember(false);
      bump();
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError("error", (err as Error).message));
    } finally {
      setBusy(false);
    }
  };

  const onKey = (e: KeyboardEvent) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") submit();
  };

  return (
    <Dialog.Root open={remember} onOpenChange={setRemember}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="dialog" onKeyDown={onKey} aria-describedby="remember-desc">
          <form onSubmit={submit}>
            <div className="dialog-head">
              <div className="grow">
                <Dialog.Title asChild><h2>Remember</h2></Dialog.Title>
                <p id="remember-desc">MemoryMesh weighs it against what it already knows.</p>
              </div>
              <Dialog.Close asChild><Button size="sm" icon variant="ghost" aria-label="Close"><X size={16} /></Button></Dialog.Close>
            </div>
            <div className="dialog-body">
              <Segmented label="What to add">
                <button type="button" role="tab" aria-selected={mode === "fact"} onClick={() => setMode("fact")}>A fact</button>
                <button type="button" role="tab" aria-selected={mode === "message"} onClick={() => setMode("message")}>A message</button>
              </Segmented>

              {mode === "fact" ? (
                <>
                  <div className="fields">
                    <label className="field"><span>Subject</span>
                      <input className="input" list="mm-subjects" value={entity} onChange={(e) => setEntity(e.target.value)} placeholder={catalog?.subjects.find((x) => !spec?.entity_type || x.type === spec.entity_type)?.entity ?? "server-01"} autoFocus />
                      <datalist id="mm-subjects">{catalog?.subjects.map((s) => <option key={s.entity} value={s.entity} />)}</datalist>
                    </label>
                    <label className="field"><span>Fact</span>
                      <select className="input" value={attribute} onChange={(e) => setAttribute(e.target.value)}>
                        {attributes.map((a) => <option key={a.name} value={a.name}>{attr(a.name)}</option>)}
                      </select>
                    </label>
                    <label className="field"><span>{spec?.cardinality === "many" ? "Which one" : "Value"}</span>
                      <input className="input" value={val} onChange={(e) => setVal(e.target.value)} placeholder={example} />
                    </label>
                    {(spec?.context ?? []).map((dim) => (
                      <label className="field" key={dim}><span>{dim === "env" ? "Environment" : attr(dim)}</span>
                        <select className="input" value={context[dim] ?? ""} onChange={(e) => setContext({ ...context, [dim]: e.target.value })}>
                          <option value="" disabled>Choose…</option>
                          {(contextValues[dim] ?? []).map((v) => <option key={v} value={v}>{v}</option>)}
                        </select>
                      </label>
                    ))}
                    {spec?.cardinality === "many" && (
                      <label className="field"><span>State</span>
                        <Segmented label="State">
                          <button type="button" aria-selected={!removed} onClick={() => setRemoved(false)}>Installed</button>
                          <button type="button" aria-selected={removed} onClick={() => setRemoved(true)}>Removed</button>
                        </Segmented>
                      </label>
                    )}
                  </div>
                  <div className="fields">
                    <label className="field"><span>Source</span>
                      <SourceSelect value={source} onChange={setSource} sources={sources} />
                    </label>
                    <label className="field"><span>True since <span className="faint">· optional</span></span>
                      <input className="input" value={since} onChange={(e) => setSince(e.target.value)} placeholder="now, or “yesterday 18:00”" />
                    </label>
                  </div>
                  <div className="field"><span>It is</span>
                    <Segmented label="It is">
                      {(["observed", "reported", "planned"] as Kind[]).map((k) => (
                        <button type="button" key={k} aria-selected={kind === k} onClick={() => setKind(k)}>
                          {k === "observed" ? "Observed" : k === "reported" ? "Reported" : "Planned"}
                        </button>
                      ))}
                    </Segmented>
                  </div>
                </>
              ) : (
                <>
                  <label className="field"><span>Source</span>
                    <SourceSelect value={source} onChange={setSource} sources={sources} />
                  </label>
                  <label className="field"><span>Message</span>
                    <textarea className="input" rows={4} value={text} onChange={(e) => setText(e.target.value)} autoFocus
                              placeholder="search-01 prod is on 3.12 since this morning" />
                  </label>
                  <div className="row small muted">
                    <Dot tone={model === "offline" || model === "off" ? "mute" : "ok"} />
                    {model === "offline" || model === "off" ? "Local model offline: the message waits in the inbox." : "Read on this machine by the local model."}
                  </div>
                </>
              )}

              {error && (
                <div className="alert" role="alert">
                  <CircleAlert size={16} />
                  <div><div>{error.message}</div>{error.hint && <div className="muted">{error.hint}</div>}</div>
                </div>
              )}
            </div>
            <div className="dialog-foot">
              <Dialog.Close asChild><Button type="button" variant="ghost">Cancel</Button></Dialog.Close>
              <Button type="submit" variant="primary" disabled={!ready || busy}>
                {busy ? "Remembering…" : "Remember"} <span className="kbd-inline">{MOD} ↵</span>
              </Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function SourceSelect({ value, onChange, sources }: { value: string; onChange: (v: string) => void; sources: { id: string; name: string; authority: number }[] }) {
  return (
    <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
      {sources.map((s) => <option key={s.id} value={s.id}>{s.name} · weight {s.authority}</option>)}
    </select>
  );
}

const pick = (c: Record<string, string>, dims: string[]) => Object.fromEntries(dims.filter((d) => c[d]).map((d) => [d, c[d]]));
