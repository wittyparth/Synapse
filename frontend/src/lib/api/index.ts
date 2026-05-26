/**
 * Typed API client for Synapse.
 *
 * - Re-exports generated types from schema.ts (auth, users, conversations, RAG, knowledge entities)
 * - Defers to the existing apiClient for HTTP transport (cookies, headers, error handling)
 * - Provides typed methods for each endpoint that match actual backend response shapes
 */

import { apiClient } from "@/lib/api-client";
export { apiClient } from "@/lib/api-client";

// Re-export generated types (auth, users, conversations, RAG, knowledge entities, etc.)
export type {
  components,
  paths,
  operations,
} from "./schema";

// Convenience type to extract schema type
type Schema<T extends keyof components["schemas"]> = components["schemas"][T];

// ---------------------------------------------------------------------------
// Generated schema types (re-exported for convenience)
// ---------------------------------------------------------------------------
export type EntityRead = Schema<"EntityRead">;
export type EntityVersionRead = Schema<"EntityVersionRead">;
export type RelationshipRead = Schema<"RelationshipRead">;
export type AliasRead = Schema<"AliasRead">;
export type EntityWithNeighbors = Schema<"EntityWithNeighbors">;
export type SubgraphResponse = Schema<"SubgraphResponse">;
export type ResolveResponse = Schema<"ResolveResponse">;
export type MergeResponse = Schema<"MergeResponse">;
export type GraphQueryResponse = Schema<"GraphQueryResponse">;
export type UserRead = Schema<"UserRead">;
export type ConversationRead = Schema<"ConversationRead">;
export type ConnectorRead = Schema<"ConnectorRead">;
export type WebhookRead = Schema<"WebhookRead">;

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

  async listEntities(params?: {
    entity_type?: string;
    q?: string;
    skip?: number;
    limit?: number;
  }): Promise<EntityRead[]> {
    return apiClient.get<EntityRead[]>("/v1/knowledge/entities", {
      params: params as Record<string, string>,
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
      { params: params as Record<string, string> },
    );
  }

  async searchEntities(params: {
    q: string;
    entity_type?: string;
    limit?: number;
  }): Promise<EntityRead[]> {
    return apiClient.get<EntityRead[]>("/v1/knowledge/search", {
      params: params as Record<string, string>,
    });
  }

  async listRelationships(params?: {
    relationship_type?: string;
    entity_id?: string;
    skip?: number;
    limit?: number;
  }): Promise<RelationshipRead[]> {
    return apiClient.get<RelationshipRead[]>("/v1/knowledge/relationships", {
      params: params as Record<string, string>,
    });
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
      params: params as Record<string, string>,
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
      params: params as Record<string, string>,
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
      params: params as Record<string, string>,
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
      params: params as Record<string, string>,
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
      params: params as Record<string, string>,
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
      params: params as Record<string, string>,
    });
  }
}

/** Singleton typed API client */
export const api = new TypedApiClient();
