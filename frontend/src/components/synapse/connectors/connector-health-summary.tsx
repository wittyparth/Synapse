"use client";

import { cn } from "@/lib/utils";
import { CheckCircle2, AlertTriangle } from "lucide-react";
import { Badge } from "@/components/ui";
import type { ConnectorRead } from "@/lib/api";

interface ConnectorHealthSummaryProps {
  connectors: ConnectorRead[];
  className?: string;
}

export function ConnectorHealthSummary({ connectors, className }: ConnectorHealthSummaryProps) {
  const total = connectors.length;
  const connected = connectors.filter((c) => c.is_connected).length;
  const errors = connectors.filter((c) => c.last_error).length;

  if (total === 0) return null;

  return (
    <div
      className={cn(
        "flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-4 border rounded-lg bg-secondary/15 backdrop-blur-sm select-none animate-fade-in-up",
        errors > 0 ? "border-amber-500/25 bg-amber-500/5" : "border-zinc-200 dark:border-zinc-800",
        className
      )}
    >
      <div className="flex items-center gap-3.5 min-w-0">
        <div
          className={cn(
            "flex h-9 w-9 items-center justify-center rounded-lg border bg-background shrink-0",
            errors > 0 ? "text-amber-500 bg-amber-500/10 border-amber-500/25" : "text-emerald-500 bg-emerald-500/10 border-emerald-500/25"
          )}
        >
          {errors > 0 ? <AlertTriangle className="h-4.5 w-4.5" /> : <CheckCircle2 className="h-4.5 w-4.5" />}
        </div>
        <div className="min-w-0">
          <h4 className="text-sm font-bold text-foreground">
            {errors > 0 ? "Some connectors need attention" : "System Integrations Healthy"}
          </h4>
          <p className="text-xs text-muted-foreground mt-0.5 flex items-center gap-1">
            <span>{connected} of {total} source accounts successfully synced to organizational graph.</span>
          </p>
        </div>
      </div>
      
      {errors > 0 && (
        <Badge variant="outline" className="self-start sm:self-center gap-1 border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-400 text-[10px] font-bold py-0.5 px-2 rounded-full shrink-0">
          <AlertTriangle className="h-3 w-3" />
          <span>{errors} Issue{errors > 1 ? "s" : ""} Detected</span>
        </Badge>
      )}
    </div>
  );
}
export default ConnectorHealthSummary;
