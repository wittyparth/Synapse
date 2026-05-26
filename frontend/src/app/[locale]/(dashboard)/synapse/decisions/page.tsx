"use client";

import { useState, useDeferredValue } from "react";
import Link from "next/link";
import { PageHeader } from "@/components/synapse/shared/page-header";
import { FilterBar } from "@/components/synapse/shared/filter-bar";
import { ErrorState } from "@/components/synapse/shared/error-state";
import { DecisionCard } from "@/components/synapse/decisions";
import { useDecisionsList, useSearchDecisions } from "@/hooks/synapse";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Plus, Search, GitBranch, RefreshCw } from "lucide-react";
import { ROUTES } from "@/lib/constants";

export default function DecisionsPage() {
  const [filter, setFilter] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");
  const deferredSearch = useDeferredValue(searchQuery);

  // Fetch all decisions
  const { data: decisionsList, isLoading: isListLoading, isError: isListError, error: listError, refetch } = useDecisionsList();

  // Search query if active
  const { data: searchResults, isLoading: isSearchLoading } = useSearchDecisions(
    deferredSearch ? { q: deferredSearch } : undefined
  );

  const isLoading = isListLoading || (!!deferredSearch && isSearchLoading);

  // Handle items
  let list = decisionsList || [];
  if (deferredSearch && searchResults) {
    list = searchResults.items || [];
  }

  // Filter items
  const filteredDecisions = list.filter((decision) => {
    if (filter === "all") return true;
    return decision.status?.toLowerCase() === filter;
  });

  // Calculate status counts
  const allCount = list.length;
  const activeCount = list.filter((d) => d.status?.toLowerCase() === "active" || d.status?.toLowerCase() === "decided").length;
  const proposedCount = list.filter((d) => d.status?.toLowerCase() === "proposed" || d.status?.toLowerCase() === "draft").length;
  const supersededCount = list.filter((d) => d.status?.toLowerCase() === "superseded" || d.status?.toLowerCase() === "rejected").length;

  const tabs = [
    { id: "all", label: "All Decisions", count: allCount },
    { id: "active", label: "Active", count: activeCount },
    { id: "proposed", label: "Proposed / Draft", count: proposedCount },
    { id: "superseded", label: "Superseded", count: supersededCount },
  ];

  return (
    <div className="space-y-6 pb-8 select-none">
      <PageHeader
        title="Architecture Decisions"
        subtitle="Capture, compare, and catalog software architecture details and choices (ADRs) systematically."
        action={
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={() => refetch()} className="h-8.5 gap-1.5">
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Refresh</span>
            </Button>
            <Button size="sm" asChild className="h-8.5 gap-1.5 bg-brand text-brand-foreground">
              <Link href={ROUTES.SYNAPSE_DECISIONS + "/new"}>
                <Plus className="h-4 w-4" />
                <span>New Decision</span>
              </Link>
            </Button>
          </div>
        }
      />

      {/* Search Input */}
      <div className="relative max-w-md animate-fade-in-up">
        <Search className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search by decision title, keyword, or tags..."
          className="pl-10 h-10 border-zinc-200 dark:border-zinc-800"
        />
      </div>

      {/* Tabs Filter */}
      <FilterBar tabs={tabs} activeTabId={filter} onTabChange={setFilter} className="mb-4" />

      {isListError ? (
        <ErrorState
          title="Could not load decisions"
          message={listError?.message || "Ensure your backend is running."}
          onRetry={() => refetch()}
        />
      ) : isLoading ? (
        <div className="space-y-3">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-20 border rounded-lg p-5 flex items-center justify-between">
              <div className="space-y-2">
                <Skeleton className="h-4.5 w-48" />
                <Skeleton className="h-3.5 w-32" />
              </div>
              <Skeleton className="h-6 w-16" />
            </div>
          ))}
        </div>
      ) : filteredDecisions.length === 0 ? (
        <div className="flex flex-col items-center justify-center p-12 border border-dashed rounded-lg bg-card/20 text-center animate-fade-in-up">
          <GitBranch className="h-10 w-10 text-muted-foreground mb-3" />
          <h3 className="text-sm font-semibold text-foreground mb-1">No decisions recorded</h3>
          <p className="text-xs text-muted-foreground max-w-xs mb-4">
            {searchQuery
              ? "Try adjusting your search query or filters."
              : "Capture architectural decisions to maintain visual alignment across your team."}
          </p>
          {!searchQuery && (
            <Button size="sm" asChild className="h-9 gap-1.5 bg-brand text-brand-foreground">
              <Link href={ROUTES.SYNAPSE_DECISIONS + "/new"}>
                <Plus className="h-4 w-4" />
                <span>Create ADR Record</span>
              </Link>
            </Button>
          )}
        </div>
      ) : (
        <div className="space-y-3 animate-fade-in-up">
          {filteredDecisions
            .sort((a, b) => new Date(b.decided_at ?? 0).getTime() - new Date(a.decided_at ?? 0).getTime())
            .map((decision) => (
              <DecisionCard key={decision.id} decision={decision} />
            ))}
        </div>
      )}
    </div>
  );
}
