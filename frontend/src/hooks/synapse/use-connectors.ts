"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "sonner";

export const CONNECTORS_KEYS = {
  all: ["connectors"] as const,
  lists: () => [...CONNECTORS_KEYS.all, "list"] as const,
};

export function useConnectorsList() {
  return useQuery({
    queryKey: CONNECTORS_KEYS.lists(),
    queryFn: () => api.listConnectors(),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useCreateConnector() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: any) => api.createConnector(data),
    onSuccess: () => {
      toast.success("Connector created successfully");
      queryClient.invalidateQueries({ queryKey: CONNECTORS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to create connector");
    },
  });
}

export function useDeleteConnector() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (connectorId: string) => api.deleteConnector(connectorId),
    onSuccess: () => {
      toast.success("Connector deleted successfully");
      queryClient.invalidateQueries({ queryKey: CONNECTORS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to delete connector");
    },
  });
}

export function useConnectorAuthUrl() {
  return useMutation({
    mutationFn: (connectorId: string) => api.getConnectorAuthUrl(connectorId),
    onError: (error: any) => {
      toast.error(error.message || "Failed to get auth URL");
    },
  });
}

export function useSyncConnector() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (connectorId: string) => api.syncConnector(connectorId),
    onSuccess: () => {
      toast.success("Connector sync triggered");
      queryClient.invalidateQueries({ queryKey: CONNECTORS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to trigger sync");
    },
  });
}

export function useDisconnectConnector() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (connectorId: string) => api.disconnectConnector(connectorId),
    onSuccess: () => {
      toast.success("Connector disconnected");
      queryClient.invalidateQueries({ queryKey: CONNECTORS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to disconnect connector");
    },
  });
}
