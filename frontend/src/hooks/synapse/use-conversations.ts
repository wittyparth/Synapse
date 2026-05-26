"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";

export const CONVERSATIONS_KEYS = {
  all: ["conversations"] as const,
  lists: () => [...CONVERSATIONS_KEYS.all, "list"] as const,
  list: (params: any) => [...CONVERSATIONS_KEYS.lists(), params] as const,
  details: () => [...CONVERSATIONS_KEYS.all, "detail"] as const,
  detail: (id: string) => [...CONVERSATIONS_KEYS.details(), id] as const,
  messages: (id: string) => [...CONVERSATIONS_KEYS.detail(id), "messages"] as const,
  shares: (id: string) => [...CONVERSATIONS_KEYS.detail(id), "shares"] as const,
  sharedWithMe: () => [...CONVERSATIONS_KEYS.all, "shared-with-me"] as const,
};

export function useConversationsList(params?: { skip?: number; limit?: number; include_archived?: boolean }) {
  return useQuery({
    queryKey: CONVERSATIONS_KEYS.list(params),
    queryFn: () => api.listConversations(params),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useConversationDetail(conversationId: string) {
  return useQuery({
    queryKey: CONVERSATIONS_KEYS.detail(conversationId),
    queryFn: () => api.getConversation(conversationId),
    enabled: !!conversationId,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useConversationMessages(conversationId: string) {
  return useQuery({
    queryKey: CONVERSATIONS_KEYS.messages(conversationId),
    queryFn: () => apiClient.get<any>(`/v1/conversations/${conversationId}/messages`),
    enabled: !!conversationId,
    staleTime: 10_000,
  });
}

export function useConversationSharesList(conversationId: string) {
  return useQuery({
    queryKey: CONVERSATIONS_KEYS.shares(conversationId),
    queryFn: () => api.listShares(conversationId),
    enabled: !!conversationId,
    staleTime: 30_000,
  });
}

export function useSharedWithMe(params?: { skip?: number; limit?: number }) {
  return useQuery({
    queryKey: CONVERSATIONS_KEYS.sharedWithMe(),
    queryFn: () => api.listSharedWithMe(params),
    staleTime: 30_000,
  });
}

export function useCreateConversationMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (title?: string) => api.createConversation(title),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEYS.lists() });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to create conversation");
    },
  });
}

export function useArchiveConversationMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (conversationId: string) => api.archiveConversation(conversationId),
    onSuccess: (_, conversationId) => {
      toast.success("Conversation archived");
      queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEYS.detail(conversationId) });
      queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEYS.lists() });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to archive conversation");
    },
  });
}

export function useShareConversationMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      conversationId,
      data,
    }: {
      conversationId: string;
      data: { shared_with?: string | null; generate_link?: boolean; permission?: string };
    }) => api.shareConversation(conversationId, data),
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEYS.shares(variables.conversationId) });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to share conversation");
    },
  });
}

export function useRevokeShareMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ conversationId, shareId }: { conversationId: string; shareId: string }) =>
      api.revokeShare(conversationId, shareId),
    onSuccess: (_, variables) => {
      toast.success("Share access revoked");
      queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEYS.shares(variables.conversationId) });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to revoke share");
    },
  });
}

export function useRateMessageMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      conversationId,
      messageId,
      rating,
      comment,
    }: {
      conversationId: string;
      messageId: string;
      rating: number;
      comment?: string | null;
    }) =>
      apiClient.post(`/v1/conversations/${conversationId}/messages/${messageId}/rate`, {
        rating,
        comment,
      }),
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEYS.messages(variables.conversationId) });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to submit rating");
    },
  });
}
