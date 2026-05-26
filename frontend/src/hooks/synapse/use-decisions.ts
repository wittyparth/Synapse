"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";

export const DECISIONS_KEYS = {
  all: ["decisions"] as const,
  lists: () => [...DECISIONS_KEYS.all, "list"] as const,
  list: (filters: any) => [...DECISIONS_KEYS.lists(), filters] as const,
  details: () => [...DECISIONS_KEYS.all, "detail"] as const,
  detail: (id: string) => [...DECISIONS_KEYS.details(), id] as const,
  search: (params: any) => [...DECISIONS_KEYS.all, "search", params] as const,
};

export function useDecisionsList(filters?: { status?: string; decision_type?: string; skip?: number; limit?: number }) {
  return useQuery({
    queryKey: DECISIONS_KEYS.list(filters),
    queryFn: () => api.listDecisions(filters),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useDecisionDetail(decisionId: string) {
  return useQuery({
    queryKey: DECISIONS_KEYS.detail(decisionId),
    queryFn: () => api.getDecision(decisionId),
    enabled: !!decisionId,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useSearchDecisions(params?: { q?: string; entity_id?: string; date_from?: string; date_to?: string }) {
  return useQuery({
    queryKey: DECISIONS_KEYS.search(params),
    queryFn: () => api.searchDecisions(params),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useCreateDecision() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: {
      title: string;
      description?: string;
      context?: string;
      decision_type?: string;
      status: string;
      decided_by_user_id?: string;
      stakeholders?: string[];
      decided_at?: string;
      effective_at?: string;
      tags?: string[];
    }) => {
      // Create decision manual endpoint
      return apiClient.post<any>("/v1/decisions", data);
    },
    onSuccess: () => {
      toast.success("Decision captured successfully");
      queryClient.invalidateQueries({ queryKey: DECISIONS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to capture decision");
    },
  });
}

export function useUpdateDecision() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      decisionId,
      data,
    }: {
      decisionId: string;
      data: {
        title?: string;
        description?: string;
        context?: string;
        decision_type?: string;
        status?: string;
        stakeholders?: string[];
        decided_at?: string;
        effective_at?: string;
        tags?: string[];
      };
    }) => {
      return apiClient.patch<any>(`/v1/decisions/${decisionId}`, data);
    },
    onSuccess: (_, variables) => {
      toast.success("Decision updated successfully");
      queryClient.invalidateQueries({ queryKey: DECISIONS_KEYS.detail(variables.decisionId) });
      queryClient.invalidateQueries({ queryKey: DECISIONS_KEYS.lists() });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to update decision");
    },
  });
}

export function useAddDecisionOption() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      decisionId,
      data,
    }: {
      decisionId: string;
      data: {
        title: string;
        description?: string;
        pros?: string[];
        cons?: string[];
        is_chosen?: boolean;
        rank?: number;
      };
    }) => {
      return apiClient.post<any>(`/v1/decisions/${decisionId}/options`, data);
    },
    onSuccess: (_, variables) => {
      toast.success("Option added successfully");
      queryClient.invalidateQueries({ queryKey: DECISIONS_KEYS.detail(variables.decisionId) });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to add option");
    },
  });
}

export function useAddDecisionOutcome() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      decisionId,
      data,
    }: {
      decisionId: string;
      data: {
        rating?: string;
        summary?: string;
        evidence?: string;
        documented_at?: string;
      };
    }) => {
      return apiClient.post<any>(`/v1/decisions/${decisionId}/outcomes`, data);
    },
    onSuccess: (_, variables) => {
      toast.success("Outcome logged successfully");
      queryClient.invalidateQueries({ queryKey: DECISIONS_KEYS.detail(variables.decisionId) });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to log outcome");
    },
  });
}

export function useDecisionTimeline(params?: { date_from?: string; date_to?: string }) {
  return useQuery({
    queryKey: [...DECISIONS_KEYS.all, "timeline", params],
    queryFn: () => api.getDecisionTimeline(params),
    staleTime: 30_000,
  });
}
