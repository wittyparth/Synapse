/**
 * Typed API client for Synapse.
 *
 * - Re-exports generated types from schema.ts (auth, users, conversations, RAG, knowledge entities)
 * - Defers to the existing apiClient for HTTP transport (cookies, headers, error handling)
 * - Provides typed methods for each endpoint that match actual backend response shapes
 */

import { apiClient } from "@/lib/api-client";
export { apiClient } from "@/lib/api-client";

// Import generated schema types directly from the schema file.
// These are re-exported for convenience — pages import from "@/lib/api".
export type {
  components,
  paths,
  operations,
} from "./schema";
import type { components as SchemaComponents } from "./schema";

// Convenience type to extract a schema type by name
type SchemaType<T extends keyof SchemaComponents["schemas"]> = SchemaComponents["schemas"][T];

// ---------------------------------------------------------------------------
// Generated schema types (re-exported for convenience)
// ---------------------------------------------------------------------------
export type EntityRead = SchemaType<"EntityRead">;
export type EntityVersionRead = SchemaType<"EntityVersionRead">;
export type RelationshipRead = SchemaType<"RelationshipRead">;
export type AliasRead = SchemaType<"AliasRead">;
export type EntityWithNeighbors = SchemaType<"EntityWithNeighbors">;
export type SubgraphResponse = SchemaType<"SubgraphResponse">;
export type ResolveResponse = SchemaType<"ResolveResponse">;
export type MergeResponse = SchemaType<"MergeResponse">;
export type GraphQueryResponse = SchemaType<"GraphQueryResponse">;
export type UserRead = SchemaType<"UserRead">;
export type ConversationRead = SchemaType<"ConversationRead">;
export type ConnectorRead = SchemaType<"ConnectorRead">;
export type WebhookRead = SchemaType<"WebhookRead">;

// ---------------------------------------------------------------------------
// Synapse-specific response types (match actual backend responses)
// ---------------------------------------------------------------------------

export interface ConflictListItem {
  id: string;
  title: string;
  severity: string;
  status: string;
  source_a_type: string | null;
  source_b_type: string | null;
  detection_method: string | null;
  created_at: string;
}

export interface ConflictDetail {
  id: string;
  organization_id: string;
  title: string;
  description: string | null;
  severity: string;
  status: string;
  source_a_type: string | null;
  source_a_id: string | null;
  source_a_excerpt: string | null;
  source_b_type: string | null;
  source_b_id: string | null;
  source_b_excerpt: string | null;
  detection_method: string | null;
  detection_confidence: number | null;
  detection_context: string | null;
  resolved_by_user_id: string | null;
  resolved_at: string | null;
  resolution_note: string | null;
  resolution_type: string | null;
  created_at: string;
  evidence: ConflictEvidenceItem[];
}

export interface ConflictEvidenceItem {
  id: string;
  evidence_type: string | null;
  evidence_id: string | null;
  relevance_score: number | null;
  excerpt: string | null;
}

export interface ConflictDashboard {
  total: number;
  open: number;
  resolved: number;
  high_severity: number;
  [key: string]: unknown;
}

export interface DecisionListItem {
  id: string;
  title: string;
  decision_type: string | null;
  status: string;
  decided_at: string | null;
}

export interface DecisionDetail {
  id: string;
  organization_id: string;
  title: string;
  description: string | null;
  context: string | null;
  decision_type: string | null;
  status: string;
  decided_by_user_id: string | null;
  stakeholders: unknown[];
  decided_at: string | null;
  effective_at: string | null;
  tags: string[];
  extraction_confidence: number;
  options: DecisionOption[];
  outcomes: DecisionOutcome[];
}

export interface DecisionOption {
  id: string;
  title: string;
  description: string | null;
  pros: string[];
  cons: string[];
  is_chosen: boolean;
  rank: number | null;
}

export interface DecisionOutcome {
  id: string;
  rating: string | null;
  summary: string | null;
  evidence: string | null;
  documented_at: string | null;
}

export interface StalenessReview {
  id: string;
  resource_type: string;
  score: number | null;
  status: string;
}

export interface StalenessListResponse {
  items: StalenessReview[];
  total: number;
}

