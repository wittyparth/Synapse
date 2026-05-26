"use client";

import { useConflictDashboard } from "@/hooks/synapse";
import { StatCard } from "@/components/synapse/shared/stat-card";
import { AlertTriangle, ShieldCheck, Flame, Layers } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";

export function ConflictDashboard() {
  const { data, isLoading, error } = useConflictDashboard();

  if (isLoading) {
    return (
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="h-28 border rounded-lg p-5 flex flex-col justify-between">
            <Skeleton className="h-4 w-20" />
            <Skeleton className="h-8 w-12" />
          </div>
        ))}
      </div>
    );
  }

  if (error) return null;

  const stats = data || {
    total: 0,
    open: 0,
    resolved: 0,
    high_severity: 0,
  };

  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6 select-none animate-fade-in-up">
      <StatCard
        title="Total Detected"
        value={stats.total}
        icon={<Layers className="h-4 w-4 text-zinc-500" />}
      />
      <StatCard
        title="Open Triage"
        value={stats.open}
        icon={<AlertTriangle className="h-4 w-4 text-amber-500" />}
        glow={stats.open > 0}
      />
      <StatCard
        title="Critical High"
        value={stats.high_severity}
        icon={<Flame className="h-4 w-4 text-rose-500 animate-pulse-dot" />}
        glow={stats.high_severity > 0}
      />
      <StatCard
        title="Resolved"
        value={stats.resolved}
        icon={<ShieldCheck className="h-4 w-4 text-emerald-500" />}
      />
    </div>
  );
}
