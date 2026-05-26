"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "sonner";
import {
  ingestFile,
  createSyncSource,
  deleteSyncSource,
  listSyncLogs,
  searchDocuments,
  type SyncSourceCreate,
  type RAGSearchRequest,
} from "@/lib/rag-api";

export const DOCUMENTS_KEYS = {
  all: ["documents"] as const,
  lists: () => [...DOCUMENTS_KEYS.all, "list"] as const,
  list: (filters: any) => [...DOCUMENTS_KEYS.lists(), filters] as const,
  collections: () => [...DOCUMENTS_KEYS.all, "collections"] as const,
  syncSources: () => [...DOCUMENTS_KEYS.all, "sync-sources"] as const,
  syncLogs: (collectionName?: string) => [...DOCUMENTS_KEYS.all, "sync-logs", collectionName] as const,
};

export function useRAGDocuments(filters?: { collection_name?: string; skip?: number; limit?: number }) {
  return useQuery({
    queryKey: DOCUMENTS_KEYS.list(filters),
    queryFn: () => api.listRAGDocuments(filters),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useRAGCollections() {
  return useQuery({
    queryKey: DOCUMENTS_KEYS.collections(),
    queryFn: () => api.listRAGCollections(),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useDeleteRAGDocument() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (docId: string) => api.deleteRAGDocument(docId),
    onSuccess: () => {
      toast.success("Document deleted successfully");
      queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to delete document");
    },
  });
}

export function useRetryIngestion() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (docId: string) => api.retryIngestion(docId),
    onSuccess: () => {
      toast.success("Ingestion retry triggered");
      queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to trigger retry");
    },
  });
}

export function useSyncLocalDirectory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ path, collectionName }: { path: string; collectionName?: string }) =>
      api.syncLocalDirectory(path, collectionName),
    onSuccess: () => {
      toast.success("Local directory sync started");
      queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to sync local directory");
    },
  });
}

export function useSyncSources() {
  return useQuery({
    queryKey: DOCUMENTS_KEYS.syncSources(),
    queryFn: () => api.listSyncSources(),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useTriggerSourceSync() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (sourceId: string) => api.triggerSourceSync(sourceId),
    onSuccess: () => {
      toast.success("Source sync triggered");
      queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to trigger source sync");
    },
  });
}

export function useCreateSyncSource() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: SyncSourceCreate) => createSyncSource(data),
    onSuccess: () => {
      toast.success("Sync source created successfully");
      queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEYS.syncSources() });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to create sync source");
    },
  });
}

export function useDeleteSyncSource() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (sourceId: string) => deleteSyncSource(sourceId),
    onSuccess: () => {
      toast.success("Sync source deleted");
      queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEYS.syncSources() });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to delete sync source");
    },
  });
}

export function useSyncLogs(collectionName?: string) {
  return useQuery({
    queryKey: DOCUMENTS_KEYS.syncLogs(collectionName),
    queryFn: () => listSyncLogs(collectionName),
    staleTime: 10_000,
    retry: 1,
  });
}

export function useIngestFile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ collectionName, file }: { collectionName: string; file: File }) =>
      ingestFile(collectionName, file),
    onSuccess: () => {
      toast.success("Document ingestion started successfully");
      queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to ingest document");
    },
  });
}

export function useSearchDocuments() {
  return useMutation({
    mutationFn: (request: RAGSearchRequest) => searchDocuments(request),
    onError: (error: any) => {
      toast.error(error.message || "Vector search failed");
    },
  });
}