export interface StalenessReviewDetail {
  id: string;
  resource_type: string;
  resource_id: string;
  staleness_score: number | null;
  status: string;
  has_contradiction: boolean;
  age_days: number | null;
}

export interface OnboardingPathListItem {
  id: string;
  role: string;
  step_count: number;
  is_completed: boolean;
}

export interface OnboardingPathDetail {
  id: string;
  role: string;
  steps: unknown[];
  is_completed: boolean;
  completed_steps: number;
}

export interface KnowledgeGap {
  topic: string;
  frequency: number;
}

export interface KnowledgeGapsResponse {
  total_unanswered_queries: number;
  knowledge_gaps: KnowledgeGap[];
}

export interface AnalyticsDashboard {
  events_30d: number;
  total_decisions: number;
  conflicts: Record<string, unknown>;
  staleness: Record<string, unknown>;
  queries_30d: number;
  queries_without_answers: number;
  [key: string]: unknown;
}

export interface QueryLogItem {
  query_text: string;
  result_count: number;
  created_at: string;
}

export interface QueryLogsResponse {
  items: QueryLogItem[];
  total: number;
}

// ---------------------------------------------------------------------------
// Typed API Client
// ---------------------------------------------------------------------------

class TypedApiClient {
  // -----------------------------------------------------------------------
  // Knowledge Graph / Entities
  // -----------------------------------------------------------------------

  private toParams(
    obj?: Record<string, string | number | undefined>,
  ): Record<string, string> | undefined {
    if (!obj) return undefined;
    const out: Record<string, string> = {};
    for (const [k, v] of Object.entries(obj)) {
      if (v !== undefined && v !== null) out[k] = String(v);
    }
    return Object.keys(out).length > 0 ? out : undefined;
  }

  async listEntities(params?: {
    entity_type?: string;
    q?: string;
    skip?: number;
    limit?: number;
  }): Promise<EntityRead[]> {
    return apiClient.get<EntityRead[]>("/v1/knowledge/entities", {
      params: this.toParams(params),
    });
  }

  async getEntity(entityId: string): Promise<EntityWithNeighbors> {
    return apiClient.get<EntityWithNeighbors>(
      `/v1/knowledge/entities/${entityId}`,
    );
  }

  async getEntityGraph(
    entityId: string,
    params?: { depth?: number; relationship_types?: string },
  ): Promise<SubgraphResponse> {
    return apiClient.get<SubgraphResponse>(
      `/v1/knowledge/entities/${entityId}/graph`,
      { params: this.toParams(params) },
    );
  }

  async searchEntities(params: {
    q: string;
    entity_type?: string;
    limit?: number;
  }): Promise<EntityRead[]> {
    return apiClient.get<EntityRead[]>("/v1/knowledge/search", {
      params: this.toParams(params),
    });
  }

  async listRelationships(params?: {
    relationship_type?: string;
    entity_id?: string;
    skip?: number;
    limit?: number;
  }): Promise<RelationshipRead[]> {
    return apiClient.get<RelationshipRead[]>("/v1/knowledge/relationships", {
      params: this.toParams(params),
    });
  }

  async getEntityAliases(entityId: string): Promise<AliasRead[]> {
    return apiClient.get<AliasRead[]>(`/v1/knowledge/entities/${entityId}/aliases`);
  }

  async getEntityVersions(entityId: string): Promise<EntityVersionRead[]> {
    return apiClient.get<EntityVersionRead[]>(`/v1/knowledge/entities/${entityId}/versions`);
  }

  async getEntityRelationships(entityId: string): Promise<RelationshipRead[]> {
    return apiClient.get<RelationshipRead[]>(`/v1/knowledge/entities/${entityId}/relationships`);
  }

  async createAlias(entityId: string, name: string): Promise<AliasRead> {
    return apiClient.post<AliasRead>(`/v1/knowledge/entities/${entityId}/aliases`, { name });
  }

  async deleteAlias(aliasId: string): Promise<any> {
    return apiClient.delete(`/v1/knowledge/aliases/${aliasId}`);
  }


  // -----------------------------------------------------------------------
  // Conflicts
  // -----------------------------------------------------------------------

