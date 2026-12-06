import { Check, CircleAlert, CircleCheck, Copy, Info, X } from "lucide-react";
import { Tooltip } from "radix-ui";
import { createContext, useCallback, useContext, useLayoutEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import type { Tone } from "../lib/format";

export const MOD = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl";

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
      <div ref={body} className={`full-text-body${open ? " open" : ""}`} style={open ? undefined : { WebkitLineClamp: lines }}>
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
  variant?: "primary" | "secondary" | "ghost"; size?: "sm" | "md"; icon?: boolean;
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
type Toast = { id: number; tone: "ok" | "warn" | "bad" | "info"; title: string; text?: string; action?: { label: string; run: () => void } };
const ToastContext = createContext<(t: Omit<Toast, "id">) => void>(() => {});
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    setToasts((all) => [...all.slice(-2), { ...t, id }]);
    setTimeout(() => setToasts((all) => all.filter((x) => x.id !== id)), 6000);
  }, []);
  const icon = { ok: <CircleCheck size={18} color="var(--ok)" />, warn: <CircleAlert size={18} color="var(--warn)" />,
                 bad: <CircleAlert size={18} color="var(--bad)" />, info: <Info size={18} color="var(--accent-text)" /> };
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div className="toast" key={t.id}>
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
