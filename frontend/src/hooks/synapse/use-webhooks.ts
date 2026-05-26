"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "sonner";

export const WEBHOOKS_KEYS = {
  all: ["webhooks"] as const,
  lists: () => [...WEBHOOKS_KEYS.all, "list"] as const,
  list: (filters: any) => [...WEBHOOKS_KEYS.lists(), filters] as const,
  details: () => [...WEBHOOKS_KEYS.all, "detail"] as const,
  detail: (id: string) => [...WEBHOOKS_KEYS.details(), id] as const,
  deliveries: (webhookId: string) => [...WEBHOOKS_KEYS.all, "deliveries", webhookId] as const,
};

export function useWebhooksList(filters?: { skip?: number; limit?: number }) {
  return useQuery({
    queryKey: WEBHOOKS_KEYS.list(filters),
    queryFn: () => api.listWebhooks(filters),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useCreateWebhook() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: { name: string; url: string; events: string[]; description?: string }) =>
      api.createWebhook(data),
    onSuccess: () => {
      toast.success("Webhook created successfully");
      queryClient.invalidateQueries({ queryKey: WEBHOOKS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to create webhook");
    },
  });
}

export function useUpdateWebhook() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ webhookId, data }: { webhookId: string; data: any }) =>
      api.updateWebhook(webhookId, data),
    onSuccess: () => {
      toast.success("Webhook updated successfully");
      queryClient.invalidateQueries({ queryKey: WEBHOOKS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to update webhook");
    },
  });
}

export function useDeleteWebhook() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (webhookId: string) => api.deleteWebhook(webhookId),
    onSuccess: () => {
      toast.success("Webhook deleted successfully");
      queryClient.invalidateQueries({ queryKey: WEBHOOKS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to delete webhook");
    },
  });
}

export function useTestWebhook() {
  return useMutation({
    mutationFn: (webhookId: string) => api.testWebhook(webhookId),
    onSuccess: (data) => {
      if (data?.success) {
        toast.success(`Webhook test successful! Status: ${data?.status_code || 200}`);
      } else {
        toast.warning(`Webhook test failed: ${data?.message || "No response"}`);
      }
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to test webhook");
    },
  });
}

export function useRegenerateWebhookSecret() {
  return useMutation({
    mutationFn: (webhookId: string) => api.regenerateWebhookSecret(webhookId),
    onSuccess: () => {
      toast.success("Webhook secret regenerated");
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to regenerate secret");
    },
  });
}

export function useWebhookDeliveries(webhookId: string) {
  return useQuery({
    queryKey: WEBHOOKS_KEYS.deliveries(webhookId),
    queryFn: () => api.getWebhookDeliveries(webhookId),
    enabled: !!webhookId,
    staleTime: 10_000,
    retry: 1,
  });
}