  async listConflicts(params?: {
    status?: string;
    severity?: string;
    skip?: number;
    limit?: number;
  }): Promise<ConflictListItem[]> {
    return apiClient.get<ConflictListItem[]>("/v1/conflicts", {
      params: this.toParams(params),
    });
  }

  async getConflict(conflictId: string): Promise<ConflictDetail> {
    return apiClient.get<ConflictDetail>(`/v1/conflicts/${conflictId}`);
  }

  async resolveConflict(
    conflictId: string,
    resolutionType: string,
    resolutionNote?: string,
  ): Promise<ConflictDetail> {
    return apiClient.post<ConflictDetail>(
      `/v1/conflicts/${conflictId}/resolve`,
      undefined,
      {
        params: {
          resolution_type: resolutionType,
          ...(resolutionNote ? { resolution_note: resolutionNote } : {}),
        },
      },
    );
  }

  async getConflictDashboard(): Promise<ConflictDashboard> {
    return apiClient.get<ConflictDashboard>("/v1/conflicts/dashboard");
  }

  // -----------------------------------------------------------------------
  // Decisions
  // -----------------------------------------------------------------------

  async listDecisions(params?: {
    status?: string;
    decision_type?: string;
    skip?: number;
    limit?: number;
  }): Promise<DecisionListItem[]> {
    return apiClient.get<DecisionListItem[]>("/v1/decisions", {
      params: this.toParams(params),
    });
  }

  async getDecision(decisionId: string): Promise<DecisionDetail> {
    return apiClient.get<DecisionDetail>(`/v1/decisions/${decisionId}`);
  }

  async searchDecisions(params?: {
    q?: string;
    entity_id?: string;
    date_from?: string;
    date_to?: string;
  }): Promise<{ items: DecisionListItem[]; total: number }> {
    return apiClient.get("/v1/decisions/search", {
      params: this.toParams(params),
    });
  }

  // -----------------------------------------------------------------------
  // Onboarding
  // -----------------------------------------------------------------------

  async listOnboardingPaths(params?: {
    skip?: number;
    limit?: number;
  }): Promise<OnboardingPathListItem[]> {
    return apiClient.get<OnboardingPathListItem[]>("/v1/onboarding", {
      params: this.toParams(params),
    });
  }

  async getOnboardingPath(pathId: string): Promise<OnboardingPathDetail> {
    return apiClient.get<OnboardingPathDetail>(
      `/v1/onboarding/${pathId}`,
    );
  }

  // -----------------------------------------------------------------------
  // Staleness
  // -----------------------------------------------------------------------

  async listStalenessReviews(params?: {
    status?: string;
    skip?: number;
    limit?: number;
  }): Promise<StalenessListResponse> {
    return apiClient.get<StalenessListResponse>("/v1/staleness", {
      params: this.toParams(params),
    });
  }

  async getStalenessDashboard(): Promise<Record<string, unknown>> {
    return apiClient.get("/v1/staleness/dashboard");
  }

  // -----------------------------------------------------------------------
  // Analytics
  // -----------------------------------------------------------------------

  async getAnalyticsDashboard(): Promise<AnalyticsDashboard> {
    return apiClient.get<AnalyticsDashboard>("/v1/analytics/dashboard");
  }

  async getKnowledgeGaps(): Promise<KnowledgeGapsResponse> {
    return apiClient.get<KnowledgeGapsResponse>("/v1/analytics/gaps");
  }

  async getQueryLogs(params?: {
    skip?: number;
    limit?: number;
  }): Promise<QueryLogsResponse> {
    return apiClient.get<QueryLogsResponse>("/v1/analytics/queries", {
      params: this.toParams(params),
    });
  }

  // -----------------------------------------------------------------------
  // RAG / Documents
  // -----------------------------------------------------------------------

  async listRAGDocuments(params?: {
    collection_name?: string;
    skip?: number;
    limit?: number;
  }): Promise<any> {
    return apiClient.get("/v1/rag/documents", {
      params: this.toParams(params),
    });
  }

  async deleteRAGDocument(docId: string): Promise<any> {
    return apiClient.delete(`/v1/rag/documents/${docId}`);
  }

  async retryIngestion(docId: string): Promise<any> {
    return apiClient.post(`/v1/rag/documents/${docId}/retry`);
  }

