"use client";

import Link from "next/link";
import { Card, CardDescription, CardHeader, CardTitle, Badge } from "@/components/ui";
import { Calendar, GitBranch, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";
import type { DecisionListItem } from "@/lib/api";

export function DecisionCard({ decision }: { decision: DecisionListItem }) {
  const status = decision.status?.toLowerCase() || "proposed";
  
  let statusBadgeColor = "bg-zinc-100 text-zinc-800 border-zinc-200 dark:bg-zinc-800 dark:text-zinc-300";
  if (status === "decided" || status === "active" || status === "accepted") {
    statusBadgeColor = "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20";
  } else if (status === "proposed" || status === "draft" || status === "under_review") {
    statusBadgeColor = "bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/20";
  } else if (status === "superseded" || status === "rejected") {
    statusBadgeColor = "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20";
  }

  return (
    <Link href={`/synapse/decisions/${decision.id}`} className="block group select-none">
      <Card className="transition-all duration-300 border hover:shadow-md hover:border-brand/30 hover:-translate-y-0.5 bg-card text-card-foreground">
        <CardHeader className="p-4 sm:p-5 pb-2.5">
          <div className="flex items-start justify-between gap-4">
            <div className="flex items-start gap-3 min-w-0">
              <div className="p-2 rounded-lg bg-brand/5 text-brand border border-brand/10 shrink-0 group-hover:bg-brand/10 transition-colors duration-200">
                <GitBranch className="h-4.5 w-4.5" />
              </div>
              <div className="min-w-0">
                <CardTitle className="text-sm sm:text-base font-bold text-foreground leading-snug group-hover:text-brand transition-colors duration-200">
                  {decision.title}
                </CardTitle>
                <CardDescription className="text-xs text-muted-foreground mt-0.5 flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-[10px] uppercase text-zinc-500 bg-secondary px-1.5 py-0.5 rounded">
                    {decision.decision_type || "GENERAL"}
                  </span>
                  <span>&bull;</span>
                  <span className="flex items-center gap-1">
                    <Calendar className="h-3 w-3" />
                    {decision.decided_at
                      ? new Date(decision.decided_at).toLocaleDateString()
                      : "No Date"}
                  </span>
                </CardDescription>
              </div>
            </div>
            
            <div className="flex items-center gap-2 shrink-0">
              <Badge variant="outline" className={cn("text-[9px] font-bold tracking-wider px-2 py-0.5 rounded-full uppercase", statusBadgeColor)}>
                {status}
              </Badge>
              <ChevronRight className="h-4 w-4 text-muted-foreground transition-transform duration-200 group-hover:translate-x-1" />
            </div>
          </div>
        </CardHeader>
      </Card>
    </Link>
  );
}
