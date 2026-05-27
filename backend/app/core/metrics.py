"""Custom Prometheus metrics for Synapse agents, connectors, and eval."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

# === Agent Metrics ===

# Count per agent type and status (success/failure)
agent_invocations_total = Counter(
    "synapse_agent_invocations_total",
    "Total agent invocations by agent type and status",
    labelnames=["agent_type", "status"],
)

# Duration per agent invocation
agent_duration_seconds = Histogram(
    "synapse_agent_duration_seconds",
    "Agent invocation duration in seconds by agent type",
    labelnames=["agent_type"],
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, float("inf")),
)

# LLM token usage per agent
agent_token_usage_total = Counter(
    "synapse_agent_token_usage_total",
    "Total LLM tokens used by agent type",
    labelnames=["agent_type", "token_type"],  # prompt / completion / total
)

# === Connector Metrics ===

connector_syncs_total = Counter(
    "synapse_connector_syncs_total",
    "Total connector sync runs by connector type and status",
    labelnames=["connector_type", "status"],
)

connector_sync_duration_seconds = Histogram(
    "synapse_connector_sync_duration_seconds",
    "Connector sync duration in seconds by connector type",
    labelnames=["connector_type"],
    buckets=(1.0, 5.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0, float("inf")),
)

connector_items_synced_total = Counter(
    "synapse_connector_items_synced_total",
    "Total items synced per connector type",
    labelnames=["connector_type"],
)

# === Eval / RAG Metrics ===

rag_query_latency_seconds = Histogram(
    "synapse_rag_query_latency_seconds",
    "RAG query latency in seconds",
    labelnames=["collection", "hybrid"],
    buckets=(0.1, 0.5, 1.0, 2.0, 5.0, 10.0, float("inf")),
)

rag_retrieved_chunks_total = Histogram(
    "synapse_rag_retrieved_chunks_total",
    "Number of chunks retrieved per query",
    labelnames=["collection"],
    buckets=(1, 3, 5, 10, 20, 50),
)

# === Cache Metrics ===

rag_cache_hit_total = Counter(
    "synapse_rag_cache_hit_total",
    "Total RAG cache hits by cache type",
    labelnames=["cache"],  # embedding, search, reranker
)

rag_cache_miss_total = Counter(
    "synapse_rag_cache_miss_total",
    "Total RAG cache misses by cache type",
    labelnames=["cache"],  # embedding, search, reranker
)

# === Eval Metrics ===

eval_run_counter = Counter(
    "synapse_eval_runs_total",
    "Total evaluation runs by eval type and status",
    labelnames=["eval_type", "status"],
)

eval_metric_gauge = Gauge(
    "synapse_eval_metric",
    "Evaluation metric value by eval type and metric name",
    labelnames=["eval_type", "dataset", "metric"],
)

# === Staleness Metrics ===

staleness_score_gauge = Gauge(
    "synapse_staleness_score",
    "Current staleness score distribution",
    labelnames=["resource_type"],
)

# === Conflict Metrics ===

conflicts_detected_total = Counter(
    "synapse_conflicts_detected_total",
    "Total conflicts detected by severity",
    labelnames=["severity"],
)

alert_failures_total = Counter(
    "synapse_alert_failures_total",
    "Total alert delivery failures by channel after retry exhaustion",
    labelnames=["channel"],  # slack, email, webhook
)

# === Global counters for quick health ===

knowledge_graph_entities_total = Gauge(
    "synapse_knowledge_graph_entities_total",
    "Total entities in the knowledge graph",
)

knowledge_graph_relationships_total = Gauge(
    "synapse_knowledge_graph_relationships_total",
    "Total relationships in the knowledge graph",
)

# === Phase 4 Metrics ===

kg_extraction_latency_seconds = Histogram(
    "synapse_kg_extraction_latency_seconds",
    "KG extraction latency in seconds",
    labelnames=["chunk_count"],  # bucket by chunk count range: 1-5, 6-10, 11-20, 20+
    buckets=(0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 60.0, float("inf")),
)

rag_retrieval_latency_seconds = Histogram(
    "synapse_rag_retrieval_latency_seconds",
    "RAG retrieval latency in seconds by mode",
    labelnames=["mode"],  # vector, hybrid, graph_enhanced
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, float("inf")),
)

rag_reranker_latency_seconds = Histogram(
    "synapse_rag_reranker_latency_seconds",
    "Reranker latency in seconds by provider",
    labelnames=["provider"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, float("inf")),
)

webhook_delivery_duration_seconds = Histogram(
    "synapse_webhook_delivery_duration_seconds",
    "Webhook delivery HTTP request duration",
    labelnames=["status"],  # success, failed, circuit_open
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, float("inf")),
)

onboarding_path_generation_seconds = Histogram(
    "synapse_onboarding_path_generation_seconds",
    "Time to generate an onboarding path",
    buckets=(0.5, 1.0, 2.0, 5.0, 10.0, 30.0, float("inf")),
)

circuit_breaker_open_total = Gauge(
    "synapse_circuit_breaker_open_total",
    "Number of currently open circuit breakers",
)

# Agent timeout counter
agent_timeout_total = Counter(
    "synapse_agent_timeout_total",
    "Total agent executions that timed out by agent type",
    labelnames=["agent_type"],
)

# === KG Querier Metrics ===

kg_querier_queries_total = Counter(
    "synapse_kg_querier_queries_total",
    "Total graph queries by query type and status",
    labelnames=["query_type", "status"],  # subgraph, path, nl_query, decision_graph, entity_detail, active_at, find_by_name
)

kg_querier_duration_seconds = Histogram(
    "synapse_kg_querier_duration_seconds",
    "Graph query duration in seconds by query type",
    labelnames=["query_type"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, float("inf")),
)

kg_querier_cache_hit_total = Counter(
    "synapse_kg_querier_cache_hit_total",
    "Total querier cache hits by cache type",
    labelnames=["cache_type"],  # subgraph, entity
)

kg_querier_cache_miss_total = Counter(
    "synapse_kg_querier_cache_miss_total",
    "Total querier cache misses by cache type",
    labelnames=["cache_type"],
)


# === KG Extraction Metrics (Phase 4) ===
kg_extraction_tokens_total = Counter(
    "synapse_kg_extraction_tokens_total",
    "Total LLM tokens used for KG extraction by token type",
    labelnames=["token_type"],  # input, output, total
)

kg_extraction_retries_total = Counter(
    "synapse_kg_extraction_retries_total",
    "Total KG extraction retries by reason",
    labelnames=["reason"],  # validation_error, RateLimitError, etc.
)

kg_extraction_failures_total = Counter(
    "synapse_kg_extraction_failures_total",
    "Total KG extraction failures after retry exhaustion by reason",
    labelnames=["reason"],
)

# === KG Resolver Metrics (Phase 4) ===
kg_resolver_stage1_hits_total = Counter(
    "synapse_kg_resolver_stage1_hits_total",
    "Total resolver Stage 1 (exact/fuzzy) hits",
)
kg_resolver_stage2_hits_total = Counter(
    "synapse_kg_resolver_stage2_hits_total",
    "Total resolver Stage 2 (embedding) hits",
)
kg_resolver_llm_calls_total = Counter(
    "synapse_kg_resolver_llm_calls_total",
    "Total resolver LLM verification calls",
)
kg_resolver_duration_seconds = Histogram(
    "synapse_kg_resolver_duration_seconds",
    "Resolver duration in seconds",
    buckets=(0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, float("inf")),
)
kg_resolver_batch_size = Histogram(
    "synapse_kg_resolver_batch_size",
    "Resolver batch size distribution",
    buckets=(1, 2, 5, 10, 20, 50),
)
kg_resolver_cache_hit_total = Counter(
    "synapse_kg_resolver_cache_hit_total",
    "Total resolver cache hits by cache type",
    labelnames=["cache_type"],  # embedding, cross_encoder, resolution
)
kg_resolver_cache_miss_total = Counter(
    "synapse_kg_resolver_cache_miss_total",
    "Total resolver cache misses by cache type",
    labelnames=["cache_type"],
)
kg_resolver_confidence_gauge = Gauge(
    "synapse_kg_resolver_confidence",
    "Resolver confidence score distribution",
    labelnames=["action"],  # create_new, merge, alias
)
kg_resolver_accuracy_gauge = Gauge(
    "synapse_kg_resolver_accuracy",
    "Resolver historical accuracy by method",
    labelnames=["resolution_method"],
)

# === KG Builder Metrics (Phase 4) ===

kg_builder_step_duration_seconds = Histogram(
    "synapse_kg_builder_step_duration_seconds",
    "Per-step duration in the KG builder pipeline",
    labelnames=["step"],
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, float("inf")),
)

kg_builder_extractions_total = Counter(
    "synapse_kg_builder_extractions_total",
    "Total extractions by status (success/partial)",
    labelnames=["status"],
)

kg_builder_entities_stored_total = Counter(
    "synapse_kg_builder_entities_stored_total",
    "Total entities stored by action (created/merged/aliased)",
    labelnames=["action"],
)

kg_builder_skipped_unchanged_total = Counter(
    "synapse_kg_builder_skipped_unchanged_total",
    "Total documents skipped due to unchanged content",
)

kg_builder_duration_seconds = Histogram(
    "synapse_kg_builder_duration_seconds",
    "Full KG builder pipeline duration per document",
    buckets=(1.0, 5.0, 15.0, 30.0, 60.0, 120.0, 300.0, float("inf")),
)

# === Cost Tracking ===
rag_query_cost_total = Counter(
    "synapse_rag_query_cost_total",
    "Estimated cumulative query cost in USD",
    labelnames=["organization_id"],
)


def register_custom_metrics() -> None:
    """Ensure all custom metrics are registered at startup.

    Prometheus_client lazy-initializes metrics on first access, but
    explicitly calling them ensures they appear in /metrics output
    even before any event triggers them.
    """
    # Touch each metric to force registration
    _ = (
        agent_invocations_total,
        agent_duration_seconds,
        agent_token_usage_total,
        connector_syncs_total,
        connector_sync_duration_seconds,
        connector_items_synced_total,
        rag_query_latency_seconds,
        rag_retrieved_chunks_total,
        rag_cache_hit_total,
        rag_cache_miss_total,
        eval_run_counter,
        eval_metric_gauge,
        staleness_score_gauge,
        conflicts_detected_total,
        knowledge_graph_entities_total,
        knowledge_graph_relationships_total,
        kg_extraction_latency_seconds,
        kg_extraction_tokens_total,
        kg_extraction_retries_total,
        kg_extraction_failures_total,
        rag_retrieval_latency_seconds,
        rag_query_cost_total,
        rag_reranker_latency_seconds,
        webhook_delivery_duration_seconds,
        onboarding_path_generation_seconds,
        circuit_breaker_open_total,
        kg_resolver_stage1_hits_total,
        kg_resolver_stage2_hits_total,
        kg_resolver_llm_calls_total,
        kg_resolver_duration_seconds,
        kg_resolver_batch_size,
        kg_resolver_cache_hit_total,
        kg_resolver_cache_miss_total,
        kg_resolver_confidence_gauge,
        kg_resolver_accuracy_gauge,
        kg_builder_step_duration_seconds,
        kg_builder_extractions_total,
        kg_builder_entities_stored_total,
        kg_builder_skipped_unchanged_total,
        kg_builder_duration_seconds,
        kg_querier_queries_total,
        kg_querier_duration_seconds,
        kg_querier_cache_hit_total,
        kg_querier_cache_miss_total,
        alert_failures_total,
    )
