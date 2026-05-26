"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "sonner";

export const ADMIN_KEYS = {
  all: ["admin"] as const,
  summary: (days: number) => [...ADMIN_KEYS.all, "summary", days] as const,
  ratings: (filters: any) => [...ADMIN_KEYS.all, "ratings", filters] as const,
  conversations: (filters: any) => [...ADMIN_KEYS.all, "conversations", filters] as const,
  users: (filters: any) => [...ADMIN_KEYS.all, "users", filters] as const,
  userList: (filters: any) => [...ADMIN_KEYS.all, "userList", filters] as const,
};

export function useAdminSummary(days: number = 30) {
  return useQuery({
    queryKey: ADMIN_KEYS.summary(days),
    queryFn: () => api.getAdminSummary(days),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useAdminRatings(params?: {
  skip?: number;
  limit?: number;
  rating_filter?: number;
  with_comments_only?: boolean;
}) {
  return useQuery({
    queryKey: ADMIN_KEYS.ratings(params),
    queryFn: () => api.getAdminRatings(params),
    staleTime: 15_000,
    retry: 1,
  });
}

export function useAdminConversations(params?: {
  skip?: number;
  limit?: number;
  search?: string;
}) {
  return useQuery({
    queryKey: ADMIN_KEYS.conversations(params),
    queryFn: () => api.getAdminConversations(params),
    staleTime: 15_000,
    retry: 1,
  });
}

export function useAdminUsers(params?: {
  skip?: number;
  limit?: number;
  search?: string;
}) {
  return useQuery({
    queryKey: ADMIN_KEYS.users(params),
    queryFn: () => api.getAdminUsers(params),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useListUsers(params?: { page?: number; size?: number }) {
  return useQuery({
    queryKey: ADMIN_KEYS.userList(params),
    queryFn: () => api.listUsers(params),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useUpdateUserRole() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: string }) =>
      api.updateUserRole(userId, role),
    onSuccess: () => {
      toast.success("User role updated successfully");
      queryClient.invalidateQueries({ queryKey: ADMIN_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to update user role");
    },
  });
}

export function useDeleteUser() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (userId: string) => api.deleteUser(userId),
    onSuccess: () => {
      toast.success("User deleted successfully");
      queryClient.invalidateQueries({ queryKey: ADMIN_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to delete user");
    },
  });
}
