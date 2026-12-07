import { Check, CircleAlert, CircleCheck, Copy, Info, X } from "lucide-react";
import { Tooltip } from "radix-ui";
import { createContext, useContext, useLayoutEffect, useMemo, useRef, useState, type ButtonHTMLAttributes, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import type { Tone } from "../lib/format";

export const MOD = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl";

/* ------------------------------------------------------------ segmented */
/** Where the chosen option (`aria-selected`) of a row of options sits, kept up to date as options change: for a
 *  glass pill that slides to it. Used by Segmented and by the tab lists. */
export function useSlidingPill<T extends HTMLElement>() {
  const box = useRef<T>(null);
  const [pill, setPill] = useState<{ x: number; w: number } | null>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const place = () => {
      const on = el.querySelector<HTMLElement>(':scope > [aria-selected="true"]');
      setPill(on ? { x: on.offsetLeft, w: on.offsetWidth } : null);
    };
    place();
    const watch = new MutationObserver(place);
    watch.observe(el, { subtree: true, childList: true, attributes: true, attributeFilter: ["aria-selected"] });
    const size = new ResizeObserver(place);
    size.observe(el);
    return () => { watch.disconnect(); size.disconnect(); };
  }, []);
  const node = pill ? <span className="seg-pill" aria-hidden="true" style={{ transform: `translateX(${pill.x}px)`, width: pill.w }} /> : null;
  return [box, node] as const;
}

/** Options side by side; a glass pill slides to the chosen one (`aria-selected`) on a spring, as in Apple's
 *  segmented controls. Children are the option buttons. */
export function Segmented({ label, className = "", children }: { label: string; className?: string; children: ReactNode }) {
  const [box, pill] = useSlidingPill<HTMLDivElement>();
  // left and right arrows choose the previous or next option, as in a tab list
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const options = [...(box.current?.querySelectorAll<HTMLButtonElement>(":scope > button:not(:disabled)") ?? [])];
    const at = options.findIndex((o) => o === document.activeElement || o.getAttribute("aria-selected") === "true");
    const next = options[(at + (e.key === "ArrowRight" ? 1 : -1) + options.length) % options.length];
    if (next) { e.preventDefault(); next.focus(); next.click(); }
  };
  return (
    <div ref={box} className={`segmented${pill ? " has-pill" : ""} ${className}`} role="tablist" aria-label={label} onKeyDown={onKeyDown}>
      {pill}
      {children}
    </div>
  );
}

/** A number that counts up to its value once, when it first appears (skipped when motion is reduced). */
export function useCountUp(value: number, ms = 480): number {
  const [shown, setShown] = useState(value);
  const done = useRef(false);
  useLayoutEffect(() => {
    if (done.current || value === 0 || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) { setShown(value); return; }
    done.current = true;
    const start = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / ms);
      const eased = 1 - (1 + 7 * t) * Math.exp(-7 * t);  // a critically damped spring, settled at the end
      setShown(t >= 1 ? value : Math.round(value * Math.min(1, eased / (1 - 8 * Math.exp(-7)))));
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [value, ms]);
  return shown;
}

/* ------------------------------------------------------------ reveal */
/** Content that opens and closes smoothly: its height eases between nothing and its natural size on a quick
 *  spring while it fades and settles into place. It stays mounted while it closes, then goes. */
export function Reveal({ open, children }: { open: boolean; children: ReactNode }) {
  const [mounted, setMounted] = useState(open);
  useLayoutEffect(() => { if (open) setMounted(true); }, [open]);
  if (!mounted) return null;
  return (
    <div className={`reveal${open ? " open" : ""}`}
         onTransitionEnd={(e) => { if (!open && e.target === e.currentTarget && e.propertyName === "height") setMounted(false); }}>
      {children}
    </div>
  );
}

/* ------------------------------------------------------------ full text */
/** What a source said, whatever its length: a one-liner or a summary shows whole; a long paragraph shows its first
 *  `lines` lines and a toggle to read all of it. Line breaks in the text are kept. */
export function FullText({ text, lines = 6, quote = true }: { text: string; lines?: number; quote?: boolean }) {
  const body = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [long, setLong] = useState(false);
  useLayoutEffect(() => {
    const el = body.current;
    if (el && !open) setLong(el.scrollHeight > el.clientHeight + 2);
  }, [text, lines, open]);
  const words = text.trim().split(/\s+/).length;
  return (
    <div className="quote-block full-text">
      <div ref={body} className={`full-text-body${open ? " open" : ""}${long && !open ? " clamped" : ""}`}
           style={{ "--lines": lines } as CSSProperties}>
        {quote ? `“${text}”` : text}
      </div>
      {(long || open) && (
        <button type="button" className="full-text-toggle" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? "Show less" : `Show all · ${words} words`}
        </button>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- button */
type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md"; icon?: boolean;
};
export function Button({ variant = "secondary", size = "md", icon, className = "", ...rest }: ButtonProps) {
  return <button className={`btn btn-${variant}${size === "sm" ? " btn-sm" : ""}${icon ? " btn-icon" : ""} ${className}`} {...rest} />;
}

/** Props that make a non-button element act like one: focusable, Enter and Space activate it. */
export const pressable = (run: () => void) => ({
  role: "button" as const, tabIndex: 0, onClick: run,
  onKeyDown: (e: { key: string; preventDefault: () => void }) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); run(); }
  },
});

