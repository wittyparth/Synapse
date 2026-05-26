"use client";

import { useEffect, useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Skeleton,
} from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import type { AnalyticsDashboard, KnowledgeGapsResponse } from "@/lib/api";
import { FileText, BarChart3, GitBranch, AlertTriangle } from "lucide-react";

export default function AnalyticsPage() {
  const [dashboard, setDashboard] = useState<AnalyticsDashboard | null>(null);
  const [knowledgeGaps, setKnowledgeGaps] = useState<KnowledgeGapsResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      try {
        const [dash, gaps] = await Promise.all([
          apiClient.get<AnalyticsDashboard>("/v1/analytics/dashboard"),
          apiClient.get<KnowledgeGapsResponse>("/v1/analytics/gaps"),
        ]);
        setDashboard(dash);
        setKnowledgeGaps(gaps);
      } catch {
        // noop
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  if (loading) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">Analytics</h1>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Card key={i}>
              <CardHeader>
                <Skeleton className="h-4 w-24" />
              </CardHeader>
              <CardContent>
                <Skeleton className="h-8 w-16" />
              </CardContent>
            </Card>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 pb-8">
      <h1 className="text-2xl font-bold">Analytics</h1>
      <p className="text-sm text-muted-foreground -mt-4">
        Organization knowledge metrics and insights
      </p>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              Events (30d)
            </CardTitle>
            <BarChart3 className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{dashboard?.events_30d ?? 0}</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              Decisions
            </CardTitle>
            <GitBranch className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{dashboard?.total_decisions ?? 0}</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              Queries (30d)
            </CardTitle>
            <FileText className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{dashboard?.queries_30d ?? 0}</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              Unanswered
            </CardTitle>
            <AlertTriangle className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{dashboard?.queries_without_answers ?? 0}</p>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">Knowledge Gaps</CardTitle>
          <CardDescription>
            Topics with unanswered queries
          </CardDescription>
        </CardHeader>
        <CardContent>
          {knowledgeGaps && knowledgeGaps.knowledge_gaps.length > 0 ? (
            <div className="space-y-3">
              <p className="text-sm text-muted-foreground">
                {knowledgeGaps.total_unanswered_queries} unanswered queries
              </p>
              {knowledgeGaps.knowledge_gaps.map((gap) => (
                <div key={gap.topic} className="flex items-center justify-between">
                  <span className="text-sm font-medium">{gap.topic}</span>
                  <span className="text-xs text-muted-foreground">
                    {gap.frequency}×
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground py-4 text-center">
              No knowledge gap data available
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