  async listRAGCollections(): Promise<string[]> {
    return apiClient.get<string[]>("/v1/rag/collections");
  }

  async syncLocalDirectory(path: string, collectionName: string = "documents"): Promise<any> {
    return apiClient.post("/v1/rag/sync/local", {
      path,
      collection_name: collectionName,
      mode: "full"
    });
  }

  async listSyncSources(): Promise<any> {
    return apiClient.get("/v1/rag/sync/sources");
  }

  async triggerSourceSync(sourceId: string): Promise<any> {
    return apiClient.post(`/v1/rag/sync/sources/${sourceId}/trigger`);
  }

  // -----------------------------------------------------------------------
  // Webhooks
  // -----------------------------------------------------------------------

  async listWebhooks(params?: {
    skip?: number;
    limit?: number;
  }): Promise<any> {
    return apiClient.get("/v1/webhooks", {
      params: this.toParams(params),
    });
  }

  async createWebhook(data: { name: string; url: string; events: string[]; description?: string }): Promise<any> {
    return apiClient.post("/v1/webhooks", data);
  }

  async updateWebhook(webhookId: string, data: any): Promise<any> {
    return apiClient.patch(`/v1/webhooks/${webhookId}`, data);
  }

  async deleteWebhook(webhookId: string): Promise<any> {
    return apiClient.delete(`/v1/webhooks/${webhookId}`);
  }

  async testWebhook(webhookId: string): Promise<any> {
    return apiClient.post(`/v1/webhooks/${webhookId}/test`);
  }

  async regenerateWebhookSecret(webhookId: string): Promise<any> {
    return apiClient.post(`/v1/webhooks/${webhookId}/regenerate-secret`);
  }

  async getWebhookDeliveries(webhookId: string): Promise<any> {
    return apiClient.get(`/v1/webhooks/${webhookId}/deliveries`);
  }

  // -----------------------------------------------------------------------
  // Conversations
  // -----------------------------------------------------------------------

  async listConversations(params?: {
    skip?: number;
    limit?: number;
    include_archived?: boolean;
  }): Promise<any> {
    return apiClient.get("/v1/conversations", {
      params: this.toParams({
        skip: params?.skip,
        limit: params?.limit,
        include_archived: params?.include_archived ? "true" : "false"
      }),
    });
  }

  async createConversation(title?: string): Promise<any> {
    return apiClient.post("/v1/conversations", title ? { title } : null);
  }

  async getConversation(conversationId: string): Promise<any> {
    return apiClient.get(`/v1/conversations/${conversationId}`);
  }

  async archiveConversation(conversationId: string): Promise<any> {
    return apiClient.post(`/v1/conversations/${conversationId}/archive`);
  }

  // -----------------------------------------------------------------------
  // Users / Settings
  // -----------------------------------------------------------------------

  async updateMe(data: { email?: string; full_name?: string; password?: string }): Promise<any> {
    return apiClient.patch("/v1/users/me", data);
  }

  // -----------------------------------------------------------------------
  // Connectors (Full Suite)
  // -----------------------------------------------------------------------

  async listConnectors(): Promise<any> {
    return apiClient.get("/v1/connectors");
  }

  async createConnector(data: any): Promise<any> {
    return apiClient.post("/v1/connectors", data);
  }

  async deleteConnector(connectorId: string): Promise<any> {
    return apiClient.delete(`/v1/connectors/${connectorId}`);
  }

  async getConnectorAuthUrl(connectorId: string): Promise<any> {
    return apiClient.get(`/v1/connectors/${connectorId}/auth-url`);
  }

  async syncConnector(connectorId: string): Promise<any> {
    return apiClient.post(`/v1/connectors/${connectorId}/sync`);
  }

  async disconnectConnector(connectorId: string): Promise<any> {
    return apiClient.post(`/v1/connectors/${connectorId}/disconnect`);
  }

  // -----------------------------------------------------------------------
  // Admin Panel
  // -----------------------------------------------------------------------

  async getAdminSummary(days: number = 30): Promise<any> {
    return apiClient.get("/v1/admin/summary", {
      params: this.toParams({ days }),
    });
  }

