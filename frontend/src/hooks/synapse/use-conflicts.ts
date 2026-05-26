"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "sonner";

export const CONFLICTS_KEYS = {
  all: ["conflicts"] as const,
  lists: () => [...CONFLICTS_KEYS.all, "list"] as const,
  list: (filters: any) => [...CONFLICTS_KEYS.lists(), filters] as const,
  details: () => [...CONFLICTS_KEYS.all, "detail"] as const,
  detail: (id: string) => [...CONFLICTS_KEYS.details(), id] as const,
  dashboard: () => [...CONFLICTS_KEYS.all, "dashboard"] as const,
};

export function useConflictsList(filters?: { status?: string; severity?: string; skip?: number; limit?: number }) {
  return useQuery({
    queryKey: CONFLICTS_KEYS.list(filters),
    queryFn: () => api.listConflicts(filters),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useConflictDetail(conflictId: string) {
  return useQuery({
    queryKey: CONFLICTS_KEYS.detail(conflictId),
    queryFn: () => api.getConflict(conflictId),
    enabled: !!conflictId,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useConflictDashboard() {
  return useQuery({
    queryKey: CONFLICTS_KEYS.dashboard(),
    queryFn: () => api.getConflictDashboard(),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useResolveConflict() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      conflictId,
      resolutionType,
      resolutionNote,
    }: {
      conflictId: string;
      resolutionType: string;
      resolutionNote?: string;
    }) => api.resolveConflict(conflictId, resolutionType, resolutionNote),
    onSuccess: () => {
      toast.success("Conflict resolved successfully");
      queryClient.invalidateQueries({ queryKey: CONFLICTS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to resolve conflict");
    },
  });
}
