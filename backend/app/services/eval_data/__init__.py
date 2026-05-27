"""Synapse golden evaluation dataset — 100 questions grounded in the actual codebase.

Every question, ground truth, and context fragment is derived directly from reading
the real implementation files, not from generic descriptions.

Categories (aligned with what the system actually does):
  - factoid         (30) — exact values, field names, constant names, thresholds
  - architecture    (25) — how subsystems are assembled and wired
  - agent_behavior  (20) — LangGraph nodes, routing logic, HITL, prompts
  - security_rbac   (10) — RBAC matrix, auth, token encryption
  - adversarial     (15) — trick questions, boundary conditions, what Synapse does NOT do

Every entry has:
  - question: the evaluation question
  - ground_truth: exact correct answer derived from source code
  - contexts: list of canonical context strings (the "documents" the RAG system should surface)
  - category: eval category string
  - difficulty: easy | medium | hard
  - source_files: which files the answer is grounded in

Usage:
    from app.services.eval_data.golden_dataset import GOLDEN_DATASET_V2
    entries = GOLDEN_DATASET_V2  # 100 entries, all grounded in real code
"""

from __future__ import annotations

from typing import Any

EvalEntry = dict[str, Any]


# ---------------------------------------------------------------------------
# Helper: canonical context strings (what the RAG system should retrieve)
# Each is a mini "document chunk" the retrieval system should find for the
# corresponding question. These double as expected retrieval contexts in RAGAS.
# ---------------------------------------------------------------------------

