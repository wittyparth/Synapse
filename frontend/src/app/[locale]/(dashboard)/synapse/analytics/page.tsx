"use client";

import { PageHeader } from "@/components/synapse/shared/page-header";
import { StatCard } from "@/components/synapse/shared/stat-card";
import { ErrorState } from "@/components/synapse/shared/error-state";
import { GapHeatmap, QueryLogTable } from "@/components/synapse/analytics";
import {
  useAnalyticsDashboard,
  useKnowledgeGaps,
  useQueryLogs,
} from "@/hooks/synapse";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { RefreshCw, BarChart3, GitBranch, MessageSquare, AlertTriangle } from "lucide-react";
import React from "react";

export default function AnalyticsPage() {
  const {
    data: dashboard,
    isLoading: isDashLoading,
    isError: isDashError,
    error: dashError,
    refetch: refetchDash,
  } = useAnalyticsDashboard();

  const {
    data: gaps,
    isLoading: isGapsLoading,
    isError: isGapsError,
    refetch: refetchGaps,
  } = useKnowledgeGaps();

  const {
    data: queryLogs,
    isLoading: isLogsLoading,
    isError: isLogsError,
    refetch: refetchLogs,
  } = useQueryLogs({ limit: 20 });

  const handleRefresh = () => {
    refetchDash();
    refetchGaps();
    refetchLogs();
  };

  const isLoading = isDashLoading || isGapsLoading || isLogsLoading;
  const isError = isDashError || isGapsError || isLogsError;

  if (isError) {
    return (
      <div className="space-y-6 pb-8 select-none">
        <PageHeader title="Analytics Dashboard" subtitle="Knowledge coverage, usage, and gap telemetry." />
        <ErrorState
          title="Telemetry Connection Failed"
          message={dashError?.message || "Ensure your backend analytics pipeline is active."}
          onRetry={handleRefresh}
        />
      </div>
    );
  }

  const stats = dashboard || {
    events_30d: 0,
    total_decisions: 0,
    queries_30d: 0,
    queries_without_answers: 0,
  };

  return (
    <div className="space-y-6 pb-8 select-none">
      <PageHeader
        title="Analytics Dashboard"
        subtitle="Understand system usage, gaps in documentation coverage, and index health stats."
        action={
          <Button variant="outline" size="sm" onClick={handleRefresh} className="h-8.5 gap-1.5">
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Refetch Data</span>
          </Button>
        }
      />

      {isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-28 border rounded-lg p-5 flex flex-col justify-between">
              <Skeleton className="h-4 w-20" />
              <Skeleton className="h-8 w-12" />
            </div>
          ))}
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 animate-fade-in-up">
          <StatCard
            title="Total Events (30d)"
            value={stats.events_30d}
            icon={<BarChart3 className="h-4 w-4 text-zinc-500" />}
          />
          <StatCard
            title="Captured Decisions"
            value={stats.total_decisions}
            icon={<GitBranch className="h-4 w-4 text-zinc-500" />}
          />
          <StatCard
            title="Total Searches (30d)"
            value={stats.queries_30d}
            icon={<MessageSquare className="h-4 w-4 text-zinc-500" />}
          />
          <StatCard
            title="Queries Unresolved"
            value={stats.queries_without_answers}
            icon={<AlertTriangle className="h-4 w-4 text-rose-500 animate-pulse-dot" />}
            glow={Number(stats.queries_without_answers) > 0}
          />
        </div>
      )}

      <div className="grid gap-6 grid-cols-1 lg:grid-cols-12">
        <div className="lg:col-span-5">
          {isGapsLoading ? (
            <div className="h-[300px] border rounded-lg p-5 space-y-4">
              <Skeleton className="h-4 w-1/3" />
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
            </div>
          ) : (
            <GapHeatmap
              gaps={gaps?.knowledge_gaps || []}
              totalUnanswered={gaps?.total_unanswered_queries || 0}
            />
          )}
        </div>

        <div className="lg:col-span-7">
          {isLogsLoading ? (
            <div className="h-[300px] border rounded-lg p-5 space-y-4">
              <Skeleton className="h-4 w-1/4" />
              <Skeleton className="h-[180px] w-full" />
            </div>
          ) : (
            <QueryLogTable queries={queryLogs?.items || []} isLoading={isLogsLoading} />
          )}
        </div>
      </div>
    </div>
  );
}
