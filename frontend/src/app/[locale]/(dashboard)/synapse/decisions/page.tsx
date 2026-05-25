"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Badge,
  Input,
  Skeleton,
} from "@/components/ui";
import { Button } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";
import { GitBranch, Plus, Search, ArrowRight, User, Calendar } from "lucide-react";
import type { SynapseDecision as Decision } from "@/types";

function DecisionCard({ decision }: { decision: Decision }) {
  return (
    <Link href={`${ROUTES.SYNAPSE_DECISIONS}/${decision.id}`}>
      <Card className="transition-colors hover:bg-accent/50 cursor-pointer">
        <CardHeader className="pb-2">
          <div className="flex items-start justify-between gap-2">
            <CardTitle className="text-sm font-medium">{decision.title}</CardTitle>
            <Badge variant="outline" className="shrink-0 text-xs">
              {decision.tags[0] || "General"}
            </Badge>
          </div>
          <CardDescription className="text-xs line-clamp-2">
            {decision.description}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <div className="flex items-center gap-1">
              <User className="h-3 w-3" />
              {decision.decided_by}
            </div>
            <div className="flex items-center gap-1">
              <Calendar className="h-3 w-3" />
              {new Date(decision.decided_at).toLocaleDateString()}
            </div>
          </div>
          {decision.chosen_option && (
            <div className="mt-2 flex items-center gap-1 text-xs text-green-600 dark:text-green-400">
              <ArrowRight className="h-3 w-3" />
              Chosen: {decision.chosen_option}
            </div>
          )}
        </CardContent>
      </Card>
    </Link>
  );
}

export default function DecisionsPage() {
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    const load = async () => {
      try {
        const result = await apiClient.get<Decision[]>("/v1/decisions");
        setDecisions(result);
      } catch {
        // noop
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  const filtered = decisions.filter((d) => {
    if (!searchQuery) return true;
    const q = searchQuery.toLowerCase();
    return (
      d.title.toLowerCase().includes(q) ||
      d.description.toLowerCase().includes(q) ||
      d.tags.some((t) => t.toLowerCase().includes(q))
    );
  });

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-bold">Decisions</h1>
        </div>
        <div className="space-y-3">
          {Array.from({ length: 5 }).map((_, i) => (
            <Card key={i}>
              <CardHeader>
                <Skeleton className="h-4 w-48" />
                <Skeleton className="h-3 w-64" />
              </CardHeader>
            </Card>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 pb-8">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Decisions</h1>
          <p className="text-sm text-muted-foreground">
            {decisions.length} decision{decisions.length !== 1 ? "s" : ""} recorded
          </p>
        </div>
        <Link href={ROUTES.SYNAPSE_DECISIONS + "/new"}>
          <Button>
            <Plus className="mr-2 h-4 w-4" />
            New Decision
          </Button>
        </Link>
      </div>

      <div className="relative max-w-sm">
        <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search decisions..."
          className="pl-9"
        />
      </div>

      {filtered.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-12">
            <GitBranch className="h-12 w-12 text-muted-foreground mb-4" />
            <p className="text-lg font-medium mb-1">
              {searchQuery ? "No matching decisions" : "No decisions recorded"}
            </p>
            <p className="text-sm text-muted-foreground">
              {searchQuery
                ? "Try a different search term"
                : "Record your first architectural decision"}
            </p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-3">
          {filtered
            .sort(
              (a, b) =>
                new Date(b.decided_at).getTime() - new Date(a.decided_at).getTime(),
            )
            .map((decision) => (
              <DecisionCard key={decision.id} decision={decision} />
            ))}
        </div>
      )}
    </div>
  );
}
