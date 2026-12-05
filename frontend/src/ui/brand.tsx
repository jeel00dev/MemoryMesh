import { BookOpen, Boxes, MessageSquare, Radar, Rocket, Ticket, User } from "lucide-react";
import { Tip } from "./kit";

/** The mark: an M whose legs are cut away from the V by thin diagonal gaps. Brand colours, same in both themes. */
export function Mark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className="mark">
      <rect width="32" height="32" rx="7.5" fill="#3a2418" />
      <g transform="translate(16 16) scale(1.1) translate(-16 -16)">
        <path d="M7 23 V9 H9.6 L10.6 10.8 V23 Z M25 23 V9 H22.4 L21.4 10.8 V23 Z" fill="#d5c4ae" />
        <path d="M10.9 9 H14.5 L16 11.7 L17.5 9 H21.1 L16 18.3 Z" fill="#e08a45" />
      </g>
    </svg>
  );
}

const KINDS: Record<string, { icon: typeof Rocket; label: string }> = {
  deploy_receipt: { icon: Rocket, label: "Deploy receipt" },
  inventory_scan: { icon: Boxes, label: "Inventory scan" },
  runtime_probe: { icon: Radar, label: "Runtime probe" },
  ticket: { icon: Ticket, label: "Ticket" },
  chat: { icon: MessageSquare, label: "Chat" },
  wiki: { icon: BookOpen, label: "Wiki" },
};

export const kindLabel = (kind: string | null | undefined) =>
  (kind && KINDS[kind]?.label) || (kind ? kind.replace(/_/g, " ") : "Source");

/** A source, drawn as a plain line icon of its kind; the tooltip names it and its weight. */
export function SourceIcon({ kind, name, authority, size = 15 }: { kind: string | null | undefined; name?: string; authority?: number; size?: number }) {
  const Icon = (kind && KINDS[kind]?.icon) || User;
  const tip = name ? `${name} · ${kindLabel(kind)}${authority !== undefined ? ` · weight ${authority}` : ""}` : null;
  return (
    <Tip content={tip}>
      <span className="src-icon"><Icon size={size} strokeWidth={1.6} /></span>
    </Tip>
  );
}
