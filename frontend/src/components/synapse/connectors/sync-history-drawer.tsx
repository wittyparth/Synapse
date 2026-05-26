"use client";

import { useQuery } from "@tanstack/react-query";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";

import { TimelineItem } from "@/components/synapse/shared/timeline-item";
import { apiClient } from "@/lib/api-client";
import { History, ShieldAlert, CheckCircle, Clock } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import React from "react";

interface SyncRun {
  id: string;
  connector_id: string;
  status: string;
  started_at: string;
  completed_at: string | null;
  duration_seconds: number | null;
  items_synced: number | null;
  error_message: string | null;
}

interface SyncHistoryDrawerProps {
  connectorId: string | null;
  isOpen: boolean;
  onClose: () => void;
}

export function SyncHistoryDrawer({ connectorId, isOpen, onClose }: SyncHistoryDrawerProps) {
  // Fetch run history via react-query
  const { data: runs, isLoading, isError } = useQuery<SyncRun[]>({
    queryKey: ["connectors", connectorId, "runs"],
    queryFn: async () => {
      if (!connectorId) return [];
      return apiClient.get<SyncRun[]>(`/v1/connectors/${connectorId}/runs`);
    },
    enabled: !!connectorId && isOpen,
    staleTime: 10_000,
  });

  return (
    <Sheet open={isOpen} onOpenChange={onClose}>
      <SheetContent className="w-[400px] sm:w-[540px] flex flex-col p-0">
        <SheetHeader className="p-6 border-b shrink-0 flex flex-row items-center gap-2">
          <History className="h-5 w-5 text-brand" />
          <SheetTitle>Sync Run History</SheetTitle>
        </SheetHeader>

        <div className="flex-1 overflow-y-auto p-6 scrollbar-thin select-none">
          {isLoading ? (
            <div className="space-y-6">
              {Array.from({ length: 4 }).map((_, i) => (
                <div key={i} className="flex gap-4">
                  <Skeleton className="h-8 w-8 rounded-full shrink-0" />
                  <div className="flex-1 space-y-2">
                    <Skeleton className="h-4 w-1/3" />
                    <Skeleton className="h-3 w-2/3" />
                  </div>
                </div>
              ))}
            </div>
          ) : isError ? (
            <div className="flex flex-col items-center justify-center h-48 text-center text-muted-foreground">
              <ShieldAlert className="h-8 w-8 text-rose-500 mb-2" />
              <p className="text-sm font-semibold">Failed to load run history</p>
            </div>
          ) : !runs || runs.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-48 text-center text-muted-foreground">
              <Clock className="h-8 w-8 text-zinc-400 mb-2" />
              <p className="text-sm font-semibold">No runs logged yet</p>
              <p className="text-xs">Trigger a manual sync to start tracking runs.</p>
            </div>
          ) : (
            <div className="space-y-1">
              {runs.map((run, i) => {
                const status = run.status.toLowerCase();
                const isSuccess = status === "completed" || status === "success";
                const isFailed = status === "failed";
                const isRunning = status === "running" || status === "syncing";

                const state = isSuccess
                  ? "success"
                  : isFailed
                  ? "error"
                  : isRunning
                  ? "warning"
                  : "default";

                const title = `Sync Run ${isSuccess ? "Completed" : isFailed ? "Failed" : "Started"}`;

                const durationStr = run.duration_seconds
                  ? `${run.duration_seconds.toFixed(1)}s`
                  : "N/A";

                const dateStr = new Date(run.started_at).toLocaleString();

                const details = (
                  <div className="space-y-1 mt-1 text-xs">
                    <div className="flex flex-wrap gap-x-3 gap-y-1 text-muted-foreground">
                      <span>Duration: <strong className="text-foreground">{durationStr}</strong></span>
                      {run.items_synced !== null && (
                        <span>Synced: <strong className="text-foreground">{run.items_synced}</strong> items</span>
                      )}
                    </div>
                    {run.error_message && (
                      <p className="text-rose-500 mt-1 font-semibold leading-relaxed border-l-2 border-rose-500/30 pl-2">
                        {run.error_message}
                      </p>
                    )}
                  </div>
                );

                return (
                  <TimelineItem
                    key={run.id}
                    date={dateStr}
                    title={title}
                    description={details}
                    status={state}
                    isLast={i === runs.length - 1}
                    icon={
                      isSuccess ? (
                        <CheckCircle className="h-4.5 w-4.5 text-emerald-500" />
                      ) : isFailed ? (
                        <ShieldAlert className="h-4.5 w-4.5 text-rose-500" />
                      ) : (
                        <Clock className="h-4.5 w-4.5 text-amber-500" />
                      )
                    }
                  />
                );
              })}
            </div>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