  async getAdminRatings(params?: {
    skip?: number;
    limit?: number;
    rating_filter?: number;
    with_comments_only?: boolean;
  }): Promise<any> {
    return apiClient.get("/v1/admin", {
      params: this.toParams({
        skip: params?.skip,
        limit: params?.limit,
        rating_filter: params?.rating_filter,
        with_comments_only: params?.with_comments_only ? "true" : "false"
      }),
    });
  }

  async getAdminConversations(params?: {
    skip?: number;
    limit?: number;
    search?: string;
  }): Promise<any> {
    return apiClient.get("/v1/admin/conversations", {
      params: this.toParams(params),
    });
  }

  async getAdminUsers(params?: {
    skip?: number;
    limit?: number;
    search?: string;
  }): Promise<any> {
    return apiClient.get("/v1/admin/conversations/users", {
      params: this.toParams(params),
    });
  }

  async listUsers(params?: { page?: number; size?: number }): Promise<any> {
    return apiClient.get("/v1/users", {
      params: this.toParams(params),
    });
  }

  async updateUserRole(userId: string, role: string): Promise<any> {
    return apiClient.patch(`/v1/users/${userId}`, { role });
  }

  async deleteUser(userId: string): Promise<any> {
    return apiClient.delete(`/v1/users/${userId}`);
  }

  // -----------------------------------------------------------------------
  // Knowledge Graph Resolve / Merge / Advanced query
  // -----------------------------------------------------------------------

  async resolveEntities(entityAId: string, entityBId: string): Promise<any> {
    return apiClient.post("/v1/knowledge/entities/resolve", {
      entity_a_id: entityAId,
      entity_b_id: entityBId,
    });
  }

  async mergeEntities(canonicalId: string, aliasIds: string[]): Promise<any> {
    return apiClient.post("/v1/knowledge/entities/merge", {
      canonical_id: canonicalId,
      alias_ids: aliasIds,
    });
  }

  async queryGraph(query: string, maxDepth: number = 2): Promise<any> {
    return apiClient.post("/v1/knowledge/graph/query", {
      query,
      max_depth: maxDepth,
    });
  }

  // -----------------------------------------------------------------------
  // Conversations Share & Export & LLM Models
  // -----------------------------------------------------------------------

  async shareConversation(
    conversationId: string,
    data: { shared_with?: string | null; generate_link?: boolean; permission?: string },
  ): Promise<any> {
    return apiClient.post(`/v1/conversations/${conversationId}/shares`, data);
  }

  async listShares(conversationId: string): Promise<any> {
    return apiClient.get(`/v1/conversations/${conversationId}/shares`);
  }

  async revokeShare(conversationId: string, shareId: string): Promise<any> {
    return apiClient.delete(`/v1/conversations/${conversationId}/shares/${shareId}`);
  }

  async listSharedWithMe(params?: { skip?: number; limit?: number }): Promise<any> {
    return apiClient.get("/v1/conversations/shared-with-me", {
      params: this.toParams(params),
    });
  }

  async exportConversations(): Promise<any> {
    return apiClient.get("/v1/conversations/export");
  }

  async listModels(): Promise<any> {
    return apiClient.get("/v1/agent/agent/models");
  }

  // -----------------------------------------------------------------------
  // Decisions Timeline
  // -----------------------------------------------------------------------

  async getDecisionTimeline(params?: { date_from?: string; date_to?: string }): Promise<any> {
    return apiClient.get("/v1/decisions/timeline", {
      params: this.toParams(params),
    });
  }

  // -----------------------------------------------------------------------
  // User Avatar & Preferences
  // -----------------------------------------------------------------------

  async uploadAvatar(file: File): Promise<any> {
    const formData = new FormData();
    formData.append("file", file);
    return apiClient.post("/v1/users/me/avatar", formData);
  }

  // -----------------------------------------------------------------------
  // Staleness Overrides
  // -----------------------------------------------------------------------

  async updateStalenessReview(reviewId: string, data: { status?: string; review_note?: string }): Promise<any> {
    return apiClient.patch(`/v1/staleness/${reviewId}`, data);
  }

  async runStalenessScan(): Promise<any> {
    return apiClient.post("/v1/staleness/scan");
  }
}

/** Singleton typed API client */
export const api = new TypedApiClient();
