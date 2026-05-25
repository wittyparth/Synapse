/** Synapse — Organizational Memory & Decision Intelligence types */

export interface KnowledgeEntity {
  id: string;
  name: string;
  entity_type: string;
  summary: string | null;
  metadata: Record<string, unknown>;
  organization_id: string;
  aliases: string[];
  created_at: string;
  updated_at: string;
}

export interface EntityRelationship {
  id: string;
  source_entity_id: string;
  target_entity_id: string;
  relationship_type: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface KnowledgeGraphData {
  entities: KnowledgeEntity[];
  relationships: EntityRelationship[];
}

export interface SynapseDecision {
  id: string;
  title: string;
  description: string;
  decided_by: string;
  decided_at: string;
  chosen_option: string;
  options: SynapseDecisionOption[];
  outcomes: SynapseDecisionOutcome[];
  tags: string[];
  entity_ids: string[];
  organization_id: string;
  created_at: string;
  updated_at: string;
}

export interface SynapseDecisionOption {
  id: string;
  decision_id: string;
  title: string;
  description: string;
  pros: string[];
  cons: string[];
  is_chosen: boolean;
}

export interface SynapseDecisionOutcome {
  id: string;
  decision_id: string;
  description: string;
  outcome_type: string;
  measured_at: string;
  metrics: Record<string, unknown> | null;
}

export interface Conflict {
  id: string;
  title: string;
  description: string;
  severity: "low" | "medium" | "high";
  status: "open" | "resolved" | "dismissed";
  source_a_type: string;
  source_a_id: string;
  source_a_excerpt: string;
  source_b_type: string;
  source_b_id: string | null;
  source_b_excerpt: string | null;
  organization_id: string;
  resolved_at: string | null;
  resolved_by: string | null;
  resolution_notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface Connector {
  id: string;
  connector_type: string;
  connector_name: string;
  status: "connected" | "disconnected" | "error";
  last_sync_at: string | null;
  last_sync_status: "success" | "failed" | null;
  metadata: Record<string, unknown>;
  organization_id: string;
  created_at: string;
  updated_at: string;
}

export interface ConnectorRun {
  id: string;
  connector_id: string;
  status: "running" | "success" | "failed";
  started_at: string;
  completed_at: string | null;
  items_processed: number;
  error_message: string | null;
}

export interface SearchResult {
  answer: string;
  citations: SearchCitation[];
  related_entities: KnowledgeEntity[];
}

export interface SearchCitation {
  source_id: string;
  source_type: string;
  excerpt: string;
  relevance_score: number;
}

export interface AnalyticsData {
  total_documents: number;
  total_entities: number;
  total_decisions: number;
  total_conflicts: number;
  knowledge_gaps: KnowledgeGap[];
  popular_queries: QueryStat[];
  zero_result_queries: QueryStat[];
  search_quality_trend: QualityPoint[];
}

export interface KnowledgeGap {
  topic: string;
  document_count: number;
  gap_score: number;
}

export interface QueryStat {
  query: string;
  count: number;
  last_asked: string;
}

export interface QualityPoint {
  date: string;
  faithfulness: number;
}

export interface OnboardingPath {
  id: string;
  title: string;
  description: string;
  entity_ids: string[];
  steps: OnboardingStep[];
  progress: number;
  created_at: string;
}

export interface OnboardingStep {
  id: string;
  title: string;
  description: string;
  entity_id: string | null;
  completed: boolean;
}
