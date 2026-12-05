import { BookOpen, Boxes, MessageSquare, Radar, Rocket, Ticket, User } from "lucide-react";
import type { Tone } from "../lib/format";
import { Avatar, Tip } from "./kit";

/** The mark: two time axes crossing at one reading. */
export function Mark({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 26 26" aria-hidden="true">
      <rect width="26" height="26" rx="7" fill="var(--accent)" />
      <path d="M8 6.5v13h13" stroke="white" strokeOpacity="0.55" strokeWidth="1.6" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M14 6.5v13M8 12.5h13" stroke="white" strokeWidth="1.6" strokeLinecap="round" />
      <circle cx="14" cy="12.5" r="2.6" fill="white" />
    </svg>
  );
}

const KINDS: Record<string, { icon: typeof Rocket; tone: Tone; label: string }> = {
  deploy_receipt: { icon: Rocket, tone: "accent", label: "Deploy receipt" },
  inventory_scan: { icon: Boxes, tone: "ok", label: "Inventory scan" },
  runtime_probe: { icon: Radar, tone: "ok", label: "Runtime probe" },
  ticket: { icon: Ticket, tone: "warn", label: "Ticket" },
  chat: { icon: MessageSquare, tone: "mute", label: "Chat" },
  wiki: { icon: BookOpen, tone: "mute", label: "Wiki" },
};

export const kindLabel = (kind: string | null | undefined) =>
  (kind && KINDS[kind]?.label) || (kind ? kind.replace(/_/g, " ") : "Source");

/** A source, drawn by its kind; the tooltip names it and its weight. */
export function SourceIcon({ kind, name, authority, size = 15 }: { kind: string | null | undefined; name?: string; authority?: number; size?: number }) {
  const k = (kind && KINDS[kind]) || { icon: User, tone: "mute" as Tone };
  const Icon = k.icon;
  const tip = name ? `${name} · ${kindLabel(kind)}${authority !== undefined ? ` · weight ${authority}` : ""}` : null;
  return (
    <Tip content={tip}>
      <span style={{ display: "inline-flex" }}>
        <Avatar tone={k.tone}><Icon size={size} strokeWidth={1.75} /></Avatar>
      </span>
    </Tip>
  );
}