CTX = {
    # Config values
    "llm_model": (
        "The default AI model in Synapse is configured via the AI_MODEL setting. "
        "The default value is 'gpt-4.1-mini'. The LLM provider is set by LLM_PROVIDER "
        "which defaults to 'openai'. Multiple providers are supported: openai, groq, gemini, openrouter."
    ),
    "embedding": (
        "Embedding provider is configured via EMBEDDING_PROVIDER which defaults to 'gemini'. "
        "The embedding model defaults to 'text-embedding-004'. "
        "For OpenAI the model would be 'text-embedding-3-small'."
    ),
    "rag_chunking": (
        "RAG chunking is configured via RAG_CHUNK_SIZE (default 512) and RAG_CHUNK_OVERLAP "
        "(default 50). The chunking strategy is set by RAG_CHUNKING_STRATEGY which defaults "
        "to 'recursive'. Other strategies: markdown, fixed. "
        "RAG_TOP_K defaults to 10. RAG_DEFAULT_COLLECTION defaults to 'documents'."
    ),
    "reranker": (
        "The reranker is configured via RERANKER_PROVIDER defaulting to 'cross-encoder'. "
        "The reranker model defaults to 'BAAI/bge-reranker-v2-m3'. "
        "Cohere is the alternative provider, requiring COHERE_API_KEY. "
        "HF_TOKEN can be set for unthrottled HuggingFace model downloads."
    ),
    "auth_jwt": (
        "JWT authentication uses the HS256 algorithm. ACCESS_TOKEN_EXPIRE_MINUTES defaults to 30. "
        "REFRESH_TOKEN_EXPIRE_MINUTES defaults to 10080 (60 * 24 * 7 = 7 days). "
        "SECRET_KEY must be at least 32 characters. API keys use X-API-Key header. "
        "API_KEY_HEADER is set to 'X-API-Key'."
    ),
    "rate_limit": (
        "Rate limiting is configured via RATE_LIMIT_REQUESTS (default 100) and "
        "RATE_LIMIT_PERIOD (default 60 seconds). slowapi is used for rate limiting API endpoints."
    ),
    "staleness_formula": (
        "Staleness score is a weighted composite: age_score * 0.40 + contradiction_score * 0.30 "
        "+ freq_score * 0.15 + source_score * 0.10 + access_score * 0.05. "
        "age_score = min(1.0, log2(age_days + 1) / log2(731)). "
        "contradiction_score = 1.0 if has_contradiction else 0.0. "
        "STALE_THRESHOLD_DAYS = 180. Processing batch size is 100 documents/entities."
    ),
    "staleness_distribution": (
        "Staleness distribution buckets: fresh (score <= 0.3), aging (0.3 to 0.5), "
        "stale (0.5 to 0.75), critical (> 0.75). The StalenessAgent processes both "
        "UnifiedDocuments and GraphEntities. It emits STALENESS_FLAGGED webhook events "
        "for newly flagged resources."
    ),
    "supervisor_routing": (
        "SupervisorAgent uses ROUTING_PROMPT to classify intent into 5 categories: "
        "query, conflict, decision, consolidation, onboarding. CONFIDENCE_THRESHOLD = 0.6. "
        "Queries with confidence < 0.6 fall back to 'query' agent. "
        "RoutingDecision contains: category, confidence (0.0-1.0), reasoning. "
        "AgentName = Literal['query', 'conflict', 'decision', 'consolidation', 'onboarding']."
    ),
    "supervisor_langsmith": (
        "SupervisorAgent.LANGSMITH_PROJECTS maps each agent to a LangSmith project: "
        "query → 'synapse-query-agent', conflict → 'synapse-conflict-agent', "
        "decision → 'synapse-decision-agent', consolidation → 'synapse-consolidation-agent', "
        "onboarding → 'synapse-onboarding-agent'. Routing decisions are logged to analytics_events "
        "with event_type='supervisor.routing_decision' including query_preview, target_agent, confidence."
    ),
    "conflict_nodes": (
        "ConflictDetectionAgent LangGraph StateGraph has 7 nodes: extract_claims, "
        "find_similar_claims, detect_contradictions, score_severity, conflict_routing, "
        "create_conflict_records, send_alerts. The ClaimExtractor truncates content to 8000 chars. "
        "SimilarClaimFinder uses score_threshold=0.75 in Qdrant and returns up to 5 hits per claim. "
        "The claims Qdrant collection is named '{prefix}{org_id}_claims'."
    ),
    "conflict_severity": (
        "Conflict severity has 4 levels: low, medium, high, critical. "
        "SEVERITY_RULES: critical = contradicts an active decision OR affects security/compliance; "
        "high = contradicts a recent document (< 90 days) from a different source; "
        "medium = contradicts older content OR from same source (self-contradiction); "
        "low = semantic ambiguity. SeverityScorer.requires_human_review returns True for "
        "high and critical severity. interrupt() is used for HITL approval in LangGraph."
    ),
    "conflict_contradiction_types": (
        "ContradictionDetector recognizes 5 types from LLM: CONTRADICTION (cannot both be true), "
        "PARTIAL (conflict on some aspects), TEMPORAL (claim A was true when written but B reflects change), "
        "NO_CONFLICT (compatible or different things), INSUFFICIENT (not enough context). "
        "Only CONTRADICTION, PARTIAL, and TEMPORAL are stored as conflicts."
    ),
    "conflict_alerts": (
        "ConflictAlertService supports 4 alert channels: in-app notification (all severities), "
        "Slack Block Kit webhook (high and critical only), email (critical only), "
        "outbound webhook via WebhookDispatcher (all severities with detected conflicts). "
        "ConflictAgentState fields include: claims, similar_claims, contradictions, has_contradictions, "
        "highest_severity, requires_approval, approval_decision, conflict_ids, alert_sent."
    ),
    "consolidation_nodes": (
        "ConsolidationAgent LangGraph StateGraph has 7 nodes: fetch_unindexed_documents, "
        "batch_extract, resolve_entities, synthesize_entity_summaries, cross_reference, "
        "run_staleness_check, emit_events. ConsolidationState fields include: org_id, "
        "documents_to_process, current_batch, extracted_entities, extracted_relationships, "
        "resolved_entities, new_conflicts, staleness_updates, summary. "
        "ENTITY_SUMMARY_PROMPT synthesizes 2-3 sentence descriptions from entity name, type, and contexts."
    ),
    "decision_extractor": (
        "DecisionExtractorAgent uses ExtractedDecision Pydantic model with fields: title, description, "
        "rationale, alternatives (legacy), options (structured ExtractedDecisionOption), decided_by, "
        "related_entities, constraints, decision_type, decided_at, effective_at, confidence (default 0.85), tags. "
        "decision_type is a Literal of: architectural, process, strategy, technical, hiring, budget. "
        "Content is truncated to 6000 chars before LLM extraction."
    ),
    "decision_confidence": (
        "DecisionExtractorAgent adjusts confidence scores: base 0.85 from LLM. "
        "+0.05 if decided_by entity found in KG; +0.02 per linked related_entity (max +0.05); "
        "+0.02 if rationale is present; +0.03 if options/alternatives present. "
        "Max capped at 1.0. Deduplication checks last 50 decisions via LLM semantic matching. "
        "DecisionOption model has: title, description, pros, cons, is_chosen."
    ),
    "decision_webhook": (
        "DecisionExtractorAgent dispatches WebhookEventType.DECISION_CREATED after persisting "
        "each new decision. WebhookDispatcher is constructed with webhook_service. "
        "The webhook payload includes decision title, type, source_document_id, and org_id. "
        "Entity linking uses entity_repo to find matching GraphEntity by name (case-insensitive)."
    ),
    "webhook_dispatcher": (
        "WebhookDispatcher.MAX_FAILURES = 5, RESET_TIMEOUT_SECONDS = 300 (5 minutes). "
        "Circuit breaker state is stored in Redis key 'circuit:{url_md5_hash}' as JSON. "
        "WebhookEventType enum values: connector.sync.completed, connector.sync.failed, "
        "conflict.detected, conflict.resolved, decision.created, knowledge.graph.updated, "
        "staleness.flagged, search.performed. Delivery records are created as WebhookDelivery "
        "in DB before queuing Celery task deliver_webhook(delivery_id)."
    ),
    "hmac_signing": (
        "Webhook payloads are signed with HMAC-SHA256. The signature header is "
        "'X-Synapse-Signature: sha256={hmac_hex}'. The signing key is taken from "
        "webhook.secret or falls back to settings.SECRET_KEY. The Celery task is "
        "deliver_webhook and supports exponential retry with max_retries=5."
    ),
    "hybrid_search": (
        "HybridSearchService.search() performs 3-stage retrieval: Stage 1 retrieves candidates "
        "from Qdrant vector store (limit = top_k * 3). Stage 2 classifies intent via LLM using "
        "INTENT_CLASSIFICATION_PROMPT into: semantic (dense 0.8/bm25 0.2), keyword_lookup "
        "(dense 0.2/bm25 0.8), hybrid (dense 0.5/bm25 0.5), phrase_match (dense 0.4/bm25 0.6). "
        "Stage 3 reranks with reranker. Intent classification results are cached in Redis for 60 seconds."
    ),
    "multi_hop": (
        "MultiHopRetriever decomposes complex queries via LLM using DECOMPOSITION_PROMPT into "
        "2-3 sub-questions. Sub-questions are retrieved in parallel via asyncio.gather() using "
        "HybridSearchService. Results are merged and reranked via RRF against the original query "
        "(top 50 results passed to reranker). If only 1 sub-question is returned, falls back "
        "to direct HybridSearchService.search()."
    ),
    "synthesis_prompt": (
        "SYNTHESIS_PROMPT instructs the assistant to: 1. Begin with direct concise answer (1-2 sentences). "
        "2. Follow with supporting details. 3. Include citation [Source: Document Title] for every claim. "
        "4. If context contradicts itself, say so explicitly and add 'The documents contain conflicting "
        "information about this topic.' 5. If insufficient context: 'I don't have enough information.' "
        "6. Include relevant entity references from KG. Context uses documents[:8] and graph_entities[:5]."
    ),
    "rbac_matrix": (
        "RBAC PERMISSION_MATRIX key entries: viewer can read organization, analytics, decisions, "
        "conflicts, staleness_review, knowledge_graph, onboarding. member can additionally create/update "
        "decisions, create/update knowledge_graph, generate/update onboarding, read connectors. "
        "admin can create/update/delete connectors, trigger_sync, resolve conflicts, approve HITL, "
        "merge knowledge_graph, delete decisions, read/create eval. owner has all including delete "
        "organization and archive organization. connector.read requires minimum role of member."
    ),
    "rbac_eval": (
        "Eval resource permissions: (eval, read) requires admin or owner role. "
        "(eval, create) requires admin or owner role. Viewers and members cannot access eval endpoints. "
        "require_permission() raises HTTPException 403 if user lacks permission. "
        "get_user_org_role() queries OrganizationMember to determine the user's role in the org."
    ),
    "token_encryption": (
        "TokenEncryptionService uses Fernet (AES-128-CBC) for token encryption. "
        "TOKEN_ENCRYPTION_KEY is the Fernet key stored in settings. If empty in production, "
        "an error is logged and an ephemeral key is generated (lost on restart). "
        "In non-production environments, a warning is logged. The fernet_key computed_field "
        "validates the key or generates a temporary one. Key must be a valid 32-byte base64 Fernet key."
    ),
    "onboarding_agent": (
        "OnboardingAgent.generate_path() runs 4 steps: Step 1: LLM identifies 3-5 critical knowledge "
        "domains for the role. Step 2: Query KG for entities in those domains. Step 3: LLM generates "
        "OnboardingStep objects with title, query, expected_outcomes, relevant_entities, estimated_minutes. "
        "Step 4: Surface relevant documents via RetrievalService for each step. "
        "OnboardingStep.estimated_minutes defaults to 30. get_retrieval_service_instance() decouples "
        "retrieval from FastAPI Request for background worker compatibility."
    ),
    "onboarding_models": (
        "OnboardingPath model: role, steps, total_estimated_minutes, knowledge_domains. "
        "OnboardingStep model: title, query, expected_outcomes, relevant_entities, estimated_minutes "
        "(default 30), order (starts at 1), surfaced_documents. "
        "SurfacedDocument model: document_id, title, excerpt, source_type."
    ),
    "connectors": (
        "Supported connector types via ConnectorType enum: google_drive, notion, slack, github, "
        "confluence, jira, custom. Each connector has: name, connector_type, organization_id, "
        "is_connected, last_sync_at, sync_frequency_hours, access_token, refresh_token, "
        "token_expires_at, webhook_url. ConnectorRun tracks sync execution with status and error details."
    ),
    "analytics_dashboard": (
        "Analytics dashboard metrics include: popular_queries (top 10, 30 days), zero_result_queries, "
        "avg_response_time_ms (p50/p95/p99), knowledge_coverage (entities with >=3 source docs ratio), "
        "connector_health (success_rate, last_sync_at per type, 7 days), conflict_resolution_rate "
        "(resolved/(resolved+open) 30 days), staleness_distribution (fresh/aging/stale/critical counts), "
        "entity_growth (weekly counts, 8 weeks), decision_velocity (weekly counts, 8 weeks)."
    ),
    "search_query_log": (
        "SearchQueryLog records: organization_id, user_id, query_text, result_count, response_time_ms, "
        "has_answer, created_at. Analytics events are stored in AnalyticsEvent table with event_type, "
        "actor_user_id, properties JSON. Knowledge gap detection uses zero-result queries clustered by "
        "bag-of-words cosine similarity. QueryAnalyticsService.log_query() logs knowledge_gap events "
        "when has_answer=False."
    ),
    "celery_beat": (
        "Celery beat schedule includes: refresh_expiring_tokens (every 30 minutes) and "
        "cleanup_failed_deliveries (daily at 3am). Celery uses Redis as broker and result backend. "
        "CELERY_BROKER_URL and CELERY_RESULT_BACKEND both default to 'redis://localhost:6379/0'. "
        "deliver_webhook Celery task handles exponential retry: delays [1, 5, 25, 125, 625] seconds."
    ),
    "langgraph_framework": (
        "All Synapse agents use LangGraph StateGraph. The framework is set via AI_FRAMEWORK = 'langgraph'. "
        "LangGraph interrupt() is used for HITL approval in ConflictDetectionAgent. "
        "LangSmith tracing uses LANGCHAIN_TRACING_V2=True, LANGCHAIN_API_KEY, LANGCHAIN_PROJECT='synapse', "
        "LANGCHAIN_ENDPOINT='https://api.smith.langchain.com'."
    ),
    "entity_resolver": (
        "EntityResolver uses fuzzy pre-filter with rapidfuzz Levenshtein distance (threshold < 3) for "
        "fast exact-match bypass. CrossEncoderService uses 'cross-encoder/ms-marco-MiniLM-L-6-v2' model "
        "with lazy loading (loaded on first predict() call). Entity type consistency check prevents "
        "merging 'person' with 'team' even on exact name match. CrossEncoderService.with_sentence_transformers() "
        "classmethod wires the real cross-encoder."
    ),
    "parent_child_chunking": (
        "ParentChildChunker creates hierarchical chunks: PARENT_SIZE=2048 chars, CHILD_SIZE=256 chars, "
        "OVERLAP=32 chars. Each child chunk references its parent via parent_id. "
        "ParentChildChunk fields: parent_id, child_id, parent_content, child_content, chunk_num, "
        "parent_chunk_num, metadata. retrieve_with_parent_context() fetches child chunks then "
        "expands to parent chunks for generation context. prepend_document_context() prepends title, "
        "author, date, summary to chunks before embedding."
    ),
    "eval_thresholds": (
        "Eval service THRESHOLDS: faithfulness >= 0.90, answer_relevancy >= 0.85, "
        "context_precision >= 0.80, context_recall >= 0.85. REGRESSION_DELTA = -0.05 "
        "(minimum allowed drop before flagging regression). EvaluationRun DB model fields: "
        "organization_id, run_name, eval_type, agent_version, model_name, dataset_size, "
        "metrics, triggered_by (manual|ci_cd|scheduled), commit_hash, created_at."
    ),
    "cors_config": (
        "CORS_ORIGINS defaults to ['http://localhost:3000', 'http://localhost:8080']. "
        "CORS_ALLOW_CREDENTIALS = True. CORS_ALLOW_METHODS = ['*']. CORS_ALLOW_HEADERS = ['*']. "
        "Wildcard '*' in CORS_ORIGINS raises ValueError in production. "
        "S3_BUCKET defaults to 'synapse', S3_REGION defaults to 'us-east-1'."
    ),
    "db_pattern": (
        "SQLAlchemy 2.0 async with asyncpg is used throughout. All DB calls use await with AsyncSession. "
        "Repositories use db.flush() and never db.commit() — commits happen automatically via "
        "get_db_session dependency. Routes never call the database directly (Repository-Service-Route pattern). "
        "DB_POOL_SIZE=5, DB_MAX_OVERFLOW=10, DB_POOL_TIMEOUT=30."
    ),
    "prometheus": (
        "Prometheus metrics endpoint path is PROMETHEUS_METRICS_PATH = '/metrics'. "
        "PROMETHEUS_INCLUDE_IN_SCHEMA = False. Logfire is configured via LOGFIRE_TOKEN and "
        "LOGFIRE_SERVICE_NAME = 'synapse'. LOGFIRE_ENVIRONMENT defaults to 'development'. "
        "Sentry error tracking uses SENTRY_DSN. The Prometheus endpoint returns text/plain format."
    ),
    "no_mysql": (
        "Synapse uses PostgreSQL with asyncpg exclusively. The database URL is built as "
        "'postgresql+asyncpg://...' for async and 'postgresql://...' for Alembic sync migrations. "
        "PG_UUID column type is used for all UUID primary keys. PostgreSQL-specific features "
        "like JSON operators, array columns, and full-text search are used throughout."
    ),
    "no_graphql": (
        "Synapse provides a REST API built with FastAPI. There is no GraphQL endpoint. "
        "API versioning uses /api/v1 prefix (API_V1_STR = '/api/v1'). "
        "All routes follow the Repository-Service-Route pattern with Pydantic schemas for validation."
    ),
    "structlog": (
        "StructlogMiddleware binds request_id (UUID), method, path, client_ip to structlog context. "
        "Logs request start and request end with status_code and duration_ms. "
        "bind_org_context() binds org_id and user_id to structlog contextvars. "
        "JSON output in production, pretty console in development. PII redaction processor is applied."
    ),
    "cross_encoder_details": (
        "CrossEncoderService.is_available() returns True if sentence-transformers is installed. "
        "predict() runs model.predict() in asyncio thread pool (CPU-bound operation). "
        "fuzzy_is_same() uses rapidfuzz.distance.Levenshtein.distance with threshold < 3. "
        "The cross-encoder model is loaded lazily on first predict() call, not at import time."
    ),
    "decision_types": (
        "ExtractedDecision.decision_type is a Literal with 6 values: architectural, process, "
        "strategy, technical, hiring, budget. Default is 'technical'. Decision model in DB has "
        "status field (active by default). decided_at defaults to date.today() if not extracted. "
        "DecisionExtractorAgent checks last 50 decisions for deduplication."
    ),
    "search_modes": (
        "SearchRequest supports SearchMode enum with at least MULTI_HOP and HYBRID values. "
        "MULTI_HOP uses MultiHopRetriever for query decomposition. "
        "HYBRID uses HybridSearchService for intent-weighted retrieval. "
        "Default falls back to direct RetrievalService.retrieve() with limit=8. "
        "SSE streaming is supported via EventSourceResponse and yields token/citations/done events."
    ),
    "conflict_claim_collection": (
        "SimilarClaimFinder searches a Qdrant collection named '{collection_prefix}{org_id}_claims'. "
        "The default collection_prefix is 'org_'. Document collections follow the pattern "
        "'org_{org_id}_documents'. Each claim embedding is computed from '{subject}: {predicate}' text."
    ),
    "no_mobile": (
        "Synapse has a Next.js 15 web frontend only. There is no React Native or mobile application. "
        "The frontend runs at localhost:3000 by default (in CORS_ORIGINS). "
        "TIMEZONE setting defaults to 'UTC' (IANA timezone format). "
        "MAX_UPLOAD_SIZE_MB defaults to 50 MB. MODELS_CACHE_DIR defaults to './models_cache'."
    ),
    "eval_cicd": (
        "EvaluationRun.triggered_by can be 'manual', 'ci_cd', or 'scheduled'. "
        "commit_hash field captures Git SHA for regression tracking. "
        "GIT_COMMIT_SHA and GITHUB_SHA env vars are auto-detected. "
        "REGRESSION_DELTA = -0.05 flags any metric that drops more than 5% from the previous run. "
        "EvalReport.failed_metrics() returns list of metric names that failed thresholds. "
        "Exit code 1 is returned by the CI script when passed=False."
    ),
    "consolidation_staleness": (
        "ConsolidationAgent computes staleness using the same formula as StalenessAgent: "
        "age_score*0.40 + contradiction_score*0.30 + freq_score*0.15 + source_score*0.10 + access_score*0.05. "
        "_ResolvableWrapper adapts ExtractedEntity to ResolvableEntity protocol for the EntityResolver. "
        "ConsolidationState.documents_to_process contains UUIDs of unindexed UnifiedDocuments."
    ),
}


