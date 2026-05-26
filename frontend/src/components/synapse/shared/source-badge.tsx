"use client";

import { cn } from "@/lib/utils";
import {
  Github,
  MessageSquare,
  FileText,
  Database,
  Cloud,
  Layers,
  HelpCircle,
} from "lucide-react";

export type SourceType =
  | "github"
  | "notion"
  | "slack"
  | "google_drive"
  | "google"
  | "jira"
  | "confluence"
  | "local"
  | "db"
  | string;

interface SourceBadgeProps {
  source: SourceType;
  className?: string;
}

const BRAND_CONFIGS: Record<
  string,
  { name: string; bg: string; text: string; border: string; icon: React.ComponentType<any> }
> = {
  github: {
    name: "GitHub",
    bg: "bg-zinc-900/10 dark:bg-zinc-100/10",
    text: "text-zinc-950 dark:text-zinc-50",
    border: "border-zinc-300 dark:border-zinc-800",
    icon: Github,
  },
  notion: {
    name: "Notion",
    bg: "bg-orange-500/10",
    text: "text-orange-600 dark:text-orange-400",
    border: "border-orange-500/20",
    icon: FileText,
  },
  slack: {
    name: "Slack",
    bg: "bg-indigo-500/10",
    text: "text-indigo-600 dark:text-indigo-400",
    border: "border-indigo-500/20",
    icon: MessageSquare,
  },
  google_drive: {
    name: "Google Drive",
    bg: "bg-emerald-500/10",
    text: "text-emerald-600 dark:text-emerald-400",
    border: "border-emerald-500/20",
    icon: Cloud,
  },
  google: {
    name: "Google",
    bg: "bg-blue-500/10",
    text: "text-blue-600 dark:text-blue-400",
    border: "border-blue-500/20",
    icon: Cloud,
  },
  jira: {
    name: "Jira",
    bg: "bg-blue-600/10",
    text: "text-blue-700 dark:text-blue-300",
    border: "border-blue-600/20",
    icon: Layers,
  },
  confluence: {
    name: "Confluence",
    bg: "bg-blue-500/10",
    text: "text-blue-600 dark:text-blue-400",
    border: "border-blue-500/20",
    icon: FileText,
  },
  local: {
    name: "Local Files",
    bg: "bg-amber-500/10",
    text: "text-amber-600 dark:text-amber-400",
    border: "border-amber-500/20",
    icon: FileText,
  },
  db: {
    name: "Database",
    bg: "bg-teal-500/10",
    text: "text-teal-600 dark:text-teal-400",
    border: "border-teal-500/20",
    icon: Database,
  },
};

export function SourceBadge({ source, className }: SourceBadgeProps) {
  const lowercaseSource = source?.toLowerCase() || "";
  const config = BRAND_CONFIGS[lowercaseSource] || {
    name: source || "External",
    bg: "bg-zinc-500/10",
    text: "text-zinc-600 dark:text-zinc-400",
    border: "border-zinc-500/20",
    icon: HelpCircle,
  };

  const Icon = config.icon;

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded border px-2 py-0.5 text-xs font-semibold select-none",
        config.bg,
        config.text,
        config.border,
        className
      )}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" />
      <span>{config.name}</span>
    </span>
  );
}