/* ----------------------------------------------------------------- badge */
export function Badge({ tone = "mute", children, icon }: { tone?: Tone | "outline"; children: ReactNode; icon?: ReactNode }) {
  return <span className={`badge ${tone}`}>{icon}{children}</span>;
}
export const Dot = ({ tone }: { tone?: Tone }) => <span className={`dot ${tone ?? ""}`} />;
export const Kbd = ({ children }: { children: ReactNode }) => <kbd className="kbd">{children}</kbd>;

/* --------------------------------------------------------------- tooltip */
export function Tip({ content, children, side = "top" }: { content: ReactNode; children: ReactNode; side?: "top" | "bottom" | "left" | "right" }) {
  if (!content) return <>{children}</>;
  return (
    <Tooltip.Root delayDuration={250}>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content className="tooltip" side={side} sideOffset={6}>{content}</Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

/* ------------------------------------------------------------ code block */
export function CodeBlock({ code }: { code: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1400);
  };
  return (
    <pre className="code">
      <span className="copy">
        <Tip content={copied ? "Copied" : "Copy"}>
          <Button size="sm" icon variant="ghost" onClick={copy} aria-label="Copy">
            {copied ? <Check size={15} /> : <Copy size={15} />}
          </Button>
        </Tip>
      </span>
      {code}
    </pre>
  );
}

/* ----------------------------------------------------------------- empty */
export function Empty({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <span className="icon">{icon}</span>
      <div style={{ fontWeight: 600, color: "var(--text)" }}>{title}</div>
      {children && <div className="small">{children}</div>}
    </div>
  );
}

/* ---------------------------------------------------------------- toasts */
/** `undo`: the toast stays for its undo window (ms), shows the time left as a line, and pauses while pointed at. */
type Toast = { id: number; tone: "ok" | "warn" | "bad" | "info"; title: string; text?: string; action?: { label: string; run: () => void };
               undo?: number; tag?: string };
/** `toast(...)` shows one; `toast.dismiss(tag)` takes back those with that tag (an undo that no longer applies). */
type Push = ((t: Omit<Toast, "id">) => void) & { dismiss: (tag: string) => void };
const ToastContext = createContext<Push>(Object.assign(() => {}, { dismiss: () => {} }));
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useMemo<Push>(() => Object.assign((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    setToasts((all) => [...all.slice(-2), { ...t, id }]);
    if (!t.undo) setTimeout(() => setToasts((all) => all.filter((x) => x.id !== id)), 6000);
  }, { dismiss: (tag: string) => setToasts((all) => all.filter((x) => x.tag !== tag)) }), []);
  const icon = { ok: <CircleCheck size={18} color="var(--ok)" />, warn: <CircleAlert size={18} color="var(--warn)" />,
                 bad: <CircleAlert size={18} color="var(--bad)" />, info: <Info size={18} color="var(--accent-text)" /> };
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div className={`toast${t.undo ? " has-undo" : ""}`} key={t.id}>
            {t.undo && <span className="toast-time" style={{ animationDuration: `${t.undo}ms` }}
                             onAnimationEnd={() => setToasts((all) => all.filter((x) => x.id !== t.id))} />}
            {icon[t.tone]}
            <div className="grow">
              <div className="title">{t.title}</div>
              {t.text && <div className="text">{t.text}</div>}
              {t.action && (
                <Button size="sm" variant="secondary" style={{ marginTop: 8 }}
                        onClick={() => { t.action!.run(); setToasts((all) => all.filter((x) => x.id !== t.id)); }}>
                  {t.action.label}
                </Button>
              )}
            </div>
            <Button size="sm" icon variant="ghost" aria-label="Dismiss" onClick={() => setToasts((all) => all.filter((x) => x.id !== t.id))}>
              <X size={14} />
            </Button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

/** One Tab stop for a long list. Tab lands on the row marked current (or the first); the arrow keys, Home and End move
 *  between rows; Tab leaves the list. Rows are the elements `selector` matches inside the element given `ref`. */
export function useRovingRows<T extends HTMLElement>(selector: string) {
  const ref = useRef<T>(null);
  useLayoutEffect(() => {
    const rows = [...(ref.current?.querySelectorAll<HTMLElement>(selector) ?? [])];
    const anchor = rows.find((r) => r.getAttribute("aria-current") === "true") ?? rows[0];
    for (const r of rows) r.tabIndex = r === anchor ? 0 : -1;
  });
  const onKeyDown = (e: KeyboardEvent<T>) => {
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    const rows = [...e.currentTarget.querySelectorAll<HTMLElement>(selector)];
    const at = rows.indexOf(document.activeElement as HTMLElement);
    if (at < 0) return; // focus is inside a row's own controls: leave the keys to them
    const next = e.key === "Home" ? 0 : e.key === "End" ? rows.length - 1 : Math.max(0, Math.min(rows.length - 1, at + (e.key === "ArrowDown" ? 1 : -1)));
    e.preventDefault();
    rows[at].tabIndex = -1;
    rows[next].tabIndex = 0;
    rows[next].focus();
  };
  return { ref, onKeyDown };
}

