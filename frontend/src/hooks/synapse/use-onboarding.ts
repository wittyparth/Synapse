"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";

export const ONBOARDING_KEYS = {
  all: ["onboarding"] as const,
  lists: () => [...ONBOARDING_KEYS.all, "list"] as const,
  list: (filters: any) => [...ONBOARDING_KEYS.lists(), filters] as const,
  details: () => [...ONBOARDING_KEYS.all, "detail"] as const,
  detail: (id: string) => [...ONBOARDING_KEYS.details(), id] as const,
};

export function useOnboardingPathsList(filters?: { skip?: number; limit?: number }) {
  return useQuery({
    queryKey: ONBOARDING_KEYS.list(filters),
    queryFn: () => api.listOnboardingPaths(filters),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useOnboardingPath(pathId: string) {
  return useQuery({
    queryKey: ONBOARDING_KEYS.detail(pathId),
    queryFn: () => api.getOnboardingPath(pathId),
    enabled: !!pathId,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useGenerateOnboardingPath() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (role: string) => {
      return apiClient.post<any>(`/v1/onboarding/generate`, null, { params: { role } });
    },
    onSuccess: () => {
      toast.success("Onboarding path generated successfully");
      queryClient.invalidateQueries({ queryKey: ONBOARDING_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to generate path");
    },
  });
}

export function useUpdateOnboardingPath() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      pathId,
      data,
    }: {
      pathId: string;
      data: {
        completed_steps?: number;
        is_completed?: boolean;
        steps?: any[];
      };
    }) => {
      return apiClient.patch<any>(`/v1/onboarding/${pathId}`, data);
    },
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: ONBOARDING_KEYS.detail(variables.pathId) });
      queryClient.invalidateQueries({ queryKey: ONBOARDING_KEYS.lists() });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to update onboarding progress");
    },
  });
}
