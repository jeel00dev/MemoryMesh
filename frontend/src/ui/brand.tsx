import {
  Activity, BookOpen, Bot, Boxes, CalendarClock, CircleDot, Container, Database, DollarSign, FileCode2, FileSearch, FlaskConical,
  GitCommitHorizontal, Hammer, Layers, LibraryBig, MessageSquare, Microscope, Network, NotebookPen, Package, Radar, Rocket,
  ScanSearch, ShieldAlert, ShieldCheck, Shuffle, Siren, Ticket, ToggleRight, User, UserCheck, Users,
} from "lucide-react";
import { Tip } from "./kit";

/** The mark: an M whose legs are cut away from the V by thin diagonal gaps, light on a dark tile in both themes. */
export function Mark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className="mark">
      <rect width="32" height="32" rx="8" fill="#262626" />
      <rect x="0.5" y="0.5" width="31" height="31" rx="7.5" fill="none" stroke="#ffffff" strokeOpacity="0.1" />
      <g transform="translate(16 16) scale(1.1) translate(-16 -16)" fill="#f0f0f0">
        <path d="M7 23 V9 H9.6 L10.6 10.8 V23 Z M25 23 V9 H22.4 L21.4 10.8 V23 Z" />
        <path d="M10.9 9 H14.5 L16 11.7 L17.5 9 H21.1 L16 18.3 Z" />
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
  // platform pack
  service_catalog: { icon: LibraryBig, label: "Service catalog" },
  deploy_pipeline: { icon: Rocket, label: "Deploy pipeline" },
  kubernetes: { icon: Container, label: "Kubernetes" },
  tracing: { icon: Network, label: "Tracing" },
  sbom_scanner: { icon: ScanSearch, label: "SBOM scanner" },
  dependency_alerts: { icon: ShieldAlert, label: "Dependency alerts" },
  monitoring: { icon: Activity, label: "Monitoring" },
  incident_tracker: { icon: Siren, label: "Incident tracker" },
  oncall_schedule: { icon: CalendarClock, label: "On-call schedule" },
  flag_service: { icon: ToggleRight, label: "Feature flags" },
  terraform: { icon: Layers, label: "Terraform" },
  schema_registry: { icon: Database, label: "Schema registry" },
  cost_explorer: { icon: DollarSign, label: "Cost explorer" },
  directory: { icon: Users, label: "Directory" },
  security_team: { icon: ShieldCheck, label: "Security team" },
  postmortem: { icon: FileSearch, label: "Postmortem" },
  status_page: { icon: Radar, label: "Status page" },
  cmdb: { icon: Boxes, label: "CMDB" },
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
