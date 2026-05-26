"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export const ANALYTICS_KEYS = {
  all: ["analytics"] as const,
  dashboard: () => [...ANALYTICS_KEYS.all, "dashboard"] as const,
  gaps: () => [...ANALYTICS_KEYS.all, "gaps"] as const,
  queries: (filters: any) => [...ANALYTICS_KEYS.all, "queries", filters] as const,
};

export function useAnalyticsDashboard() {
  return useQuery({
    queryKey: ANALYTICS_KEYS.dashboard(),
    queryFn: () => api.getAnalyticsDashboard(),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useKnowledgeGaps() {
  return useQuery({
    queryKey: ANALYTICS_KEYS.gaps(),
    queryFn: () => api.getKnowledgeGaps(),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useQueryLogs(filters?: { skip?: number; limit?: number }) {
  return useQuery({
    queryKey: ANALYTICS_KEYS.queries(filters),
    queryFn: () => api.getQueryLogs(filters),
    staleTime: 15_000,
    retry: 1,
  });
}