# ---------------------------------------------------------------------------
# GOLDEN DATASET V2 — 100 questions, all grounded in real code
# ---------------------------------------------------------------------------

GOLDEN_DATASET_V2: list[EvalEntry] = [

    # ===========================================================
    # FACTOID — 30 questions (exact values from config/models)
    # ===========================================================

    {
        "id": "F01",
        "question": "What is the default AI model used by Synapse?",
        "ground_truth": "gpt-4.1-mini (set via the AI_MODEL setting, with LLM_PROVIDER defaulting to 'openai').",
        "contexts": [CTX["llm_model"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "F02",
        "question": "What embedding provider and model does Synapse use by default?",
        "ground_truth": "EMBEDDING_PROVIDER defaults to 'gemini' with EMBEDDING_MODEL 'text-embedding-004'. "
                        "For OpenAI the equivalent would be 'text-embedding-3-small'.",
        "contexts": [CTX["embedding"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "F03",
        "question": "What are the default RAG chunk size and chunk overlap settings?",
        "ground_truth": "RAG_CHUNK_SIZE defaults to 512 and RAG_CHUNK_OVERLAP defaults to 50. "
                        "The default chunking strategy is 'recursive'.",
        "contexts": [CTX["rag_chunking"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "F04",
        "question": "What is the default reranker provider and model in Synapse?",
        "ground_truth": "RERANKER_PROVIDER defaults to 'cross-encoder' with model 'BAAI/bge-reranker-v2-m3'. "
                        "Cohere is the alternative provider.",
        "contexts": [CTX["reranker"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "F05",
        "question": "How long do JWT access tokens and refresh tokens last in Synapse?",
        "ground_truth": "ACCESS_TOKEN_EXPIRE_MINUTES = 30 (30 minutes). "
                        "REFRESH_TOKEN_EXPIRE_MINUTES = 10080 (60 * 24 * 7 = 7 days). "
                        "The JWT algorithm is HS256.",
        "contexts": [CTX["auth_jwt"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "F06",
        "question": "What header does Synapse use for API key authentication?",
        "ground_truth": "API_KEY_HEADER = 'X-API-Key'. The default API_KEY value is 'change-me-in-production'.",
        "contexts": [CTX["auth_jwt"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "F07",
        "question": "What are the default rate limiting settings for the Synapse API?",
        "ground_truth": "RATE_LIMIT_REQUESTS = 100 requests per RATE_LIMIT_PERIOD = 60 seconds. slowapi implements the rate limiting.",
        "contexts": [CTX["rate_limit"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "F08",
        "question": "What is STALE_THRESHOLD_DAYS in the staleness agent?",
        "ground_truth": "STALE_THRESHOLD_DAYS = 180 days. This is the default threshold after which a document "
                        "or entity is considered stale and added to the review queue.",
        "contexts": [CTX["staleness_formula"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/services/agents/staleness.py"],
    },
    {
        "id": "F09",
        "question": "What batch size does StalenessAgent use when processing documents?",
        "ground_truth": "StalenessAgent processes documents and entities in batches of 100 (limit=100) using "
                        "paginated database queries with OFFSET/LIMIT.",
        "contexts": [CTX["staleness_formula"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/agents/staleness.py"],
    },
    {
        "id": "F10",
        "question": "What is the confidence threshold for the SupervisorAgent's routing fallback?",
        "ground_truth": "CONFIDENCE_THRESHOLD = 0.6. Queries classified with confidence below 0.6 are "
                        "overridden and routed to the 'query' agent regardless of the initial classification.",
        "contexts": [CTX["supervisor_routing"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/services/agents/supervisor.py"],
    },
    {
        "id": "F11",
        "question": "What Qdrant score threshold does SimilarClaimFinder use?",
        "ground_truth": "SimilarClaimFinder uses score_threshold=0.75 when searching Qdrant for similar claims, "
                        "and retrieves up to limit=5 results per claim.",
        "contexts": [CTX["conflict_nodes"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "F12",
        "question": "How many characters does ClaimExtractor truncate document content to?",
        "ground_truth": "ClaimExtractor truncates document content to 8000 characters before sending "
                        "to the LLM via CLAIM_EXTRACTION_PROMPT.",
        "contexts": [CTX["conflict_nodes"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "F13",
        "question": "What is the default confidence value for ExtractedDecision?",
        "ground_truth": "ExtractedDecision.confidence defaults to 0.85 (ge=0.0, le=1.0). "
                        "DecisionExtractorAgent truncates content to 6000 chars before LLM extraction.",
        "contexts": [CTX["decision_extractor"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/agents/decision_extractor.py"],
    },
    {
        "id": "F14",
        "question": "How many recent decisions does DecisionExtractorAgent check for deduplication?",
        "ground_truth": "DecisionExtractorAgent checks the last 50 decisions (ordered by created_at desc, limit=50) "
                        "for deduplication via LLM semantic matching before persisting a new decision.",
        "contexts": [CTX["decision_confidence"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/agents/decision_extractor.py"],
    },
    {
        "id": "F15",
        "question": "What are the WebhookDispatcher circuit breaker settings?",
        "ground_truth": "MAX_FAILURES = 5 consecutive failures open the circuit. "
                        "RESET_TIMEOUT_SECONDS = 300 (5 minutes) before half-open state. "
                        "Circuit state stored in Redis key 'circuit:{url_md5_hash}' as JSON.",
        "contexts": [CTX["webhook_dispatcher"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/webhook_dispatcher.py"],
    },
    {
        "id": "F16",
        "question": "What are all the WebhookEventType values in Synapse?",
        "ground_truth": "connector.sync.completed, connector.sync.failed, conflict.detected, "
                        "conflict.resolved, decision.created, knowledge.graph.updated, "
                        "staleness.flagged, search.performed.",
        "contexts": [CTX["webhook_dispatcher"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/webhook_dispatcher.py"],
    },
    {
        "id": "F17",
        "question": "What HMAC algorithm does Synapse use to sign webhook payloads?",
        "ground_truth": "HMAC-SHA256. The signature is set in header 'X-Synapse-Signature: sha256={hmac_hex}'. "
                        "The key is webhook.secret or falls back to settings.SECRET_KEY.",
        "contexts": [CTX["hmac_signing"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/worker/tasks/webhook_tasks.py"],
    },
    {
        "id": "F18",
        "question": "What are the 6 decision_type values supported by DecisionExtractorAgent?",
        "ground_truth": "architectural, process, strategy, technical, hiring, budget. "
                        "The default is 'technical'.",
        "contexts": [CTX["decision_types"], CTX["decision_extractor"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/agents/decision_extractor.py"],
    },
    {
        "id": "F19",
        "question": "What are the 4 staleness distribution buckets and their score ranges?",
        "ground_truth": "fresh (score <= 0.3), aging (0.3 to 0.5), stale (0.5 to 0.75), critical (> 0.75).",
        "contexts": [CTX["staleness_distribution"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/services/analytics_service.py"],
    },
    {
        "id": "F20",
        "question": "What is the default OnboardingStep.estimated_minutes?",
        "ground_truth": "OnboardingStep.estimated_minutes defaults to 30 minutes.",
        "contexts": [CTX["onboarding_models"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/services/agents/onboarding.py"],
    },
    {
        "id": "F21",
        "question": "What is the Celery exponential retry schedule for deliver_webhook?",
        "ground_truth": "deliver_webhook retries with delays of [1, 5, 25, 125, 625] seconds "
                        "(powers of 5) with max_retries=5.",
        "contexts": [CTX["celery_beat"], CTX["hmac_signing"]],
        "category": "factoid",
        "difficulty": "hard",
        "source_files": ["app/worker/tasks/webhook_tasks.py"],
    },
    {
        "id": "F22",
        "question": "What Celery beat tasks run on a schedule in Synapse?",
        "ground_truth": "refresh_expiring_tokens runs every 30 minutes. "
                        "cleanup_failed_deliveries runs daily at 3am.",
        "contexts": [CTX["celery_beat"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/worker/celery_app.py"],
    },
    {
        "id": "F23",
        "question": "What LangSmith project name is assigned to the conflict detection agent?",
        "ground_truth": "'synapse-conflict-agent'. LANGSMITH_PROJECTS maps: query→synapse-query-agent, "
                        "conflict→synapse-conflict-agent, decision→synapse-decision-agent, "
                        "consolidation→synapse-consolidation-agent, onboarding→synapse-onboarding-agent.",
        "contexts": [CTX["supervisor_langsmith"]],
        "category": "factoid",
        "difficulty": "hard",
        "source_files": ["app/services/agents/supervisor.py"],
    },
    {
        "id": "F24",
        "question": "What are the sizes for ParentChildChunker parent and child chunks?",
        "ground_truth": "PARENT_SIZE = 2048 chars, CHILD_SIZE = 256 chars, OVERLAP = 32 chars.",
        "contexts": [CTX["parent_child_chunking"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/rag/documents.py"],
    },
    {
        "id": "F25",
        "question": "What are the eval service metric thresholds for CI/CD pass/fail?",
        "ground_truth": "faithfulness >= 0.90, answer_relevancy >= 0.85, "
                        "context_precision >= 0.80, context_recall >= 0.85.",
        "contexts": [CTX["eval_thresholds"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/services/eval_service.py"],
    },
    {
        "id": "F26",
        "question": "What is the minimum regression delta before EvalService flags a regression?",
        "ground_truth": "REGRESSION_DELTA = -0.05. Any metric that drops more than 5 percentage points "
                        "from the previous run is flagged as a regression.",
        "contexts": [CTX["eval_cicd"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/eval_service.py"],
    },
    {
        "id": "F27",
        "question": "What PostgreSQL connection pool settings does Synapse use?",
        "ground_truth": "DB_POOL_SIZE = 5, DB_MAX_OVERFLOW = 10, DB_POOL_TIMEOUT = 30 seconds.",
        "contexts": [CTX["db_pattern"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "F28",
        "question": "What are the supported connector types in Synapse?",
        "ground_truth": "ConnectorType enum values: google_drive, notion, slack, github, "
                        "confluence, jira, custom.",
        "contexts": [CTX["connectors"]],
        "category": "factoid",
        "difficulty": "easy",
        "source_files": ["app/db/models/connector.py"],
    },
    {
        "id": "F29",
        "question": "What analytics dashboard time windows are used for different metrics?",
        "ground_truth": "popular_queries, zero_result_queries, avg_response_time_ms, conflict_resolution_rate: "
                        "30-day window. connector_health: 7-day window. entity_growth and decision_velocity: "
                        "last 8 weeks.",
        "contexts": [CTX["analytics_dashboard"]],
        "category": "factoid",
        "difficulty": "hard",
        "source_files": ["app/services/analytics_service.py"],
    },
    {
        "id": "F30",
        "question": "What is the cross-encoder model used by CrossEncoderService?",
        "ground_truth": "'cross-encoder/ms-marco-MiniLM-L-6-v2'. The model is loaded lazily on first "
                        "predict() call and runs in an asyncio thread pool since it is CPU-bound.",
        "contexts": [CTX["cross_encoder_details"]],
        "category": "factoid",
        "difficulty": "medium",
        "source_files": ["app/services/knowledge_graph/cross_encoder.py"],
    },


    # ===========================================================
    # ARCHITECTURE — 25 questions
    # ===========================================================

    {
        "id": "A01",
        "question": "Explain the 3-stage hybrid search pipeline with exact stage details.",
        "ground_truth": "Stage 1: Retrieve candidates from Qdrant with limit = top_k * 3 using "
                        "dense+sparse vectors. Stage 2: Classify intent via LLM (INTENT_CLASSIFICATION_PROMPT) "
                        "into semantic/keyword_lookup/hybrid/phrase_match with corresponding dense/bm25 weights; "
                        "intent cache stored in Redis for 60 seconds. "
                        "Stage 3: Rerank top results using the configured reranker (cross-encoder or Cohere).",
        "contexts": [CTX["hybrid_search"]],
        "category": "architecture",
        "difficulty": "medium",
        "source_files": ["app/services/query_reasoning.py"],
    },
    {
        "id": "A02",
        "question": "How does MultiHopRetriever work and when does it fall back to direct search?",
        "ground_truth": "MultiHopRetriever decomposes the query via LLM (DECOMPOSITION_PROMPT) into "
                        "2-3 sub-questions. Sub-questions are retrieved in parallel with asyncio.gather(). "
                        "All results are merged and the top 50 are reranked against the original query via RRF. "
                        "If LLM produces only 1 sub-question, falls back to direct HybridSearchService.search().",
        "contexts": [CTX["multi_hop"]],
        "category": "architecture",
        "difficulty": "medium",
        "source_files": ["app/services/query_reasoning.py"],
    },
    {
        "id": "A03",
        "question": "Describe the SYNTHESIS_PROMPT rules for answer generation.",
        "ground_truth": "5 rules: 1. Begin with direct concise answer (1-2 sentences). "
                        "2. Follow with supporting details. "
                        "3. Every factual claim must cite [Source: Document Title]. "
                        "4. If context contradicts itself, say so and add the specific conflict message. "
                        "5. If insufficient context: 'I don't have enough information to answer this completely.' "
                        "Additionally: include KG entity references when available. "
                        "Context uses documents[:8] and graph_entities[:5].",
        "contexts": [CTX["synthesis_prompt"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/query_reasoning.py"],
    },
    {
        "id": "A04",
        "question": "What is the Repository-Service-Route pattern and why does it matter?",
        "ground_truth": "Routes validate input via Pydantic schemas and call services. "
                        "Services contain business logic and orchestrate repositories. "
                        "Repositories handle pure data access, always using db.flush() and never db.commit(). "
                        "Auto-commit happens via the get_db_session dependency. "
                        "This prevents routes from accessing the DB directly and keeps separation of concerns.",
        "contexts": [CTX["db_pattern"]],
        "category": "architecture",
        "difficulty": "medium",
        "source_files": ["app/db/session.py", "app/repositories/"],
    },
    {
        "id": "A05",
        "question": "Describe the 7 LangGraph nodes in ConsolidationAgent in order.",
        "ground_truth": "1. fetch_unindexed_documents — finds UnifiedDocuments not yet processed. "
                        "2. batch_extract — runs EntityExtractor on each document. "
                        "3. resolve_entities — resolves new entities against existing KG via EntityResolver. "
                        "4. synthesize_entity_summaries — generates 2-3 sentence descriptions via LLM. "
                        "5. cross_reference — finds relationships between resolved entities. "
                        "6. run_staleness_check — computes staleness scores and updates StalenessReview records. "
                        "7. emit_events — dispatches webhook events and analytics logs.",
        "contexts": [CTX["consolidation_nodes"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/agents/consolidation.py"],
    },
    {
        "id": "A06",
        "question": "What is _ResolvableWrapper and why does ConsolidationAgent need it?",
        "ground_truth": "_ResolvableWrapper adapts ExtractedEntity to the ResolvableEntity protocol "
                        "required by EntityResolver. It exposes the same interface (name, entity_type, "
                        "description, properties) without requiring ExtractedEntity to directly implement "
                        "the protocol — enabling protocol-based dependency injection without inheritance.",
        "contexts": [CTX["consolidation_staleness"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/agents/consolidation.py"],
    },
    {
        "id": "A07",
        "question": "How does the DecisionExtractorAgent adjust confidence scores?",
        "ground_truth": "Base confidence from LLM: 0.85. Adjustments: +0.05 if decided_by entity found in KG; "
                        "+0.02 per linked related_entity (capped at +0.05 for 2+ entities); "
                        "+0.02 if rationale field is present; +0.03 if options or alternatives present. "
                        "Final score is clamped to [0.0, 1.0].",
        "contexts": [CTX["decision_confidence"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/agents/decision_extractor.py"],
    },
    {
        "id": "A08",
        "question": "What is the staleness composite scoring formula with all weights?",
        "ground_truth": "staleness = age_score*0.40 + contradiction_score*0.30 + freq_score*0.15 "
                        "+ source_score*0.10 + access_score*0.05. "
                        "age_score = min(1.0, log2(age_days+1) / log2(731)). "
                        "contradiction_score = 1.0 if open conflict exists, else 0.0. "
                        "freq_score = min(1.0, age_days/(update_freq_days*3)) or 0.5 if source inactive. "
                        "source_score = 0.5 if source inactive, else 0.0. "
                        "access_score = 1.0 - min(1.0, access_30d/100)*(1-min(1.0, age_days/365)).",
        "contexts": [CTX["staleness_formula"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/agents/staleness.py"],
    },
    {
        "id": "A09",
        "question": "How does ConflictDetectionAgent use LangGraph interrupt() for HITL?",
        "ground_truth": "The conflict_routing node calls interrupt() for high and critical severity "
                        "contradictions (SeverityScorer.requires_human_review returns True). "
                        "interrupt() pauses the graph and sends a JSON payload containing type='conflict_approval', "
                        "contradictions list, severity, and the question 'Approve creating conflict records '
                        'and sending alerts?'. The graph resumes based on the human's boolean approval decision.",
        "contexts": [CTX["conflict_severity"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "A10",
        "question": "What alert channels does ConflictAlertService use and when?",
        "ground_truth": "In-app notification: all severities with conflicts. "
                        "Slack Block Kit webhook: high and critical severity only (fetches URL per org). "
                        "Email: critical severity only. "
                        "Outbound webhook via WebhookDispatcher: all severities with detected conflicts. "
                        "Returns True if at least one channel succeeded.",
        "contexts": [CTX["conflict_alerts"]],
        "category": "architecture",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "A11",
        "question": "How does SupervisorAgent.dispatch() log routing decisions?",
        "ground_truth": "SupervisorAgent.dispatch() calls analytics_repo.create_event() with "
                        "event_type='supervisor.routing_decision' and properties containing: "
                        "query_preview (first 100 chars), target_agent, confidence, reasoning, and langsmith_project. "
                        "This requires both analytics_repo and db to be set in the constructor.",
        "contexts": [CTX["supervisor_langsmith"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/agents/supervisor.py"],
    },
    {
        "id": "A12",
        "question": "Describe the OnboardingAgent.generate_path() 4-step process.",
        "ground_truth": "Step 1: LLM identifies 3-5 critical knowledge domains for the role using a prompt. "
                        "Step 2: Query KG entities for those domains. "
                        "Step 3: LLM generates OnboardingStep objects with title, query, expected_outcomes, "
                        "relevant_entities, and estimated_minutes. "
                        "Step 4: Surface relevant documents via RetrievalService for each step. "
                        "Returns OnboardingPath with role, steps, total_estimated_minutes, knowledge_domains.",
        "contexts": [CTX["onboarding_agent"]],
        "category": "architecture",
        "difficulty": "medium",
        "source_files": ["app/services/agents/onboarding.py"],
    },
    {
        "id": "A13",
        "question": "Why does OnboardingAgent use get_retrieval_service_instance() instead of FastAPI DI?",
        "ground_truth": "get_retrieval_service_instance() directly instantiates EmbeddingService, "
                        "QdrantVectorStore, RerankService, and RetrievalService from settings. "
                        "This decouples the service from FastAPI's Request/lifespan objects, enabling use "
                        "in background Celery workers and unit tests where FastAPI context is unavailable.",
        "contexts": [CTX["onboarding_agent"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/agents/onboarding.py"],
    },
    {
        "id": "A14",
        "question": "How does WebhookDispatcher implement the circuit breaker pattern?",
        "ground_truth": "Circuit state is stored in Redis key 'circuit:{url_md5_hash}' as JSON "
                        "{failures: int, opened_at: float|null}. If opened_at is set and "
                        "time elapsed < RESET_TIMEOUT_SECONDS (300s), delivery is skipped. "
                        "After 5 consecutive failures, opened_at is set (circuit opens). "
                        "On success, the failures counter is reset. After timeout, half-open state allows one attempt.",
        "contexts": [CTX["webhook_dispatcher"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/webhook_dispatcher.py"],
    },
    {
        "id": "A15",
        "question": "Describe the parent-child chunking strategy and how retrieval uses it.",
        "ground_truth": "ParentChildChunker creates 2048-char parent chunks with 256-char child chunks "
                        "and 32-char overlap. Each child stores a parent_id reference. "
                        "retrieve_with_parent_context() retrieves child chunks from Qdrant "
                        "(fine-grained for precision), then fetches their parent chunks "
                        "(for richer generation context). prepend_document_context() adds title/author/date/summary "
                        "before embedding to improve retrieval of context-ambiguous chunks.",
        "contexts": [CTX["parent_child_chunking"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/rag/documents.py"],
    },
    {
        "id": "A16",
        "question": "What is the knowledge_coverage metric and how is it computed?",
        "ground_truth": "knowledge_coverage is the ratio of entities with 3 or more source documents "
                        "to the total number of entities in the organization: "
                        "(entities with >=3 source_docs) / (total entities). "
                        "It measures how well-documented the knowledge graph is.",
        "contexts": [CTX["analytics_dashboard"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/analytics_service.py"],
    },
    {
        "id": "A17",
        "question": "How does EntityResolver prevent merging person entities with team entities?",
        "ground_truth": "EntityResolver has an entity type consistency check that never merges "
                        "a 'person' entity with a 'team' entity even if their names match exactly. "
                        "The fuzzy pre-filter (rapidfuzz Levenshtein distance < 3) is also "
                        "conditioned on same entity_type, so cross-type merges are blocked at the first stage.",
        "contexts": [CTX["entity_resolver"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/knowledge_graph/resolver.py"],
    },
    {
        "id": "A18",
        "question": "How does Synapse's structured logging middleware work?",
        "ground_truth": "StructlogMiddleware generates a UUID request_id for each request and binds "
                        "request_id, method, path, client_ip to structlog contextvars. "
                        "It logs request start, then logs request end with status_code and duration_ms. "
                        "Context is cleared after the response. bind_org_context() can additionally bind "
                        "org_id and user_id. JSON output in production, pretty in development. PII redaction applied.",
        "contexts": [CTX["structlog"]],
        "category": "architecture",
        "difficulty": "medium",
        "source_files": ["app/core/logging_config.py"],
    },
    {
        "id": "A19",
        "question": "What is the Qdrant collection naming convention for documents and claims?",
        "ground_truth": "Document collections: 'org_{org_id}_documents'. "
                        "Claim collections: 'org_{org_id}_claims' (with SimilarClaimFinder's default prefix 'org_'). "
                        "HybridSearchService also constructs the collection as f'org_{org_id}_documents'.",
        "contexts": [CTX["conflict_claim_collection"], CTX["hybrid_search"]],
        "category": "architecture",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py", "app/services/query_reasoning.py"],
    },
    {
        "id": "A20",
        "question": "How does the EvalService persist results to the database?",
        "ground_truth": "EvalService calls evaluation_repo.create_run() to create an EvaluationRun record, "
                        "then calls evaluation_repo.create_result() for each per-question result. "
                        "It loads the previous run via evaluation_repo.get_latest_run() before creating "
                        "the new run (to avoid self-comparison in regression detection). "
                        "EvaluationResult stores question, ground_truth, generated_answer, contexts, "
                        "per-question metrics (with category), passed flag, latency_ms, and token_count.",
        "contexts": [CTX["eval_thresholds"], CTX["eval_cicd"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/eval_service.py", "app/repositories/evaluation_repo.py"],
    },
    {
        "id": "A21",
        "question": "What intent weights does HybridSearchService use for 'keyword_lookup' queries?",
        "ground_truth": "keyword_lookup: dense=0.2, bm25=0.8. This heavily favors BM25 sparse retrieval "
                        "for exact term matches. semantic: dense=0.8, bm25=0.2. "
                        "hybrid: dense=0.5, bm25=0.5. phrase_match: dense=0.4, bm25=0.6.",
        "contexts": [CTX["hybrid_search"]],
        "category": "architecture",
        "difficulty": "medium",
        "source_files": ["app/services/query_reasoning.py"],
    },
    {
        "id": "A22",
        "question": "What fields does ConflictAgentState contain?",
        "ground_truth": "messages (accumulated for traceability), new_document_id, new_document_content, "
                        "organization_id, claims, similar_claims, contradictions, has_contradictions, "
                        "highest_severity, requires_approval, approval_decision, conflict_ids, alert_sent.",
        "contexts": [CTX["conflict_alerts"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "A23",
        "question": "What fields does ConsolidationState contain?",
        "ground_truth": "org_id, documents_to_process (list[UUID]), current_batch (int), "
                        "extracted_entities (list[tuple[ExtractedEntity, UUID]]), "
                        "extracted_relationships (list[tuple[ExtractedRelationship, UUID]]), "
                        "resolved_entities (list[dict]), new_conflicts (list[UUID]), "
                        "staleness_updates (list[dict]), summary (dict).",
        "contexts": [CTX["consolidation_nodes"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/agents/consolidation.py"],
    },
    {
        "id": "A24",
        "question": "How does QueryAnalyticsService detect knowledge gaps?",
        "ground_truth": "QueryAnalyticsService.log_query() checks if has_answer=False (i.e., citations is empty). "
                        "When no answer is found, it creates an AnalyticsEvent with event_type='knowledge_gap' "
                        "and properties={'query': query_text}. The AnalyticsService uses zero-result queries "
                        "from SearchQueryLog (result_count=0) and groups them by bag-of-words cosine similarity "
                        "to surface knowledge gap topics.",
        "contexts": [CTX["search_query_log"]],
        "category": "architecture",
        "difficulty": "hard",
        "source_files": ["app/services/query_reasoning.py", "app/services/analytics_service.py"],
    },
    {
        "id": "A25",
        "question": "What are the 5 routing categories the SupervisorAgent can classify queries into?",
        "ground_truth": "query (factual questions, information seeking, 'how does X work'), "
                        "conflict (contradiction detection, 'find inconsistencies'), "
                        "decision (capturing/extracting decisions, 'what was decided about X'), "
                        "consolidation (summarization, 'give me a full picture of'), "
                        "onboarding (getting started, general chat, 'what can Synapse do').",
        "contexts": [CTX["supervisor_routing"]],
        "category": "architecture",
        "difficulty": "easy",
        "source_files": ["app/services/agents/supervisor.py"],
    },


    # ===========================================================
    # AGENT BEHAVIOR — 20 questions
    # ===========================================================

    {
        "id": "AB01",
        "question": "What does ROUTING_PROMPT instruct the LLM to respond with exactly?",
        "ground_truth": "A JSON object in exactly this format: "
                        '{\"category\": \"<one of: query|conflict|decision|consolidation|onboarding>\", '
                        '"confidence\": <0.0-1.0>, \"reasoning\": \"<one sentence why>\"}. '
                        "The prompt says: 'If confidence is below 0.6, use query as the fallback category.'",
        "contexts": [CTX["supervisor_routing"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/agents/supervisor.py"],
    },
    {
        "id": "AB02",
        "question": "What happens when SupervisorAgent's LLM call fails during routing?",
        "ground_truth": "It catches the exception, logs a warning ('Supervisor routing failed: ... defaulting to query'), "
                        "and creates a fallback RoutingDecision with category='query', confidence=0.5, "
                        "reasoning='Routing failed, defaulting to query agent'.",
        "contexts": [CTX["supervisor_routing"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/agents/supervisor.py"],
    },
    {
        "id": "AB03",
        "question": "What are the 7 LangGraph nodes in the ConflictDetectionAgent?",
        "ground_truth": "extract_claims, find_similar_claims, detect_contradictions, score_severity, "
                        "conflict_routing, create_conflict_records, send_alerts.",
        "contexts": [CTX["conflict_nodes"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "AB04",
        "question": "When does conflict_routing go to END without creating records?",
        "ground_truth": "If has_contradictions is False, conflict_routing returns Command(goto=END) "
                        "immediately. If HITL is triggered (requires_approval=True) and the human "
                        "denies approval, it also returns Command(goto=END) without creating records.",
        "contexts": [CTX["conflict_severity"]],
        "category": "agent_behavior",
        "difficulty": "hard",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "AB05",
        "question": "Which contradiction types does ContradictionDetector store as conflicts?",
        "ground_truth": "CONTRADICTION, PARTIAL, and TEMPORAL are stored as conflicts. "
                        "NO_CONFLICT and INSUFFICIENT are ignored.",
        "contexts": [CTX["conflict_contradiction_types"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "AB06",
        "question": "How does SeverityScorer determine the highest severity level?",
        "ground_truth": "SeverityScorer.score() collects severity values from all contradictions, "
                        "then checks in order: CRITICAL → HIGH → MEDIUM. Returns the first match found. "
                        "Returns LOW if no contradictions exist or none exceed low severity.",
        "contexts": [CTX["conflict_severity"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "AB07",
        "question": "What is the CLAIM_EXTRACTION_PROMPT asking for?",
        "ground_truth": "For each factual claim in the document: claim (one-sentence statement), "
                        "subject (what entity the claim is about), predicate (what is claimed about the subject), "
                        "certainty (definitive/tentative/ambiguous). Returns a JSON array of objects.",
        "contexts": [CTX["conflict_nodes"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "AB08",
        "question": "What does SimilarClaimFinder use to build the search vector for each claim?",
        "ground_truth": "SimilarClaimFinder embeds the text '{subject}: {predicate}' (claim subject "
                        "and predicate concatenated with ': ') and uses that embedding to search Qdrant.",
        "contexts": [CTX["conflict_claim_collection"]],
        "category": "agent_behavior",
        "difficulty": "hard",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "AB09",
        "question": "How does DecisionExtractorAgent handle an entity name in the 'decided_by' field?",
        "ground_truth": "It calls _link_entity(dec.decided_by, organization_id) which searches "
                        "GraphEntity by name (case-insensitive) in the organization. If found, "
                        "the entity UUID is stored as decided_by_entity_id. If linked, confidence "
                        "is boosted by +0.05.",
        "contexts": [CTX["decision_webhook"]],
        "category": "agent_behavior",
        "difficulty": "hard",
        "source_files": ["app/services/agents/decision_extractor.py"],
    },
    {
        "id": "AB10",
        "question": "What webhook event does DecisionExtractorAgent dispatch after saving a decision?",
        "ground_truth": "WebhookEventType.DECISION_CREATED ('decision.created'). "
                        "The dispatcher is constructed as WebhookDispatcher(webhook_service). "
                        "The payload includes the decision title, type, source_document_id, and org_id.",
        "contexts": [CTX["decision_webhook"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/agents/decision_extractor.py"],
    },
    {
        "id": "AB11",
        "question": "What ENTITY_SUMMARY_PROMPT fields does ConsolidationAgent use for synthesis?",
        "ground_truth": "ENTITY_SUMMARY_PROMPT uses: Entity Name, Entity Type, and Context "
                        "(collected descriptions/properties from various documents). "
                        "It requests a 'high-quality, concise description (2-3 sentences)'.",
        "contexts": [CTX["consolidation_nodes"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/agents/consolidation.py"],
    },
    {
        "id": "AB12",
        "question": "What does StalenessAgent emit when it creates a new review record?",
        "ground_truth": "StalenessAgent calls _emit_webhook() which dispatches WebhookEventType.STALENESS_FLAGGED "
                        "with payload: org_id, resource_type (document or entity), resource_id, resource_title, "
                        "staleness_score. Only newly created review records trigger the webhook — updates do not.",
        "contexts": [CTX["staleness_distribution"]],
        "category": "agent_behavior",
        "difficulty": "hard",
        "source_files": ["app/services/agents/staleness.py"],
    },
    {
        "id": "AB13",
        "question": "What DECOMPOSITION_PROMPT does MultiHopRetriever use?",
        "ground_truth": "DECOMPOSITION_PROMPT: 'Break this complex question into 2-3 independent sub-questions. "
                        "Each sub-question should be answerable from a single document. "
                        "Original: {query}\nSub-questions (one per line):'. "
                        "Lines ending in '?' or longer than 10 chars are accepted as sub-questions.",
        "contexts": [CTX["multi_hop"]],
        "category": "agent_behavior",
        "difficulty": "hard",
        "source_files": ["app/services/query_reasoning.py"],
    },
    {
        "id": "AB14",
        "question": "How does the AnswerSynthesizer build its context block?",
        "ground_truth": "Context includes up to 5 graph entities formatted as 'Entity: {name} ({type}): {description}' "
                        "under a '--- Related Knowledge Graph Entities ---' header, followed by up to 8 documents "
                        "each formatted as '--- Document {i}: [{source_type}] {title} ---\n{content}\n'.",
        "contexts": [CTX["synthesis_prompt"]],
        "category": "agent_behavior",
        "difficulty": "hard",
        "source_files": ["app/services/query_reasoning.py"],
    },
    {
        "id": "AB15",
        "question": "What is the CONTRADICTION_PROMPT asking the LLM to return?",
        "ground_truth": "A JSON object with fields: type (one of CONTRADICTION/PARTIAL/TEMPORAL/NO_CONFLICT/INSUFFICIENT), "
                        "explanation (1-2 sentences on why they conflict or don't), "
                        "severity (low/medium/high/critical), resolution_suggestion (1 sentence how to resolve).",
        "contexts": [CTX["conflict_contradiction_types"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "AB16",
        "question": "How does CrossEncoderService's fuzzy_is_same function work?",
        "ground_truth": "fuzzy_is_same(name_a, name_b, threshold=3) uses "
                        "rapidfuzz.distance.Levenshtein.distance. Returns True if edit distance < threshold "
                        "(default 3) AND both entities have the same entity_type. "
                        "If entity types differ, returns False regardless of edit distance.",
        "contexts": [CTX["cross_encoder_details"]],
        "category": "agent_behavior",
        "difficulty": "hard",
        "source_files": ["app/services/knowledge_graph/cross_encoder.py"],
    },
    {
        "id": "AB17",
        "question": "What does the EvalService do when an answer_fn raises an exception?",
        "ground_truth": "Exceptions from answer_fn are caught per-question with a logger.error call including exc_info. "
                        "The result falls back to {'answer': '', 'contexts': [], 'latency_ms': 0}. "
                        "Processing continues for the remaining questions — the run is not aborted.",
        "contexts": [CTX["eval_thresholds"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/eval_service.py"],
    },
    {
        "id": "AB18",
        "question": "How does EvalService detect a regression vs the previous run?",
        "ground_truth": "It loads the previous run via evaluation_repo.get_latest_run() before creating the new run "
                        "(to avoid self-comparison). After collecting current metrics, it calls _detect_regressions() "
                        "which compares each metric's delta (current - previous). "
                        "If delta < REGRESSION_DELTA (-0.05), it's flagged as a regression with metric name, "
                        "current value, previous value, and delta.",
        "contexts": [CTX["eval_cicd"]],
        "category": "agent_behavior",
        "difficulty": "hard",
        "source_files": ["app/services/eval_service.py"],
    },
    {
        "id": "AB19",
        "question": "What GIT_COMMIT_SHA env vars does EvalService auto-detect?",
        "ground_truth": "EvalService checks os.getenv('GIT_COMMIT_SHA') first, then os.getenv('GITHUB_SHA'). "
                        "The first non-None value is used as the commit_hash for the EvaluationRun.",
        "contexts": [CTX["eval_cicd"]],
        "category": "agent_behavior",
        "difficulty": "medium",
        "source_files": ["app/services/eval_service.py"],
    },
    {
        "id": "AB20",
        "question": "How does StalenessAgent compute the access_count_30d for entity staleness?",
        "ground_truth": "StalenessAgent queries SearchQueryLog for entries in the last 30 days where "
                        "query_text ILIKE '%{entity.name}%' and organization_id matches. "
                        "The count of matching rows is used as access_count_30d in compute_staleness_score().",
        "contexts": [CTX["staleness_formula"]],
        "category": "agent_behavior",
        "difficulty": "hard",
        "source_files": ["app/services/agents/staleness.py"],
    },


    # ===========================================================
    # SECURITY & RBAC — 10 questions
    # ===========================================================

    {
        "id": "SR01",
        "question": "Which roles can read connector information in Synapse?",
        "ground_truth": "connector.read requires minimum role of 'member'. "
                        "Viewers cannot read connector information. "
                        "member, admin, and owner can read connectors.",
        "contexts": [CTX["rbac_matrix"]],
        "category": "security_rbac",
        "difficulty": "medium",
        "source_files": ["app/core/permissions.py"],
    },
    {
        "id": "SR02",
        "question": "Which roles can access the eval endpoints?",
        "ground_truth": "(eval, read) and (eval, create) both require admin or owner role. "
                        "viewer and member roles cannot access any eval endpoints.",
        "contexts": [CTX["rbac_eval"]],
        "category": "security_rbac",
        "difficulty": "medium",
        "source_files": ["app/core/permissions.py"],
    },
    {
        "id": "SR03",
        "question": "Which role is required to trigger a connector sync?",
        "ground_truth": "(connector, trigger_sync) requires admin or owner role. "
                        "viewer and member roles cannot trigger syncs.",
        "contexts": [CTX["rbac_matrix"]],
        "category": "security_rbac",
        "difficulty": "easy",
        "source_files": ["app/core/permissions.py"],
    },
    {
        "id": "SR04",
        "question": "What HTTP status code does require_permission() raise when access is denied?",
        "ground_truth": "HTTPException with status code 403 (Forbidden). "
                        "require_permission() calls get_user_org_role() to fetch the user's role "
                        "from OrganizationMember, then calls has_permission() to check the PERMISSION_MATRIX.",
        "contexts": [CTX["rbac_eval"]],
        "category": "security_rbac",
        "difficulty": "easy",
        "source_files": ["app/core/permissions.py"],
    },
    {
        "id": "SR05",
        "question": "What happens to TOKEN_ENCRYPTION_KEY if it is empty in production?",
        "ground_truth": "An error is logged: 'TOKEN_ENCRYPTION_KEY is empty in production! "
                        "Generating a temporary key. Tokens encrypted with this key will be lost on restart.' "
                        "A temporary Fernet key is generated and used. The key must be a valid 32-byte base64 Fernet key.",
        "contexts": [CTX["token_encryption"]],
        "category": "security_rbac",
        "difficulty": "medium",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "SR06",
        "question": "Which roles can merge knowledge graph entities?",
        "ground_truth": "(knowledge_graph, merge) requires admin or owner role. "
                        "viewer and member can only read the knowledge graph. "
                        "member can create and update knowledge graph entries but not merge.",
        "contexts": [CTX["rbac_matrix"]],
        "category": "security_rbac",
        "difficulty": "medium",
        "source_files": ["app/core/permissions.py"],
    },
    {
        "id": "SR07",
        "question": "What SECRET_KEY validation is performed and in what environment?",
        "ground_truth": "SECRET_KEY must be at least 32 characters. If SECRET_KEY equals the default value "
                        "'change-me-in-production-use-openssl-rand-hex-32' AND ENVIRONMENT is 'production', "
                        "a ValueError is raised: 'SECRET_KEY must be changed in production!'",
        "contexts": [CTX["auth_jwt"]],
        "category": "security_rbac",
        "difficulty": "medium",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "SR08",
        "question": "Can a viewer role resolve a conflict in Synapse?",
        "ground_truth": "No. (conflict, resolve) requires admin or owner. "
                        "(conflict, approve) for HITL also requires admin or owner. "
                        "viewer and member can only read conflicts.",
        "contexts": [CTX["rbac_matrix"]],
        "category": "security_rbac",
        "difficulty": "easy",
        "source_files": ["app/core/permissions.py"],
    },
    {
        "id": "SR09",
        "question": "What is the CORS wildcard rule in production?",
        "ground_truth": "If CORS_ORIGINS contains '*' and ENVIRONMENT is 'production', "
                        "a ValueError is raised: 'CORS_ORIGINS cannot contain * in production! "
                        "Specify explicit allowed origins.' Default origins are localhost:3000 and localhost:8080.",
        "contexts": [CTX["cors_config"]],
        "category": "security_rbac",
        "difficulty": "medium",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "SR10",
        "question": "Which role is the minimum required to delete an organization?",
        "ground_truth": "(organization, delete) requires owner role only. "
                        "(organization, archive) also requires owner only. "
                        "(organization, update) requires admin or owner.",
        "contexts": [CTX["rbac_matrix"]],
        "category": "security_rbac",
        "difficulty": "easy",
        "source_files": ["app/core/permissions.py"],
    },


    # ===========================================================
    # ADVERSARIAL — 15 questions (wrong assumptions, edge cases)
    # ===========================================================

    {
        "id": "ADV01",
        "question": "Is Synapse compatible with MySQL or SQLite?",
        "ground_truth": "No. Synapse uses PostgreSQL with asyncpg exclusively. "
                        "The DATABASE_URL is built as 'postgresql+asyncpg://...'. "
                        "PostgreSQL-specific features (PG_UUID columns, JSON operators, array columns, "
                        "full-text search) make the codebase non-portable to MySQL or SQLite.",
        "contexts": [CTX["no_mysql"]],
        "category": "adversarial",
        "difficulty": "easy",
        "source_files": ["app/core/config.py", "app/db/models/"],
    },
    {
        "id": "ADV02",
        "question": "Does Synapse provide a GraphQL API?",
        "ground_truth": "No. Synapse uses a REST API built with FastAPI under the /api/v1 prefix. "
                        "There is no GraphQL schema, resolver, or endpoint anywhere in the codebase.",
        "contexts": [CTX["no_graphql"]],
        "category": "adversarial",
        "difficulty": "easy",
        "source_files": ["app/api/routes/v1/__init__.py"],
    },
    {
        "id": "ADV03",
        "question": "Can Synapse be deployed without any Docker containers?",
        "ground_truth": "No. PostgreSQL, Redis, and Qdrant all require Docker containers. "
                        "The application server (FastAPI) can run outside Docker, but the infrastructure "
                        "dependencies (DB, cache, vector store) require containers.",
        "contexts": [CTX["no_mysql"]],
        "category": "adversarial",
        "difficulty": "easy",
        "source_files": [],
    },
    {
        "id": "ADV04",
        "question": "Is there a mobile app or React Native client for Synapse?",
        "ground_truth": "No. Synapse has a Next.js 15 web frontend only. "
                        "The default CORS origin is localhost:3000. There is no React Native or mobile project.",
        "contexts": [CTX["no_mobile"]],
        "category": "adversarial",
        "difficulty": "easy",
        "source_files": [],
    },
    {
        "id": "ADV05",
        "question": "Can a 'member' role user trigger a knowledge graph entity merge?",
        "ground_truth": "No. (knowledge_graph, merge) requires admin or owner. "
                        "A member can create and update knowledge graph entries but cannot merge entities.",
        "contexts": [CTX["rbac_matrix"]],
        "category": "adversarial",
        "difficulty": "medium",
        "source_files": ["app/core/permissions.py"],
    },
    {
        "id": "ADV06",
        "question": "Does the ConflictDetectionAgent create conflict records for NO_CONFLICT type?",
        "ground_truth": "No. Only CONTRADICTION, PARTIAL, and TEMPORAL types result in stored conflicts. "
                        "NO_CONFLICT and INSUFFICIENT are completely ignored and no record is created.",
        "contexts": [CTX["conflict_contradiction_types"]],
        "category": "adversarial",
        "difficulty": "medium",
        "source_files": ["app/services/agents/conflict_detection.py"],
    },
    {
        "id": "ADV07",
        "question": "Will the webhook circuit breaker reset immediately after RESET_TIMEOUT_SECONDS?",
        "ground_truth": "No. After RESET_TIMEOUT_SECONDS (300s), the circuit enters 'half-open' state — "
                        "it allows one delivery attempt. Only if that attempt succeeds does the failures counter "
                        "reset. If it fails again, the circuit re-opens. The state is not automatically cleared.",
        "contexts": [CTX["webhook_dispatcher"]],
        "category": "adversarial",
        "difficulty": "hard",
        "source_files": ["app/services/webhook_dispatcher.py"],
    },
    {
        "id": "ADV08",
        "question": "Does MultiHopRetriever always decompose the query into sub-questions?",
        "ground_truth": "No. If the LLM returns only 1 sub-question (or the list has <= 1 item), "
                        "MultiHopRetriever falls back to direct HybridSearchService.search() without decomposition.",
        "contexts": [CTX["multi_hop"]],
        "category": "adversarial",
        "difficulty": "medium",
        "source_files": ["app/services/query_reasoning.py"],
    },
    {
        "id": "ADV09",
        "question": "Does the staleness agent send webhooks when it updates existing review records?",
        "ground_truth": "No. The STALENESS_FLAGGED webhook is only emitted when creating new StalenessReview records. "
                        "When an existing pending_review record is updated with a new staleness score, no webhook is sent.",
        "contexts": [CTX["staleness_distribution"]],
        "category": "adversarial",
        "difficulty": "hard",
        "source_files": ["app/services/agents/staleness.py"],
    },
    {
        "id": "ADV10",
        "question": "Can DecisionExtractorAgent run without a database session?",
        "ground_truth": "Yes, in fallback mode. If db is None or organization_id is None, "
                        "the agent runs without DB operations: it extracts decisions and returns them as dicts "
                        "without deduplication check, entity linking, or confidence adjustment. "
                        "This supports unit testing and batch ingestion without a live DB.",
        "contexts": [CTX["decision_extractor"]],
        "category": "adversarial",
        "difficulty": "medium",
        "source_files": ["app/services/agents/decision_extractor.py"],
    },
    {
        "id": "ADV11",
        "question": "Does the SYNTHESIS_PROMPT allow hallucination if context is insufficient?",
        "ground_truth": "No. Rule 5 explicitly states: if context is insufficient, the assistant must say "
                        "'I don't have enough information to answer this completely.' "
                        "Rule 3 requires every factual claim to cite [Source: Document Title]. "
                        "The prompt says 'Answer using ONLY the provided context.'",
        "contexts": [CTX["synthesis_prompt"]],
        "category": "adversarial",
        "difficulty": "medium",
        "source_files": ["app/services/query_reasoning.py"],
    },
    {
        "id": "ADV12",
        "question": "Can a person entity and a team entity be merged even if they have the same name?",
        "ground_truth": "No. EntityResolver has an entity type consistency check that explicitly prevents "
                        "merging 'person' with 'team' entities even on exact name match. "
                        "fuzzy_is_same() also requires same entity_type for a match.",
        "contexts": [CTX["entity_resolver"]],
        "category": "adversarial",
        "difficulty": "medium",
        "source_files": ["app/services/knowledge_graph/resolver.py"],
    },
    {
        "id": "ADV13",
        "question": "Is TOKEN_ENCRYPTION_KEY auto-generated permanently if missing?",
        "ground_truth": "No. An ephemeral key is generated at startup but it is NOT persisted. "
                        "Tokens encrypted with this key will be lost on restart because "
                        "a new ephemeral key is generated each time. In production, this is an error condition.",
        "contexts": [CTX["token_encryption"]],
        "category": "adversarial",
        "difficulty": "medium",
        "source_files": ["app/core/config.py"],
    },
    {
        "id": "ADV14",
        "question": "Does EvalService abort the entire run if one question's answer_fn fails?",
        "ground_truth": "No. Exceptions from answer_fn are caught per-question. "
                        "The failed question gets answer='', contexts=[], latency_ms=0. "
                        "Processing continues for all remaining questions. The run is never aborted.",
        "contexts": [CTX["eval_thresholds"]],
        "category": "adversarial",
        "difficulty": "medium",
        "source_files": ["app/services/eval_service.py"],
    },
    {
        "id": "ADV15",
        "question": "Does HybridSearchService always classify intent for every query?",
        "ground_truth": "No. Intent classification only runs if self.llm is set in the constructor. "
                        "If llm=None, the weights default to dense=0.5, bm25=0.5 (hybrid mode) "
                        "without any LLM call. Intent classification failures are caught and default to hybrid mode.",
        "contexts": [CTX["hybrid_search"]],
        "category": "adversarial",
        "difficulty": "hard",
        "source_files": ["app/services/query_reasoning.py"],
    },
]

# Verify counts by category
_CATEGORY_COUNTS = {}
for _entry in GOLDEN_DATASET_V2:
    _cat = _entry["category"]
    _CATEGORY_COUNTS[_cat] = _CATEGORY_COUNTS.get(_cat, 0) + 1

assert len(GOLDEN_DATASET_V2) == 100, f"Expected 100 entries, got {len(GOLDEN_DATASET_V2)}"
assert _CATEGORY_COUNTS.get("factoid", 0) == 30
assert _CATEGORY_COUNTS.get("architecture", 0) == 25
assert _CATEGORY_COUNTS.get("agent_behavior", 0) == 20
assert _CATEGORY_COUNTS.get("security_rbac", 0) == 10
assert _CATEGORY_COUNTS.get("adversarial", 0) == 15

# Backwards-compatible alias
GOLDEN_DATASET = GOLDEN_DATASET_V2
