"use client";

import { useState } from "react";
import { PageHeader } from "@/components/synapse/shared/page-header";
import { FilterBar } from "@/components/synapse/shared/filter-bar";
import { ErrorState } from "@/components/synapse/shared/error-state";
import { ConflictDashboard, ConflictRow, ResolveDialog } from "@/components/synapse/conflicts";
import { useConflictsList, useResolveConflict } from "@/hooks/synapse";
import { AlertCircle, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";
import type { ConflictListItem } from "@/lib/api";

export default function ConflictsPage() {
  const [filter, setFilter] = useState("open");
  const [resolvingConflict, setResolvingConflict] = useState<ConflictListItem | null>(null);
  
  // Fetch all conflicts to filter locally and compute exact counts
  const { data: conflicts, isLoading, isError, error, refetch } = useConflictsList();
  
  const resolveMutation = useResolveConflict();

  const handleResolveConfirm = async (resolutionType: string, note: string) => {
    if (!resolvingConflict) return;
    resolveMutation.mutate(
      {
        conflictId: resolvingConflict.id,
        resolutionType,
        resolutionNote: note,
      },
      {
        onSuccess: () => {
          setResolvingConflict(null);
          refetch();
        },
      }
    );
  };

  const handleDismiss = async (conflictId: string) => {
    try {
      await apiClient.patch(`/v1/conflicts/${conflictId}`, {
        status: "dismissed",
      });
      toast.success("Conflict dismissed successfully");
      refetch();
    } catch (err: any) {
      toast.error(err.message || "Failed to dismiss conflict");
    }
  };

  // Compute status counts
  const list = conflicts || [];
  const openCount = list.filter((c) => c.status === "open").length;
  const resolvedCount = list.filter((c) => c.status === "resolved").length;
  const dismissedCount = list.filter((c) => c.status === "dismissed").length;
  const allCount = list.length;

  const tabs = [
    { id: "open", label: "Open Triage", count: openCount },
    { id: "resolved", label: "Resolved", count: resolvedCount },
    { id: "dismissed", label: "Dismissed", count: dismissedCount },
    { id: "all", label: "All Conflicts", count: allCount },
  ];

  const filteredConflicts = list.filter((c) => {
    if (filter === "all") return true;
    return c.status === filter;
  });

  return (
    <div className="space-y-6 pb-8 select-none">
      <PageHeader
        title="Conflict Triage"
        subtitle="Review contradictions, schema deviations, and outdated claims discovered across your knowledge graph."
        action={
          <Button variant="outline" size="sm" onClick={() => refetch()} className="h-8.5 gap-1.5">
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Sync Console</span>
          </Button>
        }
      />

      {/* Aggregate Stats Dashboard */}
      <ConflictDashboard />

      {/* Filtering tabs */}
      <FilterBar tabs={tabs} activeTabId={filter} onTabChange={setFilter} className="mb-4" />

      {isError ? (
        <ErrorState
          title="Failed to load conflicts"
          message={error?.message || "Ensure your backend server is online."}
          onRetry={() => refetch()}
        />
      ) : isLoading ? (
        <div className="space-y-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="h-20 border rounded-lg p-4 flex items-center justify-between">
              <div className="space-y-2">
                <Skeleton className="h-4 w-48" />
                <Skeleton className="h-3.5 w-32" />
              </div>
              <Skeleton className="h-7 w-20" />
            </div>
          ))}
        </div>
      ) : filteredConflicts.length === 0 ? (
        <div className="flex flex-col items-center justify-center p-12 border border-dashed rounded-lg bg-card/20 text-center animate-fade-in-up">
          <AlertCircle className="h-10 w-10 text-muted-foreground mb-3" />
          <h3 className="text-sm font-semibold text-foreground mb-1">No conflicts found</h3>
          <p className="text-xs text-muted-foreground max-w-xs">
            {filter === "open"
              ? "All knowledge assertions are consistent. Great job!"
              : `There are no conflicts in the ${filter} queue.`}
          </p>
        </div>
      ) : (
        <div className="space-y-3 animate-fade-in-up">
          {filteredConflicts
            .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())
            .map((conflict) => (
              <ConflictRow
                key={conflict.id}
                conflict={conflict}
                onResolveClick={(c) => setResolvingConflict(c)}
                onDismissClick={handleDismiss}
              />
            ))}
        </div>
      )}

      {/* Resolution Dialog Modal */}
      <ResolveDialog
        isOpen={!!resolvingConflict}
        onClose={() => setResolvingConflict(null)}
        onConfirm={handleResolveConfirm}
        isPending={resolveMutation.isPending}
      />
    </div>
  );
}
