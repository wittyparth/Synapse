"use client";

import { useState } from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, Badge, Button } from "@/components/ui";
import { AlertTriangle, AlertCircle, Info, ChevronDown, ChevronUp } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ConflictListItem } from "@/lib/api";

const severityConfig = {
  high: {
    icon: AlertTriangle,
    color: "text-rose-500",
    bg: "bg-rose-500/5 border-rose-500/10 hover:border-rose-500/25",
    badge: "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20",
    label: "High Severity",
  },
  medium: {
    icon: AlertCircle,
    color: "text-amber-500",
    bg: "bg-amber-500/5 border-amber-500/10 hover:border-amber-500/25",
    badge: "bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/20",
    label: "Medium Severity",
  },
  low: {
    icon: Info,
    color: "text-blue-500",
    bg: "bg-blue-500/5 border-blue-500/10 hover:border-blue-500/25",
    badge: "bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/20",
    label: "Low Severity",
  },
} as const;

function getSeverityConfig(severity: string) {
  return severityConfig[severity as keyof typeof severityConfig] ?? severityConfig.low;
}

interface ConflictRowProps {
  conflict: ConflictListItem;
  onResolveClick: (conflict: ConflictListItem) => void;
  onDismissClick: (conflictId: string) => void;
}

export function ConflictRow({ conflict, onResolveClick, onDismissClick }: ConflictRowProps) {
  const [expanded, setExpanded] = useState(false);
  const config = getSeverityConfig(conflict.severity);
  const SeverityIcon = config.icon;

  const isResolved = conflict.status !== "open";

  return (
    <Card
      className={cn(
        "transition-all duration-300 hover:shadow-sm glow-hover border select-none",
        config.bg,
        expanded && "shadow-sm border-zinc-300 dark:border-zinc-700 bg-card"
      )}
    >
      <CardHeader
        className="p-4 sm:p-5 cursor-pointer flex flex-row items-start justify-between gap-4"
        onClick={() => setExpanded(!expanded)}
      >
        <div className="flex items-start gap-3.5 min-w-0">
          <div className={cn("p-2 rounded-lg bg-background border shrink-0", config.color)}>
            <SeverityIcon className="h-4.5 w-4.5" />
          </div>
          <div className="min-w-0">
            <CardTitle className="text-sm font-bold text-foreground leading-snug sm:text-base">
              {conflict.title}
            </CardTitle>
            <CardDescription className="text-xs text-muted-foreground mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1">
              <Badge variant="outline" className={cn("text-[9px] font-bold tracking-wider px-1.5 py-0", config.badge)}>
                {config.label.toUpperCase()}
              </Badge>
              <span>&bull;</span>
              <span>Source: <strong className="text-foreground">{conflict.source_a_type ?? "N/A"}</strong> vs <strong className="text-foreground">{conflict.source_b_type ?? "N/A"}</strong></span>
              <span>&bull;</span>
              <span>Detected: {new Date(conflict.created_at).toLocaleDateString()}</span>
            </CardDescription>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <Badge
            variant={isResolved ? "secondary" : "default"}
            className={cn(
              "text-[10px] font-semibold px-2 py-0.5 rounded",
              conflict.status === "open" && "bg-brand/10 text-brand hover:bg-brand/20",
              conflict.status === "resolved" && "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20"
            )}
          >
            {conflict.status.toUpperCase()}
          </Badge>
          <Button variant="ghost" size="icon" className="h-8 w-8 text-muted-foreground p-0">
            {expanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </Button>
        </div>
      </CardHeader>

      {expanded && (
        <CardContent className="p-4 sm:p-5 pt-0 border-t space-y-4 bg-secondary/5 animate-fade-in-up">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-4">
            <div className="space-y-1.5">
              <h5 className="text-xs font-extrabold text-muted-foreground uppercase tracking-wider">
                Source A ({conflict.source_a_type ?? "N/A"})
              </h5>
              <div className="p-3.5 border rounded-lg bg-card text-xs text-foreground font-medium leading-relaxed leading-normal">
                {conflict.source_a_type ? `Information loaded from ${conflict.source_a_type}. Context suggests conflicting metadata or assertions.` : "No content details from source A."}
              </div>
            </div>
            <div className="space-y-1.5">
              <h5 className="text-xs font-extrabold text-muted-foreground uppercase tracking-wider">
                Source B ({conflict.source_b_type ?? "N/A"})
              </h5>
              <div className="p-3.5 border rounded-lg bg-card text-xs text-foreground font-medium leading-relaxed leading-normal">
                {conflict.source_b_type ? `Information loaded from ${conflict.source_b_type}. Contradicts statements from Source A.` : "No content details from source B."}
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between text-xs text-muted-foreground border-t pt-3">
            <span>Detection: {conflict.detection_method || "automated graph rule"}</span>
          </div>

          {!isResolved && (
            <div className="flex gap-2 justify-end border-t pt-3.5">
              <Button
                variant="outline"
                size="sm"
                className="h-8.5 font-semibold text-rose-500 hover:text-rose-600 hover:bg-rose-500/5"
                onClick={(e) => {
                  e.stopPropagation();
                  onDismissClick(conflict.id);
                }}
              >
                Dismiss Conflict
              </Button>
              <Button
                size="sm"
                className="h-8.5 font-semibold bg-brand text-brand-foreground"
                onClick={(e) => {
                  e.stopPropagation();
                  onResolveClick(conflict);
                }}
              >
                Resolve Conflict
              </Button>
            </div>
          )}
        </CardContent>
      )}
    </Card>
  );
}
