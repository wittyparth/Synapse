"""Synapse golden evaluation dataset — 100 questions grounded in the actual codebase.

Every question, ground truth, and context fragment is derived directly from reading
the real implementation files, not from generic descriptions.

Categories:
  - factoid         (30) — exact values, field names, constant names, thresholds
  - architecture    (25) — how subsystems are assembled and wired
  - agent_behavior  (20) — LangGraph nodes, routing logic, HITL, prompts
  - security_rbac   (10) — RBAC matrix, auth, token encryption
  - adversarial     (15) — trick questions, boundary conditions, what Synapse does NOT do
"""

from __future__ import annotations

from typing import Any

EvalEntry = dict[str, Any]

# ---------------------------------------------------------------------------
# Canonical context strings — "document chunks" the RAG should surface
# ---------------------------------------------------------------------------

CTX = {
    "llm_model": (
        "The default AI model in Synapse is configured via the AI_MODEL setting. "
        "The default value is 'gpt-4.1-mini'. The LLM_PROVIDER defaults to 'openai'. "
        "AI_TEMPERATURE defaults to 0.7. AI_FRAMEWORK is 'langgraph'."
    ),
    "embedding": (
        "EMBEDDING_PROVIDER defaults to 'gemini' with EMBEDDING_MODEL 'text-embedding-004'. "
        "For OpenAI the model would be 'text-embedding-3-small'. QDRANT_HOST defaults to "
        "'localhost', QDRANT_PORT to 6333."
    ),
    "rag_chunking": (
        "RAG_CHUNK_SIZE defaults to 512 and RAG_CHUNK_OVERLAP defaults to 50. "
        "RAG_CHUNKING_STRATEGY defaults to 'recursive' (options: recursive, markdown, fixed). "
        "RAG_TOP_K defaults to 10. RAG_DEFAULT_COLLECTION defaults to 'documents'. "
        "RAG_HYBRID_SEARCH defaults to False. RAG_ENABLE_OCR defaults to False."
    ),
    "reranker": (
        "RERANKER_PROVIDER defaults to 'cross-encoder' with RERANKER_MODEL 'BAAI/bge-reranker-v2-m3'. "
        "Cohere is the alternative provider requiring COHERE_API_KEY. "
        "HF_TOKEN is optional for unthrottled HuggingFace model downloads."
    ),
    "auth_jwt": (
        "JWT: ACCESS_TOKEN_EXPIRE_MINUTES=30, REFRESH_TOKEN_EXPIRE_MINUTES=10080 (60*24*7 = 7 days). "
        "ALGORITHM='HS256'. SECRET_KEY must be at least 32 characters; "
        "default 'change-me-in-production-use-openssl-rand-hex-32' raises ValueError in production. "
        "API_KEY_HEADER='X-API-Key'."
    ),
    "rate_limit": (
        "RATE_LIMIT_REQUESTS=100, RATE_LIMIT_PERIOD=60 seconds. slowapi implements rate limiting. "
        "REDIS_HOST='localhost', REDIS_PORT=6379, REDIS_DB=0."
    ),
    "db_pool": (
        "DB_POOL_SIZE=5, DB_MAX_OVERFLOW=10, DB_POOL_TIMEOUT=30. "
        "DATABASE_URL is 'postgresql+asyncpg://...' for async. "
        "DATABASE_URL_SYNC is 'postgresql://...' for Alembic migrations."
    ),
    "staleness_formula": (
        "compute_staleness_score formula: age_score*0.40 + contradiction_score*0.30 "
        "+ freq_score*0.15 + source_score*0.10 + access_score*0.05. "
        "age_score = min(1.0, log2(age_days+1) / log2(731)). "
        "contradiction_score = 1.0 if has_contradiction else 0.0. "
        "source_score = 0.5 if source_is_active is False else 0.0. "
        "access_score = 1.0 - min(1.0, access_count_30d/100) * (1 - min(1.0, age_days/365)). "
        "STALE_THRESHOLD_DAYS = 180. Batch size = 100."
    ),
    "staleness_distribution": (
        "Staleness distribution buckets: fresh (score<=0.3), aging (0.3-0.5), "
        "stale (0.5-0.75), critical (>0.75). StalenessAgent processes both "
        "UnifiedDocuments and GraphEntities in batches of 100. "
        "Newly created reviews emit STALENESS_FLAGGED webhook; updates do NOT."
    ),
    "supervisor_routing": (
        "SupervisorAgent: CONFIDENCE_THRESHOLD=0.6. Categories: query, conflict, decision, "
        "consolidation, onboarding. ROUTING_PROMPT returns JSON: "
        "{category, confidence, reasoning}. Queries with confidence<0.6 fall back to 'query'. "
        "On LLM failure: fallback RoutingDecision(category='query', confidence=0.5). "
        "Analytics event: 'supervisor.routing_decision'."
    ),
    "supervisor_langsmith": (
        "LANGSMITH_PROJECTS: query→'synapse-query-agent', conflict→'synapse-conflict-agent', "
        "decision→'synapse-decision-agent', consolidation→'synapse-consolidation-agent', "
        "onboarding→'synapse-onboarding-agent'. Routing logs first 100 chars as query_preview."
    ),
    "conflict_nodes": (
        "ConflictDetectionAgent LangGraph nodes (7): extract_claims, find_similar_claims, "
        "detect_contradictions, score_severity, conflict_routing, create_conflict_records, send_alerts. "
        "ClaimExtractor truncates to 8000 chars. SimilarClaimFinder: score_threshold=0.75, limit=5 per claim. "
        "Collection pattern: '{prefix}{org_id}_claims', default prefix 'org_'. "
        "Checkpointer: MemorySaver(), thread_id=str(document_id)."
    ),
    "conflict_severity": (
        "Severity enum: low, medium, high, critical. SEVERITY_RULES: "
        "critical=contradicts active decision OR security/compliance; "
        "high=contradicts recent doc (<90 days) from different source; "
        "medium=contradicts older content OR same source; low=semantic ambiguity. "
        "requires_human_review: True for high or critical. "
        "Conflict status: 'pending_approval' if requires_approval, else 'open'. "
        "On denial: status='dismissed'."
    ),
    "conflict_contradiction_types": (
        "ContradictionDetector types: CONTRADICTION, PARTIAL, TEMPORAL, NO_CONFLICT, INSUFFICIENT. "
        "Only CONTRADICTION, PARTIAL, TEMPORAL are stored as conflict records. "
        "NO_CONFLICT and INSUFFICIENT are ignored. CONTRADICTION_PROMPT returns JSON: "
        "{type, explanation, severity, resolution_suggestion}."
    ),
    "conflict_alerts": (
        "ConflictAlertService channels: in-app notification (all conflicts), "
        "Slack Block Kit (high/critical only; fetches webhook_url from Slack connector config), "
        "email via DefaultEmailService (critical only; subject='CRITICAL SEVERITY: Synapse Knowledge Graph Conflict Detected'), "
        "outbound webhook event 'conflict.detected' (all conflicts). "
        "Email log path: /tmp/synapse_emails.log. Returns True if at least one channel succeeded."
    ),
    "consolidation_nodes": (
        "ConsolidationAgent LangGraph nodes (7): fetch_unindexed_documents, batch_extract, "
        "resolve_entities, synthesize_entity_summaries, cross_reference, run_staleness_check, emit_events. "
        "Semaphore for parallel extraction: asyncio.Semaphore(5). Batch size from graph_builder: default 5. "
        "Emits WebhookEventType.KNOWLEDGE_GRAPH_UPDATED. run_consolidation returns: "
        "{status: 'completed'|'error', org_id, result}."
    ),
    "consolidation_state": (
        "ConsolidationState fields: org_id, documents_to_process, current_batch, "
        "extracted_entities (list[tuple[ExtractedEntity, UUID]]), "
        "extracted_relationships (list[tuple[ExtractedRelationship, UUID]]), "
        "resolved_entities, new_conflicts, staleness_updates, summary. "
        "Entity resolution actions: 'create_new', 'merge', 'alias'. "
        "Alias resolution_method='llm_verified'."
    ),
    "decision_extractor": (
        "DecisionExtractorAgent: ExtractedDecision fields: title, description, rationale, "
        "alternatives (legacy list[str]), options (structured list[ExtractedDecisionOption]), "
        "decided_by, related_entities, constraints, decision_type "
        "(Literal: architectural/process/strategy/technical/hiring/budget, default='technical'), "
        "decided_at, effective_at, confidence (default=0.85), tags. "
        "Content truncated to 6000 chars. Dedup: last 50 decisions. Status on creation: 'active'."
    ),
    "decision_confidence": (
        "Confidence adjustments: base=0.85. +0.05 if decided_by entity in KG; "
        "+min(0.05, num_linked*0.02) for related_entities; +0.02 if rationale; +0.03 if options/alternatives. "
        "Final clamped to [0.0, 1.0]. Duplicate threshold: is_duplicate=True AND confidence>0.92. "
        "OpenAI model for structured output: 'gpt-4o-mini', max_tokens=4096."
    ),
    "webhook_dispatcher": (
        "WebhookDispatcher.MAX_FAILURES=5, RESET_TIMEOUT_SECONDS=300 (5 minutes). "
        "Circuit key: 'circuit:{md5(url)}' in Redis. JSON: {failures, opened_at}. "
        "WebhookEventType values: connector.sync.completed, connector.sync.failed, "
        "conflict.detected, conflict.resolved, decision.created, knowledge.graph.updated, "
        "staleness.flagged, search.performed. Pipeline: find active webhooks → check circuit "
        "→ create WebhookDelivery → deliver_webhook.delay(str(delivery.id)) → commit."
    ),
    "hmac_signing": (
        "Webhook HMAC-SHA256 signing header: 'X-Synapse-Signature: sha256={hmac_hex}'. "
        "Key: webhook.secret or settings.SECRET_KEY fallback. "
        "Celery task deliver_webhook: max_retries=5, retry delays [1,5,25,125,625] seconds."
    ),
    "hybrid_search": (
        "HybridSearchService.search: Stage1 limit=top_k*3. Stage2: LLM intent classification "
        "(INTENT_CLASSIFICATION_PROMPT) → semantic(dense=0.8,bm25=0.2), "
        "keyword_lookup(dense=0.2,bm25=0.8), hybrid(dense=0.5,bm25=0.5), phrase_match(dense=0.4,bm25=0.6). "
        "Intent Redis cache TTL=60s, key='intent:{md5(query)}'. Stage3: reranker at top_k. "
        "Default weights (no LLM): dense=0.5, bm25=0.5. Collection: 'org_{org_id}_documents'."
    ),
    "multi_hop": (
        "MultiHopRetriever: DECOMPOSITION_PROMPT breaks query into 2-3 sub-questions. "
        "Each sub-question retrieved in parallel via asyncio.gather(). Results merged, "
        "top 50 reranked against original query. Falls back to direct search if <=1 sub-question. "
        "Sub-question filter: ends with '?' OR len>10. Rerank input capped at 50."
    ),
    "synthesis_prompt": (
        "SYNTHESIS_PROMPT rules: 1.Direct answer (1-2 sentences). 2.Supporting details. "
        "3.Every claim cites [Source: Document Title]. "
        "4.Contradicting context: 'The documents contain conflicting information about this topic.' "
        "5.Insufficient context: 'I don't have enough information to answer this completely.' "
        "6.Include KG entity references. Context: documents[:8], graph_entities[:5]. "
        "Citations excerpt: [:200]. Graph entities section: '--- Related Knowledge Graph Entities ---'."
    ),
    "rbac_matrix": (
        "PERMISSION_MATRIX highlights: connector.read requires member+ (viewer EXCLUDED). "
        "eval.read and eval.create require admin+. conflict.resolve and conflict.approve require admin+. "
        "knowledge_graph.merge requires admin+. organization.delete and archive require owner only. "
        "viewer can read: organization, analytics, decision, conflict, staleness_review, knowledge_graph, onboarding. "
        "member cannot access eval or connector creation."
    ),
    "token_encryption": (
        "TOKEN_ENCRYPTION_KEY: if empty in production → logs error "
        "'TOKEN_ENCRYPTION_KEY is empty in production! Generating a temporary key. "
        "Tokens encrypted with this key will be lost on restart.' "
        "In non-production → logs warning. Must be valid 32-byte base64 Fernet key. "
        "Uses cryptography.fernet.Fernet (AES-128-CBC)."
    ),
    "onboarding_agent": (
        "OnboardingAgent.generate_path 4 steps: "
        "1.LLM identifies 3-5 knowledge domains (default: ['Company Overview','Role Responsibilities','Tools and Systems']). "
        "2.KG entity search limit=3 per domain. "
        "3.LLM generates OnboardingStep objects. "
        "4.Document surfacing via RetrievalService (collection='org_{org_id}_documents', limit=3). "
        "Excerpt: [:300]. get_retrieval_service_instance() for background worker compatibility."
    ),
    "onboarding_ask": (
        "OnboardingAgent.ask: entity context limit=5 names, entity search limit=1 per name, "
        "document retrieval limit=3, citation snippet [:200], default confidence=0.8. "
        "Confidence regex: r'Confidence:\\s*([0-9\\.]+)'. "
        "Ask prompt format: context_str + question + 'Confidence: X.X' instruction."
    ),
    "parent_child_chunking": (
        "ParentChildChunker: PARENT_SIZE=2048, CHILD_SIZE=256, OVERLAP=32. "
        "Parent overlap = int(2048*0.1) = 204 chars. "
        "Parent IDs: uuid5(NAMESPACE_URL, 'parent_{doc_id}_{p_num}'). "
        "Child IDs: 'child_{doc_id}_{global_child_num}'. "
        "ParentChildChunk fields: parent_id, child_id, parent_content, child_content, chunk_num, parent_chunk_num, metadata. "
        "prepend_document_context format: '[Title: X | Author: Y | Date: Z | Summary: W]\\n\\n{chunk}'."
    ),
    "retrieval_rrf": (
        "RetrievalService._rrf_fuse: k=60, BM25 candidate fetch=100. "
        "fetch_multiplier=2 (no reranker) or 3 (with reranker). "
        "Reranker top_k call: limit*2. Dedup key: f'{parent_doc_id}:{chunk_num}' or md5(content). "
        "retrieve_with_parent_context: retrieves children then expands to parents for generation."
    ),
    "pymupdf_parser": (
        "PyMuPDFParser: MIN_TEXT_LENGTH=50 (below this, page treated as scan → OCR). "
        "Header/footer detection: threshold=len(doc)*0.7 (>70% pages), "
        "top 15% (y_ratio<0.15) or bottom 15% (y_ratio>0.85), max 200 char text. "
        "OCR render DPI=200. TOC extraction: up to first 20 entries. "
        "Table extraction converts to markdown via pandas .to_markdown()."
    ),
    "eval_thresholds": (
        "EvalService THRESHOLDS: faithfulness>=0.90, answer_relevancy>=0.85, "
        "context_precision>=0.80, context_recall>=0.85. REGRESSION_DELTA=-0.05. "
        "EvaluationRun.triggered_by: 'manual'|'ci_cd'|'scheduled'. "
        "commit_hash from GIT_COMMIT_SHA or GITHUB_SHA env vars. "
        "EvalReport.failed_metrics() returns list of failing metric names."
    ),
    "eval_persistence": (
        "EvalService persists: creates EvaluationRun via evaluation_repo.create_run(), "
        "then EvaluationResult per question via evaluation_repo.create_result(). "
        "Loads previous run via get_latest_run() BEFORE creating new run (avoid self-compare). "
        "Per-question metrics include 'category' field for breakdown. "
        "Category breakdown computed via _build_category_breakdown()."
    ),
    "decision_model_fields": (
        "Decision DB model fields: id, organization_id, title, description, context, decision_type, "
        "status (active|superseded|deprecated|implemented), decided_by_user_id, decided_by_entity_id, "
        "stakeholders, decided_at, effective_at, source_document_ids, extraction_confidence (1.0=manual), "
        "tags, related_entity_ids. DecisionOption: title, description, pros, cons, is_chosen, rank. "
        "DecisionOutcome: rating (positive|neutral|negative), summary, evidence, documented_by_user_id."
    ),
    "conflict_model_fields": (
        "Conflict DB model status values: open, acknowledged, resolved, dismissed, false_positive. "
        "resolution_type values: source_a_correct, source_b_correct, both_applicable_different_context, "
        "newer_wins, stale. detection_method: 'agent' or 'rule_based'. "
        "ExtractedClaim certainty values: definitive (default), tentative, ambiguous. "
        "ConflictEvidence evidence_type: document, decision, entity, user_feedback."
    ),
    "connector_model": (
        "ConnectorType enum values: notion, confluence, google_drive, slack, github, jira. "
        "No 'custom' value in the StrEnum. ConnectorRun.sync_mode: full, incremental, webhook. "
        "ConnectorRun.status: pending, running, completed, failed, partial. "
        "Connector.last_sync_status, last_error, rate_limit_remaining, rate_limit_reset_at fields."
    ),
    "staleness_model": (
        "StalenessReview.resource_type: document, decision, entity. "
        "StalenessReview.status: pending_review, reviewed_keep, reviewed_archive, auto_archived. "
        "Default title for untitled documents: 'Untitled Document'. "
        "Mock review score=0.5, reason='Mock stale'. Flagging condition: age_days>=threshold OR has_contradiction."
    ),
    "analytics_model": (
        "SearchQueryLog fields: id, organization_id, user_id, query_text, result_count, "
        "response_time_ms, token_count, has_answer, user_feedback, created_at. "
        "OnboardingPath DB model: organization_id, created_for_user_id, role, steps (JSON), "
        "generated_at, completed_steps, is_completed. "
        "AnalyticsEvent: event_type (max_length=100), actor_user_id, properties (JSON), created_at."
    ),
    "cross_encoder": (
        "CrossEncoderService model: 'cross-encoder/ms-marco-MiniLM-L-6-v2'. Lazy loading: first predict() call. "
        "predict() runs in asyncio thread pool (CPU-bound). is_available() returns True if sentence-transformers installed. "
        "fuzzy_is_same(name_a, name_b, threshold=3): Levenshtein distance < threshold AND same entity_type. "
        "EntityResolver.with_sentence_transformers() classmethod wires the real cross-encoder."
    ),
    "cors_s3": (
        "CORS_ORIGINS=['http://localhost:3000','http://localhost:8080']. "
        "CORS_ALLOW_CREDENTIALS=True, CORS_ALLOW_METHODS=['*'], CORS_ALLOW_HEADERS=['*']. "
        "'*' in CORS_ORIGINS raises ValueError in production. "
        "S3_BUCKET='synapse', S3_REGION='us-east-1'."
    ),
    "langchain_obs": (
        "LANGCHAIN_TRACING_V2=True, LANGCHAIN_PROJECT='synapse', "
        "LANGCHAIN_ENDPOINT='https://api.smith.langchain.com'. "
        "LOGFIRE_SERVICE_NAME='synapse', LOGFIRE_ENVIRONMENT='development' (default). "
        "PROMETHEUS_METRICS_PATH='/metrics', PROMETHEUS_INCLUDE_IN_SCHEMA=False."
    ),
    "no_mysql": (
        "Synapse uses PostgreSQL with asyncpg exclusively. DATABASE_URL is 'postgresql+asyncpg://...'. "
        "PG_UUID column type used for all UUID PKs. PostgreSQL-specific: JSON operators, array columns, full-text search."
    ),
    "no_graphql": (
        "Synapse provides REST API via FastAPI. API_V1_STR='/api/v1'. No GraphQL schema or endpoint. "
        "All routes follow Repository-Service-Route pattern with Pydantic schemas."
    ),
    "structlog": (
        "StructlogMiddleware: generates UUID request_id, binds request_id/method/path/client_ip. "
        "Logs request start + end with status_code, duration_ms. Context cleared after response. "
        "bind_org_context() binds org_id and user_id. PII redaction processor applied. "
        "JSON in production, pretty console in development."
    ),
}


