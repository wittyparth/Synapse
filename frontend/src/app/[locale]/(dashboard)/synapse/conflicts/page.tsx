"use client";

import { useEffect, useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Badge,
  Separator,
  Textarea,
  Skeleton,
} from "@/components/ui";
import { Button } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import {
  AlertTriangle,
  AlertCircle,
  Info,
  CheckCircle2,
  XCircle,
  MessageSquare,
} from "lucide-react";
import type { Conflict } from "@/types";

const severityConfig = {
  high: {
    icon: AlertTriangle,
    color: "text-red-500",
    bg: "bg-red-50 border-red-200 dark:bg-red-950/20 dark:border-red-800",
    label: "HIGH",
  },
  medium: {
    icon: AlertCircle,
    color: "text-amber-500",
    bg: "bg-amber-50 border-amber-200 dark:bg-amber-950/20 dark:border-amber-800",
    label: "MEDIUM",
  },
  low: {
    icon: Info,
    color: "text-blue-500",
    bg: "bg-blue-50 border-blue-200 dark:bg-blue-950/20 dark:border-blue-800",
    label: "LOW",
  },
};

function ConflictCard({
  conflict,
  onResolve,
}: {
  conflict: Conflict;
  onResolve: (id: string, notes: string) => Promise<void>;
}) {
  const [expanded, setExpanded] = useState(false);
  const [resolutionNotes, setResolutionNotes] = useState("");
  const [resolving, setResolving] = useState(false);
  const config = severityConfig[conflict.severity];
  const SeverityIcon = config.icon;

  const handleResolve = async () => {
    setResolving(true);
    await onResolve(conflict.id, resolutionNotes);
    setResolving(false);
  };

  return (
    <Card className={config.bg}>
      <CardHeader className="pb-2 cursor-pointer" onClick={() => setExpanded(!expanded)}>
        <div className="flex items-start justify-between">
          <div className="flex items-start gap-3">
            <SeverityIcon className={`mt-0.5 h-5 w-5 ${config.color}`} />
            <div>
              <CardTitle className="text-sm font-medium">{conflict.title}</CardTitle>
              <CardDescription className="text-xs line-clamp-1">
                {conflict.description}
              </CardDescription>
            </div>
          </div>
          <Badge
            variant={conflict.status === "open" ? "default" : "secondary"}
            className="shrink-0 text-[10px]"
          >
            {conflict.status}
          </Badge>
        </div>
      </CardHeader>

      {expanded && (
        <CardContent className="space-y-3 pt-0">
          <Separator />

          <div className="space-y-2 text-sm">
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">Source A</p>
              <div className="rounded border bg-card p-2 text-xs italic">
                &ldquo;{conflict.source_a_excerpt}&rdquo;
              </div>
            </div>
            {conflict.source_b_excerpt && (
              <div>
                <p className="text-xs font-medium text-muted-foreground mb-1">Source B</p>
                <div className="rounded border bg-card p-2 text-xs italic">
                  &ldquo;{conflict.source_b_excerpt}&rdquo;
                </div>
              </div>
            )}
          </div>

          {conflict.status === "open" && (
            <>
              <Separator />
              <div className="space-y-2">
                <p className="text-xs font-medium text-muted-foreground">Resolution Notes</p>
                <Textarea
                  value={resolutionNotes}
                  onChange={(e) => setResolutionNotes(e.target.value)}
                  placeholder="How was this resolved?"
                  rows={2}
                />
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    onClick={handleResolve}
                    disabled={resolving || !resolutionNotes.trim()}
                  >
                    <CheckCircle2 className="mr-1 h-4 w-4" />
                    {resolving ? "Resolving..." : "Resolve"}
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={async () => {
                      setResolving(true);
                      try {
                        await apiClient.patch(`/v1/conflicts/${conflict.id}`, {
                          status: "dismissed",
                        });
                      } finally {
                        setResolving(false);
                      }
                    }}
                    disabled={resolving}
                  >
                    <XCircle className="mr-1 h-4 w-4" />
                    Dismiss
                  </Button>
                </div>
              </div>
            </>
          )}

          {conflict.status !== "open" && conflict.resolution_notes && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">
                Resolution Notes
              </p>
              <p className="text-sm text-muted-foreground">{conflict.resolution_notes}</p>
            </div>
          )}
        </CardContent>
      )}
    </Card>
  );
}

export default function ConflictsPage() {
  const [conflicts, setConflicts] = useState<Conflict[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<"all" | "open" | "resolved" | "dismissed">("open");

  const loadConflicts = async () => {
    try {
      const result = await apiClient.get<Conflict[]>("/v1/conflicts");
      setConflicts(result);
    } catch {
      // noop
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadConflicts();
  }, []);

  const handleResolve = async (id: string, notes: string) => {
    try {
      await apiClient.patch(`/v1/conflicts/${id}`, {
        status: "resolved",
        resolution_notes: notes,
      });
      await loadConflicts();
    } catch {
      // noop
    }
  };

  const filtered =
    filter === "all" ? conflicts : conflicts.filter((c) => c.status === filter);

  const openCount = conflicts.filter((c) => c.status === "open").length;
  const resolvedCount = conflicts.filter((c) => c.status === "resolved").length;
  const highCount = conflicts.filter((c) => c.severity === "high" && c.status === "open").length;

  if (loading) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">Conflicts</h1>
        {Array.from({ length: 3 }).map((_, i) => (
          <Card key={i}>
            <CardHeader>
              <Skeleton className="h-4 w-48" />
            </CardHeader>
          </Card>
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-6 pb-8">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Conflicts</h1>
          <p className="text-sm text-muted-foreground">
            {openCount} open
            {highCount > 0 && ` (${highCount} high severity)`}
            {resolvedCount > 0 && ` · ${resolvedCount} resolved`}
          </p>
        </div>
      </div>

      <div className="flex gap-1">
        {(["all", "open", "resolved", "dismissed"] as const).map((f) => (
          <Button
            key={f}
            variant={filter === f ? "secondary" : "ghost"}
            size="sm"
            onClick={() => setFilter(f)}
            className="capitalize"
          >
            {f}
            {f === "open" && openCount > 0 && (
              <Badge variant="secondary" className="ml-1 text-[10px]">
                {openCount}
              </Badge>
            )}
          </Button>
        ))}
      </div>

      {filtered.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-12">
            <CheckCircle2 className="h-12 w-12 text-muted-foreground mb-4" />
            <p className="text-lg font-medium">
              {filter === "all"
                ? "No conflicts detected"
                : `No ${filter} conflicts`}
            </p>
            <p className="text-sm text-muted-foreground">
              {filter === "open"
                ? "Your knowledge graph is consistent"
                : "Try another filter"}
            </p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-3">
          {filtered
            .sort(
              (a, b) =>
                new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
            )
            .map((conflict) => (
              <ConflictCard
                key={conflict.id}
                conflict={conflict}
                onResolve={handleResolve}
              />
            ))}
        </div>
      )}
    </div>
  );
}
