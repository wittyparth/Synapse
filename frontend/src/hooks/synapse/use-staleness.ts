"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";

export const STALENESS_KEYS = {
  all: ["staleness"] as const,
  lists: () => [...STALENESS_KEYS.all, "list"] as const,
  list: (filters: any) => [...STALENESS_KEYS.lists(), filters] as const,
  dashboard: () => [...STALENESS_KEYS.all, "dashboard"] as const,
};

export function useStalenessReviews(filters?: { status?: string; skip?: number; limit?: number }) {
  return useQuery({
    queryKey: STALENESS_KEYS.list(filters),
    queryFn: () => api.listStalenessReviews(filters),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useStalenessDashboard() {
  return useQuery({
    queryKey: STALENESS_KEYS.dashboard(),
    queryFn: () => api.getStalenessDashboard(),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useUpdateStalenessReview() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      reviewId,
      data,
    }: {
      reviewId: string;
      data: {
        status?: string;
        review_note?: string;
        has_contradiction?: boolean;
      };
    }) => {
      return apiClient.patch<any>(`/v1/staleness/${reviewId}`, data);
    },
    onSuccess: () => {
      toast.success("Staleness review updated successfully");
      queryClient.invalidateQueries({ queryKey: STALENESS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to update review");
    },
  });
}

export function useRunStalenessScan() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => {
      return apiClient.post<any>("/v1/staleness/scan");
    },
    onSuccess: () => {
      toast.success("Staleness scan started");
      queryClient.invalidateQueries({ queryKey: STALENESS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to start scan");
    },
  });
}
