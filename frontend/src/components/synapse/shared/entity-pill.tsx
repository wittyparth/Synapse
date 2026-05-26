"use client";

import Link from "next/link";
import { cn } from "@/lib/utils";
import {
  User,
  Users,
  Cpu,
  FileText,
  HelpCircle,
  GitBranch,
  Terminal,
  Layers,
} from "lucide-react";

export type EntityType =
  | "person"
  | "team"
  | "system"
  | "document"
  | "decision"
  | "tool"
  | "component"
  | string;

interface EntityPillProps {
  id: string;
  name: string;
  type: EntityType;
  className?: string;
}

const TYPE_CONFIGS: Record<
  string,
  { color: string; hoverColor: string; icon: React.ComponentType<any> }
> = {
  person: {
    color: "bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/20",
    hoverColor: "hover:bg-blue-500/20 hover:border-blue-500/30",
    icon: User,
  },
  team: {
    color: "bg-purple-500/10 text-purple-600 dark:text-purple-400 border-purple-500/20",
    hoverColor: "hover:bg-purple-500/20 hover:border-purple-500/30",
    icon: Users,
  },
  system: {
    color: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20",
    hoverColor: "hover:bg-emerald-500/20 hover:border-emerald-500/30",
    icon: Cpu,
  },
  document: {
    color: "bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border-indigo-500/20",
    hoverColor: "hover:bg-indigo-500/20 hover:border-indigo-500/30",
    icon: FileText,
  },
  decision: {
    color: "bg-cyan-500/10 text-cyan-600 dark:text-cyan-400 border-cyan-500/20",
    hoverColor: "hover:bg-cyan-500/20 hover:border-cyan-500/30",
    icon: GitBranch,
  },
  tool: {
    color: "bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/20",
    hoverColor: "hover:bg-amber-500/20 hover:border-amber-500/30",
    icon: Terminal,
  },
  component: {
    color: "bg-teal-500/10 text-teal-600 dark:text-teal-400 border-teal-500/20",
    hoverColor: "hover:bg-teal-500/20 hover:border-teal-500/30",
    icon: Layers,
  },
};

export function EntityPill({ id, name, type, className }: EntityPillProps) {
  const lowercaseType = type?.toLowerCase() || "";
  const config = TYPE_CONFIGS[lowercaseType] || {
    color: "bg-zinc-500/10 text-zinc-600 dark:text-zinc-400 border-zinc-500/20",
    hoverColor: "hover:bg-zinc-500/20 hover:border-zinc-500/30",
    icon: HelpCircle,
  };

  const Icon = config.icon;

  return (
    <Link
      href={`/synapse/knowledge/${id}`}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium transition-all duration-200 shadow-sm cursor-pointer select-none outline-none focus-visible:ring-2 focus-visible:ring-brand",
        config.color,
        config.hoverColor,
        "hover:-translate-y-0.5 active:translate-y-0 active:scale-95",
        className
      )}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" />
      <span className="truncate max-w-[150px]">{name}</span>
    </Link>
  );
}
