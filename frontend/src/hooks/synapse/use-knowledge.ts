"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { apiClient } from "@/lib/api-client";
import { toast } from "sonner";

export const KNOWLEDGE_KEYS = {
  all: ["knowledge"] as const,
  entities: () => [...KNOWLEDGE_KEYS.all, "entities"] as const,
  entitiesList: (filters: any) => [...KNOWLEDGE_KEYS.entities(), "list", filters] as const,
  entityDetails: () => [...KNOWLEDGE_KEYS.all, "entity-details"] as const,
  entityDetail: (id: string) => [...KNOWLEDGE_KEYS.entityDetails(), id] as const,
  entityAliases: (id: string) => [...KNOWLEDGE_KEYS.entityDetail(id), "aliases"] as const,
  entityVersions: (id: string) => [...KNOWLEDGE_KEYS.entityDetail(id), "versions"] as const,
  entityRelationships: (id: string) => [...KNOWLEDGE_KEYS.entityDetail(id), "relationships"] as const,
  entityGraphs: () => [...KNOWLEDGE_KEYS.all, "entity-graphs"] as const,
  entityGraph: (id: string, filters: any) => [...KNOWLEDGE_KEYS.entityGraphs(), id, filters] as const,
  search: (params: any) => [...KNOWLEDGE_KEYS.all, "search", params] as const,
  relationships: (filters: any) => [...KNOWLEDGE_KEYS.all, "relationships", filters] as const,
};

export function useEntitiesList(filters?: { entity_type?: string; q?: string; skip?: number; limit?: number }) {
  return useQuery({
    queryKey: KNOWLEDGE_KEYS.entitiesList(filters),
    queryFn: () => api.listEntities(filters),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useEntity(entityId: string) {
  return useQuery({
    queryKey: KNOWLEDGE_KEYS.entityDetail(entityId),
    queryFn: () => api.getEntity(entityId),
    enabled: !!entityId,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useEntityGraph(entityId: string, params?: { depth?: number; relationship_types?: string }) {
  return useQuery({
    queryKey: KNOWLEDGE_KEYS.entityGraph(entityId, params),
    queryFn: () => api.getEntityGraph(entityId, params),
    enabled: !!entityId,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useSearchEntities(params: { q: string; entity_type?: string; limit?: number }) {
  return useQuery({
    queryKey: KNOWLEDGE_KEYS.search(params),
    queryFn: () => api.searchEntities(params),
    enabled: !!params.q,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useRelationshipsList(filters?: { relationship_type?: string; entity_id?: string; skip?: number; limit?: number }) {
  return useQuery({
    queryKey: KNOWLEDGE_KEYS.relationships(filters),
    queryFn: () => api.listRelationships(filters),
    staleTime: 30_000,
    retry: 1,
  });
}

export function useEntityAliases(entityId: string) {
  return useQuery({
    queryKey: KNOWLEDGE_KEYS.entityAliases(entityId),
    queryFn: () => api.getEntityAliases(entityId),
    enabled: !!entityId,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useEntityVersions(entityId: string) {
  return useQuery({
    queryKey: KNOWLEDGE_KEYS.entityVersions(entityId),
    queryFn: () => api.getEntityVersions(entityId),
    enabled: !!entityId,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useEntityRelationships(entityId: string) {
  return useQuery({
    queryKey: KNOWLEDGE_KEYS.entityRelationships(entityId),
    queryFn: () => api.getEntityRelationships(entityId),
    enabled: !!entityId,
    staleTime: 30_000,
    retry: 1,
  });
}

export function useCreateAlias() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ entityId, name }: { entityId: string; name: string }) =>
      api.createAlias(entityId, name),
    onSuccess: (_, { entityId }) => {
      toast.success("Alias added successfully");
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_KEYS.entityAliases(entityId) });
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_KEYS.entityDetail(entityId) });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to add alias");
    },
  });
}

export function useDeleteAlias() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ aliasId }: { aliasId: string; entityId: string }) =>
      api.deleteAlias(aliasId),
    onSuccess: (_, { entityId }) => {
      toast.success("Alias removed successfully");
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_KEYS.entityAliases(entityId) });
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_KEYS.entityDetail(entityId) });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to delete alias");
    },
  });
}

export function useResolveEntities() {
  return useMutation({
    mutationFn: ({ entityAId, entityBId }: { entityAId: string; entityBId: string }) =>
      api.resolveEntities(entityAId, entityBId),
    onError: (error: any) => {
      toast.error(error.message || "Failed to resolve entities");
    },
  });
}

export function useMergeEntities() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ canonicalId, aliasIds }: { canonicalId: string; aliasIds: string[] }) =>
      api.mergeEntities(canonicalId, aliasIds),
    onSuccess: () => {
      toast.success("Entities merged successfully");
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_KEYS.all });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to merge entities");
    },
  });
}

export function useQueryGraph() {
  return useMutation({
    mutationFn: ({ query, maxDepth }: { query: string; maxDepth?: number }) =>
      api.queryGraph(query, maxDepth),
    onError: (error: any) => {
      toast.error(error.message || "Graph query failed");
    },
  });
}

export function useUpdateEntity() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ entityId, data }: { entityId: string; data: { name?: string; entity_type?: string; description?: string } }) =>
      apiClient.patch(`/v1/knowledge/entities/${entityId}`, data),
    onSuccess: (_, { entityId }) => {
      toast.success("Entity updated successfully");
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_KEYS.entityDetail(entityId) });
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_KEYS.entities() });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to update entity");
    },
  });
}