# ---------------------------------------------------------------------------
# GOLDEN DATASET V2 — 100 questions, all grounded in real code
# ---------------------------------------------------------------------------

GOLDEN_DATASET_V2: list[EvalEntry] = [

    # ========== FACTOID (30) ==========

    {"id": "F01", "question": "What is the default AI model and provider in Synapse?",
     "ground_truth": "AI_MODEL defaults to 'gpt-4.1-mini' with LLM_PROVIDER='openai'. AI_TEMPERATURE=0.7, AI_FRAMEWORK='langgraph'.",
     "contexts": [CTX["llm_model"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/core/config.py"]},

    {"id": "F02", "question": "What embedding provider and model does Synapse use by default?",
     "ground_truth": "EMBEDDING_PROVIDER='gemini', EMBEDDING_MODEL='text-embedding-004'. OpenAI equivalent is 'text-embedding-3-small'.",
     "contexts": [CTX["embedding"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/core/config.py"]},

    {"id": "F03", "question": "What are the default RAG chunk size, overlap, and strategy?",
     "ground_truth": "RAG_CHUNK_SIZE=512, RAG_CHUNK_OVERLAP=50, RAG_CHUNKING_STRATEGY='recursive'. Other strategies: markdown, fixed.",
     "contexts": [CTX["rag_chunking"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/core/config.py"]},

    {"id": "F04", "question": "What is the default reranker provider and model?",
     "ground_truth": "RERANKER_PROVIDER='cross-encoder', RERANKER_MODEL='BAAI/bge-reranker-v2-m3'. Alternative: Cohere.",
     "contexts": [CTX["reranker"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/core/config.py"]},

    {"id": "F05", "question": "How long do JWT access tokens and refresh tokens last?",
     "ground_truth": "ACCESS_TOKEN_EXPIRE_MINUTES=30 (30 min). REFRESH_TOKEN_EXPIRE_MINUTES=10080 (7 days). ALGORITHM='HS256'.",
     "contexts": [CTX["auth_jwt"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/core/config.py"]},

    {"id": "F06", "question": "What header does Synapse use for API key authentication?",
     "ground_truth": "API_KEY_HEADER='X-API-Key'. Default API_KEY is 'change-me-in-production'.",
     "contexts": [CTX["auth_jwt"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/core/config.py"]},

    {"id": "F07", "question": "What are the default rate limiting settings?",
     "ground_truth": "RATE_LIMIT_REQUESTS=100 requests per RATE_LIMIT_PERIOD=60 seconds. slowapi implements the rate limiting.",
     "contexts": [CTX["rate_limit"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/core/config.py"]},

    {"id": "F08", "question": "What is STALE_THRESHOLD_DAYS and what is the staleness batch size?",
     "ground_truth": "STALE_THRESHOLD_DAYS=180 days. StalenessAgent processes in batches of 100 (limit=100).",
     "contexts": [CTX["staleness_formula"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/services/agents/staleness.py"]},

    {"id": "F09", "question": "What is the CONFIDENCE_THRESHOLD in SupervisorAgent?",
     "ground_truth": "CONFIDENCE_THRESHOLD=0.6. Queries classified below this confidence fall back to the 'query' agent.",
     "contexts": [CTX["supervisor_routing"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/services/agents/supervisor.py"]},

    {"id": "F10", "question": "What Qdrant score threshold and limit does SimilarClaimFinder use?",
     "ground_truth": "score_threshold=0.75, limit=5 per claim. Collection pattern: '{prefix}{org_id}_claims', default prefix 'org_'.",
     "contexts": [CTX["conflict_nodes"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "F11", "question": "How many characters does ClaimExtractor truncate content to?",
     "ground_truth": "8000 characters before sending to LLM via CLAIM_EXTRACTION_PROMPT.",
     "contexts": [CTX["conflict_nodes"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "F12", "question": "What is the default confidence for ExtractedDecision and how much does content get truncated?",
     "ground_truth": "ExtractedDecision.confidence defaults to 0.85. Content is truncated to 6000 chars before LLM extraction.",
     "contexts": [CTX["decision_extractor"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/services/agents/decision_extractor.py"]},

    {"id": "F13", "question": "How many recent decisions does DecisionExtractorAgent check for deduplication?",
     "ground_truth": "Last 50 decisions (ordered by created_at desc, limit=50). Duplicate threshold: is_duplicate=True AND confidence>0.92.",
     "contexts": [CTX["decision_confidence"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/services/agents/decision_extractor.py"]},

    {"id": "F14", "question": "What are the WebhookDispatcher circuit breaker constants?",
     "ground_truth": "MAX_FAILURES=5, RESET_TIMEOUT_SECONDS=300 (5 minutes). Redis key: 'circuit:{md5(url)}' as JSON {failures, opened_at}.",
     "contexts": [CTX["webhook_dispatcher"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/services/webhook_dispatcher.py"]},

    {"id": "F15", "question": "List all WebhookEventType values.",
     "ground_truth": "connector.sync.completed, connector.sync.failed, conflict.detected, conflict.resolved, decision.created, knowledge.graph.updated, staleness.flagged, search.performed.",
     "contexts": [CTX["webhook_dispatcher"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/services/webhook_dispatcher.py"]},

    {"id": "F16", "question": "What HMAC algorithm and header does Synapse use for webhook signing?",
     "ground_truth": "HMAC-SHA256. Header: 'X-Synapse-Signature: sha256={hmac_hex}'. Key: webhook.secret or settings.SECRET_KEY. Celery retry delays: [1,5,25,125,625] seconds, max_retries=5.",
     "contexts": [CTX["hmac_signing"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/worker/tasks/webhook_tasks.py"]},

    {"id": "F17", "question": "What are the 6 decision_type values in ExtractedDecision?",
     "ground_truth": "Literal: architectural, process, strategy, technical, hiring, budget. Default is 'technical'.",
     "contexts": [CTX["decision_extractor"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/services/agents/decision_extractor.py"]},

    {"id": "F18", "question": "What are the 4 staleness distribution score buckets?",
     "ground_truth": "fresh (<=0.3), aging (0.3-0.5), stale (0.5-0.75), critical (>0.75).",
     "contexts": [CTX["staleness_distribution"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/services/analytics_service.py"]},

    {"id": "F19", "question": "What is the default OnboardingStep.estimated_minutes?",
     "ground_truth": "30 minutes.",
     "contexts": [CTX["onboarding_agent"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/services/agents/onboarding.py"]},

    {"id": "F20", "question": "What Celery retry schedule does deliver_webhook use?",
     "ground_truth": "max_retries=5, delays [1, 5, 25, 125, 625] seconds (powers of 5).",
     "contexts": [CTX["hmac_signing"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/worker/tasks/webhook_tasks.py"]},

    {"id": "F21", "question": "What LangSmith project names are assigned to each Synapse agent?",
     "ground_truth": "query→'synapse-query-agent', conflict→'synapse-conflict-agent', decision→'synapse-decision-agent', consolidation→'synapse-consolidation-agent', onboarding→'synapse-onboarding-agent'.",
     "contexts": [CTX["supervisor_langsmith"]], "category": "factoid", "difficulty": "hard",
     "source_files": ["app/services/agents/supervisor.py"]},

    {"id": "F22", "question": "What are ParentChildChunker PARENT_SIZE, CHILD_SIZE, OVERLAP, and parent overlap?",
     "ground_truth": "PARENT_SIZE=2048, CHILD_SIZE=256, OVERLAP=32. Parent overlap = int(2048*0.1) = 204 chars.",
     "contexts": [CTX["parent_child_chunking"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/rag/documents.py"]},

    {"id": "F23", "question": "What are the eval service metric thresholds?",
     "ground_truth": "faithfulness>=0.90, answer_relevancy>=0.85, context_precision>=0.80, context_recall>=0.85.",
     "contexts": [CTX["eval_thresholds"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/services/eval_service.py"]},

    {"id": "F24", "question": "What is REGRESSION_DELTA in the eval service?",
     "ground_truth": "-0.05. Any metric dropping more than 5 percentage points from the previous run is flagged.",
     "contexts": [CTX["eval_thresholds"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/services/eval_service.py"]},

    {"id": "F25", "question": "What are the PostgreSQL connection pool settings?",
     "ground_truth": "DB_POOL_SIZE=5, DB_MAX_OVERFLOW=10, DB_POOL_TIMEOUT=30 seconds.",
     "contexts": [CTX["db_pool"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/core/config.py"]},

    {"id": "F26", "question": "What are the ConnectorType enum values?",
     "ground_truth": "notion, confluence, google_drive, slack, github, jira. (No 'custom' value in the StrEnum.)",
     "contexts": [CTX["connector_model"]], "category": "factoid", "difficulty": "easy",
     "source_files": ["app/db/models/connector.py"]},

    {"id": "F27", "question": "What is the cross-encoder model name used by CrossEncoderService?",
     "ground_truth": "'cross-encoder/ms-marco-MiniLM-L-6-v2'. Loaded lazily on first predict() call. Runs in asyncio thread pool.",
     "contexts": [CTX["cross_encoder"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/services/knowledge_graph/cross_encoder.py"]},

    {"id": "F28", "question": "What RRF k parameter and BM25 candidate fetch count does RetrievalService use?",
     "ground_truth": "RRF k=60. BM25 candidate fetch=100. fetch_multiplier=2 (no reranker) or 3 (with reranker).",
     "contexts": [CTX["retrieval_rrf"]], "category": "factoid", "difficulty": "hard",
     "source_files": ["app/rag/retrieval.py"]},

    {"id": "F29", "question": "What is PyMuPDFParser's MIN_TEXT_LENGTH and OCR render DPI?",
     "ground_truth": "MIN_TEXT_LENGTH=50 chars (below this, OCR triggers). OCR render DPI=200. TOC extraction: first 20 entries.",
     "contexts": [CTX["pymupdf_parser"]], "category": "factoid", "difficulty": "hard",
     "source_files": ["app/rag/documents.py"]},

    {"id": "F30", "question": "What are the StalenessReview.status possible values?",
     "ground_truth": "pending_review, reviewed_keep, reviewed_archive, auto_archived.",
     "contexts": [CTX["staleness_model"]], "category": "factoid", "difficulty": "medium",
     "source_files": ["app/db/models/staleness.py"]},

    # ========== ARCHITECTURE (25) ==========

    {"id": "A01", "question": "Describe the 3-stage hybrid search pipeline with exact stage details.",
     "ground_truth": "Stage1: retrieve candidates from Qdrant, limit=top_k*3. Stage2: LLM intent classification (INTENT_CLASSIFICATION_PROMPT) → semantic/keyword_lookup/hybrid/phrase_match weights; Redis cache 60s. Stage3: rerank top results at top_k. Default weights (no LLM): dense=0.5, bm25=0.5.",
     "contexts": [CTX["hybrid_search"]], "category": "architecture", "difficulty": "medium",
     "source_files": ["app/services/query_reasoning.py"]},

    {"id": "A02", "question": "How does MultiHopRetriever work and when does it bypass decomposition?",
     "ground_truth": "Decomposes query via DECOMPOSITION_PROMPT into 2-3 sub-questions. Retrieved in parallel with asyncio.gather(). Top 50 merged results reranked against original. Falls back to direct HybridSearchService.search() if <=1 sub-question returned.",
     "contexts": [CTX["multi_hop"]], "category": "architecture", "difficulty": "medium",
     "source_files": ["app/services/query_reasoning.py"]},

    {"id": "A03", "question": "Describe all 5 SYNTHESIS_PROMPT rules and context limits.",
     "ground_truth": "Rules: 1.Direct answer 1-2 sentences. 2.Supporting details. 3.Every claim cites [Source: Document Title]. 4.If context contradicts: 'The documents contain conflicting information about this topic.' 5.If insufficient: 'I don't have enough information to answer this completely.' Plus: include KG entity refs. Context: documents[:8], graph_entities[:5].",
     "contexts": [CTX["synthesis_prompt"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/query_reasoning.py"]},

    {"id": "A04", "question": "What is the Repository-Service-Route pattern?",
     "ground_truth": "Routes validate via Pydantic, call services, return responses. Services contain business logic and orchestrate repos. Repos use db.flush() never db.commit() — auto-commit via get_db_session. Routes never access DB directly.",
     "contexts": [CTX["db_pool"]], "category": "architecture", "difficulty": "medium",
     "source_files": []},

    {"id": "A05", "question": "List the 7 ConsolidationAgent LangGraph nodes in order.",
     "ground_truth": "1.fetch_unindexed_documents 2.batch_extract 3.resolve_entities 4.synthesize_entity_summaries 5.cross_reference 6.run_staleness_check 7.emit_events. Linear edges ending at END. Emits KNOWLEDGE_GRAPH_UPDATED webhook.",
     "contexts": [CTX["consolidation_nodes"]], "category": "architecture", "difficulty": "medium",
     "source_files": ["app/services/agents/consolidation.py"]},

    {"id": "A06", "question": "What is _ResolvableWrapper and why does ConsolidationAgent need it?",
     "ground_truth": "Adapts ExtractedEntity to ResolvableEntity protocol for EntityResolver. Exposes name, entity_type, description, properties without requiring ExtractedEntity to implement the protocol directly — enabling protocol-based DI without inheritance.",
     "contexts": [CTX["consolidation_state"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/agents/consolidation.py"]},

    {"id": "A07", "question": "Describe the full confidence score adjustment logic in DecisionExtractorAgent.",
     "ground_truth": "Base=0.85 from LLM. +0.05 if decided_by entity in KG. +min(0.05, num_linked*0.02) for related_entities. +0.02 if rationale present. +0.03 if options or alternatives present. Final clamped to [0.0, 1.0].",
     "contexts": [CTX["decision_confidence"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/agents/decision_extractor.py"]},

    {"id": "A08", "question": "Write the complete staleness composite scoring formula.",
     "ground_truth": "staleness = age_score*0.40 + contradiction_score*0.30 + freq_score*0.15 + source_score*0.10 + access_score*0.05. age_score=min(1.0, log2(age_days+1)/log2(731)). contradiction_score=1.0 if open conflict else 0.0. freq_score=min(1.0, age_days/(freq*3)) or 0.5 if inactive. source_score=0.5 if inactive else 0.0. access_score=1.0-min(1.0,access/100)*(1-min(1.0,age/365)).",
     "contexts": [CTX["staleness_formula"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/agents/staleness.py"]},

    {"id": "A09", "question": "How does ConflictDetectionAgent use LangGraph interrupt() for HITL?",
     "ground_truth": "conflict_routing node calls interrupt() for high/critical severity. Pauses graph with payload: {type:'conflict_approval', contradictions, severity, question:'Approve creating conflict records and sending alerts?'}. Status='pending_approval'. On approval: goto create_conflict_records, status→'open'. On denial: goto END, status→'dismissed'.",
     "contexts": [CTX["conflict_severity"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "A10", "question": "What alert channels does ConflictAlertService support and when?",
     "ground_truth": "In-app notification: all severities. Slack Block Kit: high/critical only. Email via DefaultEmailService (SMTP): critical only; subject='CRITICAL SEVERITY: Synapse Knowledge Graph Conflict Detected'; email log at /tmp/synapse_emails.log. Outbound webhook event 'conflict.detected': all detected conflicts. Returns True if at least one channel succeeded.",
     "contexts": [CTX["conflict_alerts"]], "category": "architecture", "difficulty": "medium",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "A11", "question": "How does SupervisorAgent.dispatch() log routing decisions to analytics?",
     "ground_truth": "Calls analytics_repo.create_event() with event_type='supervisor.routing_decision' and properties: query_preview (first 100 chars), target_agent, confidence, reasoning, langsmith_project. Requires both analytics_repo and db to be non-None.",
     "contexts": [CTX["supervisor_langsmith"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/agents/supervisor.py"]},

    {"id": "A12", "question": "Describe the OnboardingAgent.generate_path() 4-step process.",
     "ground_truth": "Step1: LLM identifies 3-5 knowledge domains (default fallback: Company Overview, Role Responsibilities, Tools and Systems). Step2: KG entity search limit=3 per domain. Step3: LLM generates OnboardingStep objects with title/query/expected_outcomes/relevant_entities/estimated_minutes. Step4: Surface documents via RetrievalService collection='org_{org_id}_documents', limit=3, excerpt[:300].",
     "contexts": [CTX["onboarding_agent"]], "category": "architecture", "difficulty": "medium",
     "source_files": ["app/services/agents/onboarding.py"]},

    {"id": "A13", "question": "Why does OnboardingAgent use get_retrieval_service_instance()?",
     "ground_truth": "Directly instantiates EmbeddingService, QdrantVectorStore, RerankService, RetrievalService from settings — decoupling from FastAPI's Request/lifespan. Enables use in Celery background workers and unit tests where FastAPI context is unavailable.",
     "contexts": [CTX["onboarding_agent"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/agents/onboarding.py"]},

    {"id": "A14", "question": "How does WebhookDispatcher implement the Redis circuit breaker?",
     "ground_truth": "Redis key 'circuit:{md5(url)}' stores {failures, opened_at}. If opened_at is set and elapsed<300s: skip delivery (circuit open). After MAX_FAILURES=5 consecutive failures: set opened_at (open circuit). After 300s: half-open (allow one attempt). On success: reset failures counter.",
     "contexts": [CTX["webhook_dispatcher"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/webhook_dispatcher.py"]},

    {"id": "A15", "question": "Describe parent-child chunking and how retrieve_with_parent_context works.",
     "ground_truth": "ParentChildChunker creates 2048-char parents (204-char overlap) with 256-char children (32-char overlap). Children store parent_id. retrieve_with_parent_context() fetches child chunks (precision), then expands to parent chunks (richer generation context). prepend_document_context formats: '[Title: X | Author: Y | Date: Z | Summary: W]\n\n{chunk}'.",
     "contexts": [CTX["parent_child_chunking"], CTX["retrieval_rrf"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/rag/documents.py", "app/rag/retrieval.py"]},

    {"id": "A16", "question": "What is knowledge_coverage and how is it computed?",
     "ground_truth": "Ratio of entities with >=3 source documents to total entities in the org. Measures how well-documented the knowledge graph is.",
     "contexts": [CTX["staleness_distribution"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/analytics_service.py"]},

    {"id": "A17", "question": "How does EntityResolver prevent cross-type entity merges?",
     "ground_truth": "Entity type consistency check prevents merging 'person' with 'team' even on exact name match. fuzzy_is_same() also requires same entity_type (Levenshtein distance < 3 AND same type). EntityResolver.with_sentence_transformers() classmethod wires CrossEncoderService.",
     "contexts": [CTX["cross_encoder"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/knowledge_graph/resolver.py"]},

    {"id": "A18", "question": "How does StructlogMiddleware work?",
     "ground_truth": "Generates UUID request_id per request. Binds request_id/method/path/client_ip to structlog contextvars. Logs request start then request end with status_code, duration_ms. Clears context after response. bind_org_context() binds org_id/user_id. JSON in production, pretty in development. PII redaction processor applied.",
     "contexts": [CTX["structlog"]], "category": "architecture", "difficulty": "medium",
     "source_files": ["app/core/logging_config.py"]},

    {"id": "A19", "question": "What is the Qdrant collection naming convention?",
     "ground_truth": "Documents: 'org_{org_id}_documents'. Claims: 'org_{org_id}_claims' (SimilarClaimFinder prefix='org_'). Onboarding surfacing also uses 'org_{org_id}_documents'.",
     "contexts": [CTX["conflict_nodes"], CTX["hybrid_search"]], "category": "architecture", "difficulty": "medium",
     "source_files": []},

    {"id": "A20", "question": "How does EvalService persist results and detect regressions?",
     "ground_truth": "Calls evaluation_repo.get_latest_run() BEFORE creating new run (avoid self-compare). Creates EvaluationRun via create_run(), then EvaluationResult per question via create_result() with category in metrics. Regression = delta < -0.05 between current and previous metric values.",
     "contexts": [CTX["eval_persistence"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/eval_service.py"]},

    {"id": "A21", "question": "What are the INTENT_WEIGHTS for all 4 intent types?",
     "ground_truth": "semantic: dense=0.8, bm25=0.2. keyword_lookup: dense=0.2, bm25=0.8. hybrid: dense=0.5, bm25=0.5. phrase_match: dense=0.4, bm25=0.6. Unknown intent defaults to hybrid (0.5/0.5).",
     "contexts": [CTX["hybrid_search"]], "category": "architecture", "difficulty": "medium",
     "source_files": ["app/services/query_reasoning.py"]},

    {"id": "A22", "question": "List all ConflictAgentState fields.",
     "ground_truth": "messages, new_document_id, new_document_content, organization_id, claims, similar_claims, contradictions, has_contradictions, highest_severity, requires_approval, approval_decision, conflict_ids, alert_sent.",
     "contexts": [CTX["conflict_nodes"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "A23", "question": "List all ConsolidationState fields.",
     "ground_truth": "org_id, documents_to_process (list[UUID]), current_batch, extracted_entities (list[tuple[ExtractedEntity,UUID]]), extracted_relationships (list[tuple[ExtractedRelationship,UUID]]), resolved_entities, new_conflicts, staleness_updates, summary.",
     "contexts": [CTX["consolidation_state"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/agents/consolidation.py"]},

    {"id": "A24", "question": "How does QueryAnalyticsService detect knowledge gaps?",
     "ground_truth": "log_query() checks len(citations)==0 (no answer). If true: creates AnalyticsEvent with event_type='knowledge_gap', properties={'query': query_text}. AnalyticsService clusters zero-result queries (result_count=0) by bag-of-words cosine similarity.",
     "contexts": [CTX["analytics_model"]], "category": "architecture", "difficulty": "hard",
     "source_files": ["app/services/query_reasoning.py"]},

    {"id": "A25", "question": "Describe the 5 routing categories and their descriptions.",
     "ground_truth": "query: factual questions, information seeking, 'how does X work'. conflict: contradiction detection, 'find inconsistencies'. decision: 'what was decided about X', 'who decided'. consolidation: 'summarize what we know about X'. onboarding: getting started, general chat, 'what can Synapse do'.",
     "contexts": [CTX["supervisor_routing"]], "category": "architecture", "difficulty": "easy",
     "source_files": ["app/services/agents/supervisor.py"]},

    # ========== AGENT BEHAVIOR (20) ==========

    {"id": "AB01", "question": "What exact JSON format does ROUTING_PROMPT demand from the LLM?",
     "ground_truth": '{"category": "<query|conflict|decision|consolidation|onboarding>", "confidence": <0.0-1.0>, "reasoning": "<one sentence why>"}. Prompt: If confidence<0.6, use query as fallback.',
     "contexts": [CTX["supervisor_routing"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/agents/supervisor.py"]},

    {"id": "AB02", "question": "What happens when SupervisorAgent's LLM call fails during routing?",
     "ground_truth": "Catches exception, logs warning 'Supervisor routing failed: ... defaulting to query', creates fallback RoutingDecision(category='query', confidence=0.5, reasoning='Routing failed, defaulting to query agent').",
     "contexts": [CTX["supervisor_routing"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/agents/supervisor.py"]},

    {"id": "AB03", "question": "List the 7 LangGraph nodes in ConflictDetectionAgent.",
     "ground_truth": "extract_claims (entry), find_similar_claims, detect_contradictions, score_severity, conflict_routing, create_conflict_records, send_alerts. Checkpointer: MemorySaver(), thread_id=str(document_id).",
     "contexts": [CTX["conflict_nodes"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "AB04", "question": "When does conflict_routing go to END without creating records?",
     "ground_truth": "If has_contradictions=False → Command(goto=END) immediately. If HITL triggered and human denies → goto END, status='dismissed'.",
     "contexts": [CTX["conflict_severity"]], "category": "agent_behavior", "difficulty": "hard",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "AB05", "question": "Which contradiction types are stored as conflict records?",
     "ground_truth": "CONTRADICTION, PARTIAL, TEMPORAL are stored. NO_CONFLICT and INSUFFICIENT are ignored — no record created.",
     "contexts": [CTX["conflict_contradiction_types"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "AB06", "question": "How does SeverityScorer determine the highest severity?",
     "ground_truth": "Checks in order CRITICAL → HIGH → MEDIUM; returns first match found. Returns LOW if no contradictions exist or none exceed low severity.",
     "contexts": [CTX["conflict_severity"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "AB07", "question": "What fields does CLAIM_EXTRACTION_PROMPT ask for?",
     "ground_truth": "For each claim: claim (one-sentence statement), subject (entity it's about), predicate (what is claimed), certainty (definitive/tentative/ambiguous). Returns JSON array.",
     "contexts": [CTX["conflict_nodes"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "AB08", "question": "What text does SimilarClaimFinder embed for each claim search?",
     "ground_truth": "Embeds the string '{subject}: {predicate}' (claim subject and predicate concatenated with ': ').",
     "contexts": [CTX["conflict_nodes"]], "category": "agent_behavior", "difficulty": "hard",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "AB09", "question": "How does DecisionExtractorAgent link the 'decided_by' field to the KG?",
     "ground_truth": "Calls _link_entity(dec.decided_by, organization_id) which searches GraphEntity by name in the org. If found, stores UUID as decided_by_entity_id and boosts confidence by +0.05.",
     "contexts": [CTX["decision_confidence"]], "category": "agent_behavior", "difficulty": "hard",
     "source_files": ["app/services/agents/decision_extractor.py"]},

    {"id": "AB10", "question": "What webhook event does DecisionExtractorAgent dispatch?",
     "ground_truth": "WebhookEventType.DECISION_CREATED ('decision.created') via WebhookDispatcher(webhook_service).",
     "contexts": [CTX["webhook_dispatcher"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/agents/decision_extractor.py"]},

    {"id": "AB11", "question": "What does ENTITY_SUMMARY_PROMPT ask for?",
     "ground_truth": "A 'high-quality, concise description (2-3 sentences)' synthesized from Entity Name, Entity Type, and Context (descriptions/properties from various documents).",
     "contexts": [CTX["consolidation_nodes"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/agents/consolidation.py"]},

    {"id": "AB12", "question": "What does StalenessAgent emit when creating a new review record?",
     "ground_truth": "WebhookEventType.STALENESS_FLAGGED with payload: {org_id, resource_type, resource_id, resource_title, staleness_score}. Only newly created records trigger webhook — updates do NOT.",
     "contexts": [CTX["staleness_distribution"]], "category": "agent_behavior", "difficulty": "hard",
     "source_files": ["app/services/agents/staleness.py"]},

    {"id": "AB13", "question": "What is the DECOMPOSITION_PROMPT and how are sub-questions filtered?",
     "ground_truth": "Prompt: 'Break this complex question into 2-3 independent sub-questions. Each answerable from a single document. Original: {query}. Sub-questions (one per line):'. Filter: keeps lines ending with '?' OR len>10.",
     "contexts": [CTX["multi_hop"]], "category": "agent_behavior", "difficulty": "hard",
     "source_files": ["app/services/query_reasoning.py"]},

    {"id": "AB14", "question": "How does AnswerSynthesizer format the context block?",
     "ground_truth": "Graph entities (up to 5): '--- Related Knowledge Graph Entities ---\\nEntity: {name} ({type}): {description}'. Documents (up to 8): '--- Document {i}: [{source_type}] {title} ---\\n{content}'. Citations excerpt [:200].",
     "contexts": [CTX["synthesis_prompt"]], "category": "agent_behavior", "difficulty": "hard",
     "source_files": ["app/services/query_reasoning.py"]},

    {"id": "AB15", "question": "What does CONTRADICTION_PROMPT ask the LLM to return?",
     "ground_truth": "JSON: {type (CONTRADICTION/PARTIAL/TEMPORAL/NO_CONFLICT/INSUFFICIENT), explanation (1-2 sentences), severity (low/medium/high/critical), resolution_suggestion (1 sentence)}.",
     "contexts": [CTX["conflict_contradiction_types"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "AB16", "question": "How does CrossEncoderService.fuzzy_is_same work?",
     "ground_truth": "Uses rapidfuzz.distance.Levenshtein.distance. Returns True if distance < threshold (default 3) AND same entity_type. Different types → False regardless of edit distance.",
     "contexts": [CTX["cross_encoder"]], "category": "agent_behavior", "difficulty": "hard",
     "source_files": ["app/services/knowledge_graph/cross_encoder.py"]},

    {"id": "AB17", "question": "What does EvalService do when answer_fn raises an exception for a question?",
     "ground_truth": "Catches per-question with logger.error (exc_info=True). Result becomes {answer:'', contexts:[], latency_ms:0}. Run continues — never aborted.",
     "contexts": [CTX["eval_thresholds"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/eval_service.py"]},

    {"id": "AB18", "question": "How does EvalService detect regression vs previous run?",
     "ground_truth": "Loads previous run via get_latest_run() BEFORE creating new run. Calls _detect_regressions(current, previous). Regression flagged if delta=current-previous < REGRESSION_DELTA (-0.05). Returns list with metric, current, previous, delta, threshold.",
     "contexts": [CTX["eval_persistence"]], "category": "agent_behavior", "difficulty": "hard",
     "source_files": ["app/services/eval_service.py"]},

    {"id": "AB19", "question": "What env vars does EvalService check for the commit hash?",
     "ground_truth": "os.getenv('GIT_COMMIT_SHA') first, then os.getenv('GITHUB_SHA'). First non-None wins.",
     "contexts": [CTX["eval_thresholds"]], "category": "agent_behavior", "difficulty": "medium",
     "source_files": ["app/services/eval_service.py"]},

    {"id": "AB20", "question": "How does StalenessAgent compute access_count_30d for entities?",
     "ground_truth": "Queries SearchQueryLog for rows in last 30 days where query_text ILIKE '%{entity.name}%' and organization_id matches. Count of matching rows = access_count_30d.",
     "contexts": [CTX["staleness_formula"]], "category": "agent_behavior", "difficulty": "hard",
     "source_files": ["app/services/agents/staleness.py"]},

    # ========== SECURITY & RBAC (10) ==========

    {"id": "SR01", "question": "Which roles can read connector information?",
     "ground_truth": "connector.read requires member, admin, or owner. Viewers are explicitly EXCLUDED — unlike most read permissions.",
     "contexts": [CTX["rbac_matrix"]], "category": "security_rbac", "difficulty": "medium",
     "source_files": ["app/core/permissions.py"]},

    {"id": "SR02", "question": "Which roles can access eval endpoints?",
     "ground_truth": "(eval, read) and (eval, create) both require admin or owner. Viewer and member cannot access eval.",
     "contexts": [CTX["rbac_matrix"]], "category": "security_rbac", "difficulty": "medium",
     "source_files": ["app/core/permissions.py"]},

    {"id": "SR03", "question": "Which role is required to trigger a connector sync?",
     "ground_truth": "(connector, trigger_sync) requires admin or owner.",
     "contexts": [CTX["rbac_matrix"]], "category": "security_rbac", "difficulty": "easy",
     "source_files": ["app/core/permissions.py"]},

    {"id": "SR04", "question": "What HTTP status code does require_permission() raise?",
     "ground_truth": "HTTPException with status 403 (Forbidden). Calls get_user_org_role() to get role from OrganizationMember, then has_permission() to check PERMISSION_MATRIX.",
     "contexts": [CTX["rbac_matrix"]], "category": "security_rbac", "difficulty": "easy",
     "source_files": ["app/core/permissions.py"]},

    {"id": "SR05", "question": "What happens when TOKEN_ENCRYPTION_KEY is empty in production?",
     "ground_truth": "Logs error: 'TOKEN_ENCRYPTION_KEY is empty in production! Generating a temporary key. Tokens encrypted with this key will be lost on restart.' Ephemeral Fernet key generated. Must be valid 32-byte base64 Fernet key.",
     "contexts": [CTX["token_encryption"]], "category": "security_rbac", "difficulty": "medium",
     "source_files": ["app/core/config.py"]},

    {"id": "SR06", "question": "Which roles can merge knowledge graph entities?",
     "ground_truth": "(knowledge_graph, merge) requires admin or owner. Member can create/update KG but NOT merge.",
     "contexts": [CTX["rbac_matrix"]], "category": "security_rbac", "difficulty": "medium",
     "source_files": ["app/core/permissions.py"]},

    {"id": "SR07", "question": "What SECRET_KEY validation runs in production?",
     "ground_truth": "Must be >=32 chars. If equals 'change-me-in-production-use-openssl-rand-hex-32' in ENVIRONMENT='production': raises ValueError 'SECRET_KEY must be changed in production!'",
     "contexts": [CTX["auth_jwt"]], "category": "security_rbac", "difficulty": "medium",
     "source_files": ["app/core/config.py"]},

    {"id": "SR08", "question": "Can a viewer resolve or approve a conflict?",
     "ground_truth": "No. (conflict, resolve) and (conflict, approve) both require admin or owner. Viewer can only read conflicts.",
     "contexts": [CTX["rbac_matrix"]], "category": "security_rbac", "difficulty": "easy",
     "source_files": ["app/core/permissions.py"]},

    {"id": "SR09", "question": "What CORS validation applies in production?",
     "ground_truth": "If CORS_ORIGINS contains '*' and ENVIRONMENT='production': raises ValueError 'CORS_ORIGINS cannot contain * in production!' Default origins: localhost:3000 and localhost:8080.",
     "contexts": [CTX["cors_s3"]], "category": "security_rbac", "difficulty": "medium",
     "source_files": ["app/core/config.py"]},

    {"id": "SR10", "question": "Which roles can delete or archive an organization?",
     "ground_truth": "(organization, delete) and (organization, archive) both require owner only. (organization, update) requires admin or owner.",
     "contexts": [CTX["rbac_matrix"]], "category": "security_rbac", "difficulty": "easy",
     "source_files": ["app/core/permissions.py"]},

    # ========== ADVERSARIAL (15) ==========

    {"id": "ADV01", "question": "Is Synapse compatible with MySQL or SQLite?",
     "ground_truth": "No. DATABASE_URL is 'postgresql+asyncpg://...'. PostgreSQL-specific features (PG_UUID, JSON operators, array columns, full-text search) make it non-portable.",
     "contexts": [CTX["no_mysql"]], "category": "adversarial", "difficulty": "easy",
     "source_files": []},

    {"id": "ADV02", "question": "Does Synapse provide a GraphQL API?",
     "ground_truth": "No. Synapse uses REST API via FastAPI at /api/v1. No GraphQL schema or endpoint exists.",
     "contexts": [CTX["no_graphql"]], "category": "adversarial", "difficulty": "easy",
     "source_files": []},

    {"id": "ADV03", "question": "Can Synapse be deployed without Docker?",
     "ground_truth": "No. PostgreSQL, Redis, and Qdrant require Docker. The FastAPI app server can run outside Docker, but infrastructure dependencies require containers.",
     "contexts": [CTX["no_mysql"]], "category": "adversarial", "difficulty": "easy",
     "source_files": []},

    {"id": "ADV04", "question": "Is there a mobile app for Synapse?",
     "ground_truth": "No. Synapse has a Next.js 15 web frontend only. No React Native or mobile application.",
     "contexts": [CTX["cors_s3"]], "category": "adversarial", "difficulty": "easy",
     "source_files": []},

    {"id": "ADV05", "question": "Can a 'member' role merge knowledge graph entities?",
     "ground_truth": "No. (knowledge_graph, merge) requires admin or owner. Members can only create and update KG entries.",
     "contexts": [CTX["rbac_matrix"]], "category": "adversarial", "difficulty": "medium",
     "source_files": ["app/core/permissions.py"]},

    {"id": "ADV06", "question": "Does ConflictDetectionAgent store NO_CONFLICT type contradictions?",
     "ground_truth": "No. Only CONTRADICTION, PARTIAL, TEMPORAL are stored. NO_CONFLICT and INSUFFICIENT are completely ignored.",
     "contexts": [CTX["conflict_contradiction_types"]], "category": "adversarial", "difficulty": "medium",
     "source_files": ["app/services/agents/conflict_detection.py"]},

    {"id": "ADV07", "question": "Does the webhook circuit breaker fully reset after RESET_TIMEOUT_SECONDS?",
     "ground_truth": "No. It enters 'half-open' state — allows one delivery attempt. Only successful delivery resets the failures counter. Failed attempt re-opens the circuit.",
     "contexts": [CTX["webhook_dispatcher"]], "category": "adversarial", "difficulty": "hard",
     "source_files": ["app/services/webhook_dispatcher.py"]},

    {"id": "ADV08", "question": "Does MultiHopRetriever always decompose queries into sub-questions?",
     "ground_truth": "No. If LLM returns <=1 sub-question, falls back to direct HybridSearchService.search() without decomposition.",
     "contexts": [CTX["multi_hop"]], "category": "adversarial", "difficulty": "medium",
     "source_files": ["app/services/query_reasoning.py"]},

    {"id": "ADV09", "question": "Does StalenessAgent send webhooks when updating existing review records?",
     "ground_truth": "No. STALENESS_FLAGGED webhook only emitted when CREATING new StalenessReview records. Updates to existing pending_review records do NOT trigger webhooks.",
     "contexts": [CTX["staleness_distribution"]], "category": "adversarial", "difficulty": "hard",
     "source_files": ["app/services/agents/staleness.py"]},

    {"id": "ADV10", "question": "Can DecisionExtractorAgent run without a database session?",
     "ground_truth": "Yes, in fallback mode. If db=None or organization_id=None: extracts decisions, returns as dicts WITHOUT deduplication, entity linking, or confidence adjustment. Supports unit testing and batch ingestion.",
     "contexts": [CTX["decision_extractor"]], "category": "adversarial", "difficulty": "medium",
     "source_files": ["app/services/agents/decision_extractor.py"]},

    {"id": "ADV11", "question": "Does SYNTHESIS_PROMPT allow the assistant to make claims without citations?",
     "ground_truth": "No. Rule 3 mandates: 'Every factual claim MUST include a citation: [Source: Document Title]'. Rule 5 says if context is insufficient: 'I don't have enough information.' It answers ONLY from provided context.",
     "contexts": [CTX["synthesis_prompt"]], "category": "adversarial", "difficulty": "medium",
     "source_files": ["app/services/query_reasoning.py"]},

    {"id": "ADV12", "question": "Can a person and team entity be merged if they have the same name?",
     "ground_truth": "No. EntityResolver has explicit type consistency check preventing person-team merges. fuzzy_is_same() also requires same entity_type — different types return False regardless of name similarity.",
     "contexts": [CTX["cross_encoder"]], "category": "adversarial", "difficulty": "medium",
     "source_files": ["app/services/knowledge_graph/resolver.py"]},

    {"id": "ADV13", "question": "Is TOKEN_ENCRYPTION_KEY auto-generated permanently if missing?",
     "ground_truth": "No. Ephemeral Fernet key generated at startup but NOT persisted. Tokens encrypted with it are LOST on restart since a new key is generated each time. Error condition in production.",
     "contexts": [CTX["token_encryption"]], "category": "adversarial", "difficulty": "medium",
     "source_files": ["app/core/config.py"]},

    {"id": "ADV14", "question": "Does EvalService abort the run if one question's answer_fn fails?",
     "ground_truth": "No. Exceptions caught per-question. Failed question gets answer='', contexts=[], latency_ms=0. Run continues for all remaining questions.",
     "contexts": [CTX["eval_thresholds"]], "category": "adversarial", "difficulty": "medium",
     "source_files": ["app/services/eval_service.py"]},

    {"id": "ADV15", "question": "Does HybridSearchService always classify intent for every query?",
     "ground_truth": "No. Intent classification only runs if self.llm is set. If llm=None, defaults to dense=0.5, bm25=0.5 without LLM call. Classification failures also default to hybrid (0.5/0.5).",
     "contexts": [CTX["hybrid_search"]], "category": "adversarial", "difficulty": "hard",
     "source_files": ["app/services/query_reasoning.py"]},
]

# Integrity assertions
_COUNTS: dict[str, int] = {}
for _e in GOLDEN_DATASET_V2:
    _COUNTS[_e["category"]] = _COUNTS.get(_e["category"], 0) + 1

assert len(GOLDEN_DATASET_V2) == 100, f"Expected 100, got {len(GOLDEN_DATASET_V2)}"
assert _COUNTS.get("factoid") == 30
assert _COUNTS.get("architecture") == 25
assert _COUNTS.get("agent_behavior") == 20
assert _COUNTS.get("security_rbac") == 10
assert _COUNTS.get("adversarial") == 15

# Backwards-compatible alias used by eval_service.py
GOLDEN_DATASET = GOLDEN_DATASET_V2
