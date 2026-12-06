import {
  BookOpen, Bot, Boxes, CircleDot, FileCode2, FileText, FlaskConical, Gauge, GitCommitHorizontal, GitPullRequest, Hammer, HardDrive,
  MessageSquare, Microscope, NotebookPen, Package, Radar, Rocket, Shuffle, Tag, Ticket, User, UserCheck,
} from "lucide-react";
import { useId } from "react";
import { Tip } from "./kit";

/** The mark: an M drawn as a small mesh. Two paths of evidence rise from their sources to two nodes and meet in one
 *  point, the decided fact, in the warm gold of the user's editor theme; light strokes on a warm near-black tile, in
 *  both themes. */
export function Mark({ size = 28 }: { size?: number }) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className="mark">
      <defs>
        <linearGradient id={`${id}t`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#2c2a24" />
          <stop offset="1" stopColor="#10100e" />
        </linearGradient>
        <linearGradient id={`${id}g`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#f4f3ec" />
          <stop offset="1" stopColor="#c9c8bf" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill={`url(#${id}t)`} />
      <rect x="0.5" y="0.5" width="31" height="31" rx="8.5" fill="none" stroke="#ffffff" strokeOpacity="0.12" />
      <path d="M8.5 23.5V10L16 18l7.5-8v13.5" fill="none" stroke={`url(#${id}g)`} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="8.5" cy="10" r="2" fill="#ecebe3" />
      <circle cx="23.5" cy="10" r="2" fill="#ecebe3" />
      <circle cx="16" cy="18" r="3" fill="#d8ae78" stroke="#1a1916" strokeWidth="1.4" />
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
  // codebase pack
  test_run: { icon: FlaskConical, label: "Test run" },
  git_history: { icon: GitCommitHorizontal, label: "Git history" },
  package_index: { icon: Package, label: "Package index" },
  issue_tracker: { icon: CircleDot, label: "Issue tracker" },
  build_log: { icon: Hammer, label: "Build log" },
  analysis: { icon: Microscope, label: "Analysis" },
  reviewer: { icon: UserCheck, label: "Reviewer" },
  fuzzer: { icon: Shuffle, label: "Fuzzer" },
  code_reading: { icon: FileCode2, label: "Code reading" },
  agent_notes: { icon: NotebookPen, label: "Agent notes" },
  triage_bot: { icon: Bot, label: "Triage bot" },
  // oss pack
  pull_requests: { icon: GitPullRequest, label: "Pull requests" },
  release_notes: { icon: Tag, label: "Release notes" },
  benchmark: { icon: Gauge, label: "Benchmark" },
  docs: { icon: FileText, label: "Docs" },
  local_build: { icon: HardDrive, label: "Local build" },
};

/** Engine text names source kinds by id ("from release_notes"): say them as words ("from release notes"). */
export const prettyKinds = (text: string) =>
  text.replace(/\b[a-z]+(?:_[a-z]+)+\b/g, (k) => (KINDS[k] ? KINDS[k].label.toLowerCase() : k));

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
