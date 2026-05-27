"""Application configuration using Pydantic BaseSettings."""
# ruff: noqa: I001 - Imports structured for Jinja2 template conditionals

from pathlib import Path
from typing import Literal

from pydantic import computed_field, field_validator, ValidationInfo
from pydantic_settings import BaseSettings, SettingsConfigDict


def find_env_file() -> Path | None:
    """Find .env file in current or parent directories."""
    current = Path.cwd()
    for path in [current, current.parent]:
        env_file = path / ".env"
        if env_file.exists():
            return env_file
    return None


class Settings(BaseSettings):
    """Application settings."""

    model_config = SettingsConfigDict(
        env_file=find_env_file(),
        env_ignore_empty=True,
        extra="ignore",
    )

    # === Project ===
    PROJECT_NAME: str = "synapse"
    API_V1_STR: str = "/api/v1"
    DEBUG: bool = False
    ENVIRONMENT: Literal["development", "local", "staging", "production"] = "local"
    TIMEZONE: str = "UTC"  # IANA timezone (e.g. "UTC", "Europe/Warsaw", "America/New_York")
    MODELS_CACHE_DIR: Path = Path("./models_cache")
    MEDIA_DIR: Path = Path("./media")
    MAX_UPLOAD_SIZE_MB: int = 50  # Max file upload size in MB

    # === Logfire ===
    LOGFIRE_TOKEN: str | None = None
    LOGFIRE_SERVICE_NAME: str = "synapse"
    LOGFIRE_ENVIRONMENT: str = "development"

    # === Database (PostgreSQL async) ===
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = ""
    POSTGRES_DB: str = "synapse"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def DATABASE_URL(self) -> str:
        """Build async PostgreSQL connection URL."""
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def DATABASE_URL_SYNC(self) -> str:
        """Build sync PostgreSQL connection URL (for Alembic)."""
        return (
            f"postgresql://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # Pool configuration
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 30

    # === Token Encryption ===
    TOKEN_ENCRYPTION_KEY: str = ""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def fernet_key(self) -> bytes:
        """Validate or generate a Fernet key for token encryption."""
        from cryptography.fernet import Fernet
        import logging

        if not self.TOKEN_ENCRYPTION_KEY:
            # Generate a temporary key for local dev if not set
            key = Fernet.generate_key()
            env = getattr(self, "ENVIRONMENT", "local")
            if env == "production":
                logging.getLogger(__name__).error(
                    "TOKEN_ENCRYPTION_KEY is empty in production! Generating a temporary key. "
                    "Tokens encrypted with this key will be lost on restart."
                )
            else:
                logging.getLogger(__name__).warning(
                    "TOKEN_ENCRYPTION_KEY not set, using ephemeral generated key."
                )
            return key
        
        try:
            # Test if it's a valid Fernet key
            key_bytes = self.TOKEN_ENCRYPTION_KEY.encode() if isinstance(self.TOKEN_ENCRYPTION_KEY, str) else self.TOKEN_ENCRYPTION_KEY
            Fernet(key_bytes)
            return key_bytes
        except Exception as exc:
            raise ValueError(f"Invalid TOKEN_ENCRYPTION_KEY: must be a valid 32-byte base64 Fernet key. {exc}")

    # === Auth (SECRET_KEY for JWT/Session/Admin) ===
    SECRET_KEY: str = "change-me-in-production-use-openssl-rand-hex-32"

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, v: str, info: ValidationInfo) -> str:
        """Validate SECRET_KEY is secure in production."""
        if len(v) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters long")
        # Get environment from values if available
        env = info.data.get("ENVIRONMENT", "local") if info.data else "local"
        if v == "change-me-in-production-use-openssl-rand-hex-32" and env == "production":
            raise ValueError(
                "SECRET_KEY must be changed in production! "
                "Generate a secure key with: openssl rand -hex 32"
            )
        return v

    # === JWT Settings ===
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30  # 30 minutes
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    ALGORITHM: str = "HS256"

    # === Auth (API Key) ===
    API_KEY: str = "change-me-in-production"
    API_KEY_HEADER: str = "X-API-Key"

    @field_validator("API_KEY")
    @classmethod
    def validate_api_key(cls, v: str, info: ValidationInfo) -> str:
        """Validate API_KEY is set in production."""
        env = info.data.get("ENVIRONMENT", "local") if info.data else "local"
        if v == "change-me-in-production" and env == "production":
            raise ValueError(
                "API_KEY must be changed in production! "
                "Generate a secure key with: openssl rand -hex 32"
            )
        return v

    # === Redis ===
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str | None = None
    REDIS_DB: int = 0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def REDIS_URL(self) -> str:
        """Build Redis connection URL."""
        if self.REDIS_PASSWORD:
            return f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    # === Rate Limiting ===
    RATE_LIMIT_REQUESTS: int = 100
    RATE_LIMIT_PERIOD: int = 60  # seconds

    # === Celery ===
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/0"

    # === Sentry ===
    SENTRY_DSN: str | None = None

    # === Prometheus ===
    PROMETHEUS_METRICS_PATH: str = "/metrics"
    PROMETHEUS_INCLUDE_IN_SCHEMA: bool = False

    # === File Storage (S3/MinIO) ===
    S3_ENDPOINT: str | None = None
    S3_ACCESS_KEY: str = ""
    S3_SECRET_KEY: str = ""
    S3_BUCKET: str = "synapse"
    S3_REGION: str = "us-east-1"

    # === Connector OAuth Credentials ===
    # Configure OAuth apps at each provider's developer portal to get client_id/secret

    # Notion: https://developers.notion.com/docs/authorization
    NOTION_CLIENT_ID: str = ""
    NOTION_CLIENT_SECRET: str = ""

    # Slack: https://api.slack.com/apps
    SLACK_CLIENT_ID: str = ""
    SLACK_CLIENT_SECRET: str = ""

    # GitHub: https://github.com/settings/developers
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""

    # Google Drive: https://console.cloud.google.com/apis/credentials
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""

    # Confluence/Atlassian: https://developer.atlassian.com/console/myapps/
    CONFLUENCE_CLIENT_ID: str = ""
    CONFLUENCE_CLIENT_SECRET: str = ""

    # Jira/Atlassian: https://developer.atlassian.com/console/myapps/
    JIRA_CLIENT_ID: str = ""
    JIRA_CLIENT_SECRET: str = ""

    # === AI / LLM Provider ===
    LLM_PROVIDER: str = "openai"  # openai, groq, gemini, openrouter
    AI_MODEL: str = "gpt-4.1-mini"  # Provider-specific — see AI_AVAILABLE_MODELS
    AI_TEMPERATURE: float = 0.7
    AI_FRAMEWORK: str = "langgraph"
    AI_MAX_ITERATIONS: int = 25  # Max ReAct loop iterations (prevents runaway)
    AI_GRAPH_TIMEOUT: float = 120.0  # Max seconds per graph execution
    AI_CHEAP_MODEL: str = "gpt-4o-mini"  # Cheap model for routing/intent classification
    AI_CONFIDENCE_THRESHOLD: float = 0.6  # Minimum confidence for supervisor routing
    AI_RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"  # Model for result reranking
    HITL_ENABLED: bool = True  # Human-in-the-loop gates for destructive operations

    # Provider-specific API keys (only the one matching LLM_PROVIDER needs to be set)
    OPENAI_API_KEY: str = ""
    GROQ_API_KEY: str = ""
    GEMINI_API_KEY: str = ""
    OPENROUTER_API_KEY: str = ""

    AI_AVAILABLE_MODELS: list[str] = [
        # OpenAI
        "gpt-5.4",
        "gpt-5.4-mini",
        "gpt-5.4-nano",
        "gpt-5-mini",
        "gpt-5-nano",
        "gpt-5",
        "gpt-5.1",
        "gpt-5.2",
        "o4-mini",
        "o3",
        "o3-mini",
        "gpt-4.1-mini",
        "gpt-4.1",
        "gpt-4.1-nano",
        "gpt-4o",
        "gpt-4o-mini",
        # Groq (free, fast inference)
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "mixtral-8x7b-32768",
        "deepseek-r1-distill-llama-70b",
        # Google Gemini (free tier)
        "gemini-2.0-flash",
        "gemini-2.0-flash-lite",
        "gemini-1.5-flash",
        # OpenRouter (any model ID)
        "openai/gpt-4o-mini",
        "mistralai/mistral-7b-instruct:free",
    ]

    # === LangSmith Observability ===
    LANGCHAIN_TRACING_V2: bool = True
    LANGCHAIN_API_KEY: str | None = None
    LANGCHAIN_PROJECT: str = "synapse"
    LANGCHAIN_ENDPOINT: str = "https://api.smith.langchain.com"

    # === RAG (Retrieval Augmented Generation) ===
    # Vector Database (Qdrant)
    QDRANT_HOST: str = "localhost"
    QDRANT_PORT: int = 6333
    QDRANT_API_KEY: str = ""

    # Embeddings
    EMBEDDING_PROVIDER: str = "gemini"  # openai, gemini, or ollama
    EMBEDDING_MODEL: str = "text-embedding-004"

    # Chunking
    RAG_CHUNK_SIZE: int = 512
    RAG_CHUNK_OVERLAP: int = 50

    # Retrieval
    RAG_DEFAULT_COLLECTION: str = "documents"
    RAG_TOP_K: int = 10
    RAG_CHUNKING_STRATEGY: str = "recursive"  # recursive, markdown, or fixed
    RAG_HYBRID_SEARCH: bool = False  # Enable BM25 + vector hybrid search
    RAG_ENABLE_OCR: bool = False  # OCR fallback for scanned PDFs (requires tesseract)

    # Reranker
    RERANKER_PROVIDER: str = "cross-encoder"  # cohere or cross-encoder
    RERANKER_MODEL: str = "BAAI/bge-reranker-v2-m3"
    COHERE_API_KEY: str = ""
    RERANKER_BATCH_SIZE: int = 32  # Batch size for cross-encoder scoring
    # HuggingFace token (optional, for unthrottled model downloads)
    HF_TOKEN: str = ""

    # === Caching (Embedding & Search) ===
    RAG_ENABLE_EMBEDDING_CACHE: bool = True
    RAG_ENABLE_SEARCH_CACHE: bool = True
    RAG_ENABLE_RERANKER_CACHE: bool = True
    RAG_CACHE_TTL_EMBEDDING: int = 86400  # 24h — embeddings never change
    RAG_CACHE_TTL_SEARCH: int = 300  # 5min — short-lived for repeated queries
    RAG_CACHE_LRU_EMBEDDING_SIZE: int = 10000
    RAG_CACHE_LRU_SEARCH_SIZE: int = 1000
    RAG_CACHE_LRU_RERANKER_SIZE: int = 500

    # === Query Transformation ===
    RAG_ENABLE_HYDE: bool = False  # Hypothetical Document Embedding (experimental)
    RAG_HYDE_CONFIDENCE_THRESHOLD: float = 0.8  # Only apply HyDE when intent confidence < this

    # === MMR Diversity ===
    RAG_ENABLE_MMR: bool = False  # Maximum Marginal Relevance diversity reranking
    RAG_MMR_LAMBDA: float = 0.7  # 0=full diversity, 1=full relevance

    # === Query Guardrails ===
    RAG_MAX_QUERY_LENGTH: int = 500  # Max query characters
    RAG_MAX_INPUT_TOKENS: int = 4000  # Token budget for query + context
    RAG_RATE_LIMIT_QUERIES: int = 60  # Max queries per minute per org
    RAG_MULTI_HOP_MAX_QUESTIONS: int = 3  # Max sub-questions for multi-hop

    # === Context Compression ===
    RAG_ENABLE_CONTEXT_COMPRESSION: bool = False  # LLM-based compression of retrieved docs

    # === Parent-Child Chunking ===
    RAG_ENABLE_PARENT_CHILD_CHUNKING: bool = False
    RAG_PARENT_CHUNK_SIZE: int = 2048
    RAG_CHILD_CHUNK_SIZE: int = 256

    # === Embedding Batching ===
    AI_EMBEDDING_BATCH_SIZE: int = 20  # Batch size for embedding API calls

    # === Cost Tracking ===
    RAG_COST_PER_1K_INPUT_TOKENS: float = 0.0025  # $ per 1k input tokens (gpt-4o-mini)
    RAG_COST_PER_1K_OUTPUT_TOKENS: float = 0.01  # $ per 1k output tokens
    RAG_COST_PER_1K_EMBEDDING_TOKENS: float = 0.00002  # $ per 1k embedding tokens (3-small)

    # === Knowledge Graph Extractor ===
    # Chunking strategy: full, sample, or progressive
    KG_CHUNKING_STRATEGY: str = "full"
    # Max chunks for sample mode (0 = unlimited in full mode)
    KG_MAX_CHUNKS: int = 0
    # Paragraphs per chunk group
    KG_PARAGRAPHS_PER_CHUNK: int = 3
    # Max concurrent extraction requests
    KG_MAX_CONCURRENT: int = 3
    # Model override for extraction (empty = use AI_MODEL)
    KG_EXTRACTOR_MODEL: str = ""
    # Provider override for extraction LLM (empty = use LLM_PROVIDER)
    KG_EXTRACTION_PROVIDER: str = ""
    # Max tokens per extraction response
    KG_EXTRACTOR_TOKEN_LIMIT: int = 4096
    # Max validation retry attempts per chunk
    KG_EXTRACTION_MAX_RETRIES: int = 2
    # Cache TTL for extraction results (seconds, 0 = disabled)
    KG_CACHE_TTL: int = 86400
    # Enable extraction result cache
    KG_ENABLE_CACHE: bool = True
    # Human-in-the-loop gates for extraction
    KG_HITL_ENABLED: bool = True
    # Reranker model override for KG-enhanced search
    KG_RERANKER_MODEL: str = ""
    # Default entity types (comma-separated, used fallback when no org config)
    KG_DEFAULT_ENTITY_TYPES: str = "person,project,product,decision,technology,team,document,concept,meeting,process,system,api_endpoint,repository,ticket,customer"
    # Default relationship types (comma-separated)
    KG_DEFAULT_RELATIONSHIP_TYPES: str = "works_on,leads,decided_by,mentions,uses,depends_on,contradicts,supersedes,related_to,owns,implements,documents,assigned_to,part_of"
    # Retry config for LLM calls
    KG_RETRY_MAX_ATTEMPTS: int = 3
    KG_RETRY_BACKOFF_FACTOR: float = 2.0
    # Cost tracking for extraction
    KG_COST_PER_1K_INPUT_TOKENS: float = 0.0025
    KG_COST_PER_1K_OUTPUT_TOKENS: float = 0.01

    # === Knowledge Graph Resolver ===
    # Enable/disable resolver
    KG_RESOLVER_ENABLED: bool = True
    # Embedding search score threshold (0-1)
    KG_RESOLVER_EMBEDDING_SCORE_THRESHOLD: float = 0.7
    # Max candidates returned from embedding search
    KG_RESOLVER_MAX_CANDIDATES: int = 10
    # Model override for resolver LLM verification (empty = use AI_MODEL)
    KG_RESOLVER_MODEL: str = ""
    # Provider override for resolver LLM (empty = use LLM_PROVIDER)
    KG_RESOLVER_PROVIDER: str = ""
    # Cross-encoder enabled flag
    KG_RESOLVER_ENABLE_CROSS_ENCODER: bool = True
    # Cross-encoder score threshold (0-1)
    KG_RESOLVER_CROSS_ENCODER_THRESHOLD: float = 0.85
    # LLM verification threshold — if top candidate score >= this, skip LLM
    KG_RESOLVER_LLM_SKIP_THRESHOLD: float = 0.95
    # Heuristic merge threshold (no LLM)
    KG_RESOLVER_HEURISTIC_MERGE_THRESHOLD: float = 0.85
    # Heuristic alias threshold (no LLM)
    KG_RESOLVER_HEURISTIC_ALIAS_THRESHOLD: float = 0.70
    # Batch resolution batch size
    KG_RESOLVER_BATCH_SIZE: int = 10
    # Batch LLM verification — max candidates per batch LLM call
    KG_RESOLVER_LLM_BATCH_SIZE: int = 5
    # Fuzzy pre-filter — max Levenshtein distance for exact-match shortcut
    KG_RESOLVER_FUZZY_MAX_EDIT_DISTANCE: int = 2
    # Cache TTL for embedding vectors (seconds, 0 = disabled)
    KG_RESOLVER_CACHE_TTL_EMBEDDING: int = 86400
    # Cache TTL for cross-encoder scores (seconds, 0 = disabled)
    KG_RESOLVER_CACHE_TTL_CROSS_ENCODER: int = 3600
    # Cache TTL for resolution results (seconds, 0 = disabled)
    KG_RESOLVER_CACHE_TTL_RESOLUTION: int = 300
    # Enable resolver caching
    KG_RESOLVER_ENABLE_CACHE: bool = True
    # Entity collection name template (uses str.format with org_id)
    KG_RESOLVER_COLLECTION_TEMPLATE: str = "org_{org_id}_entities"
    # Maximum concurrent LLM calls in batch
    KG_RESOLVER_MAX_CONCURRENT_LLM: int = 3
    # Confidence calibration history size
    KG_RESOLVER_CALIBRATION_HISTORY_SIZE: int = 1000
    # Enable type compatibility matrix enforcement
    KG_RESOLVER_ENABLE_TYPE_MATRIX: bool = True

    # === Knowledge Graph Builder ===
    # Chunks per LLM extraction call
    KG_BUILDER_BATCH_SIZE: int = 5
    # Max concurrent extractions for parallel processing
    KG_BUILDER_MAX_CONCURRENT_EXTRACTIONS: int = 3
    # Max concurrent resolution tasks
    KG_BUILDER_MAX_CONCURRENT_RESOLUTION: int = 5
    # HITL gates for destructive merge/alias operations
    KG_BUILDER_HITL_ENABLED: bool = True
    # Skip re-extraction when document content_hash matches last processed hash
    KG_BUILDER_CONTENT_HASH_SKIP: bool = True
    # Relationship page size for paginated queries in description synthesis
    KG_BUILDER_RELATIONSHIP_PAGE_SIZE: int = 500
    # Max pages for relationship queries (safety limit)
    KG_BUILDER_RELATIONSHIP_MAX_PAGES: int = 10
    # Small document threshold (paragraphs) — below this use single-batch extraction
    KG_BUILDER_SMALL_DOC_PARAGRAPH_THRESHOLD: int = 6
    # Idempotency key TTL (seconds, 0 = disabled)
    KG_BUILDER_IDEMPOTENCY_TTL: int = 86400
    # Model override for builder LLM extraction (empty = use AI_MODEL)
    KG_BUILDER_EXTRACTION_MODEL: str = ""
    # Provider override for builder extraction LLM (empty = use LLM_PROVIDER)
    KG_BUILDER_EXTRACTION_PROVIDER: str = ""
    # Enable per-document step progress tracking
    KG_BUILDER_PROGRESS_TRACKING: bool = True

    # === Knowledge Graph Querier ===
    # Enable Redis caching for querier results
    KG_QUERIER_ENABLE_CACHE: bool = True
    # Cache TTL for subgraph queries (seconds)
    KG_QUERIER_CACHE_TTL_SUBGRAPH: int = 300
    # Cache TTL for entity detail (seconds)
    KG_QUERIER_CACHE_TTL_ENTITY: int = 600
    # Max entities to process in a natural language query
    KG_QUERIER_NL_MAX_ENTITIES: int = 5
    # Default traversal depth for neighbor queries
    KG_QUERIER_DEFAULT_DEPTH: int = 2
    # Maximum traversal depth (safety limit)
    KG_QUERIER_MAX_DEPTH: int = 10
    # Default pagination limit for neighbor/subgraph results
    KG_QUERIER_DEFAULT_LIMIT: int = 50
    # Maximum pagination limit (safety cap)
    KG_QUERIER_MAX_LIMIT: int = 500
    # Default limit for path-finding max depth
    KG_QUERIER_PATH_MAX_DEPTH: int = 5
    # Enable Prometheus metrics for querier
    KG_QUERIER_ENABLE_METRICS: bool = True
    # Decision graph max CTE recursion depth
    KG_QUERIER_DECISION_MAX_DEPTH: int = 4

    # === SMTP (Email Alerts) ===
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "alerts@synapse.ai"
    SMTP_STARTTLS: bool = True

    # === Knowledge Graph Conflict Detection ===
    # Model override for conflict detection LLM (empty = use AI_MODEL)
    KG_CONFLICT_MODEL: str = ""
    # Provider override for conflict detection LLM (empty = use LLM_PROVIDER)
    KG_CONFLICT_PROVIDER: str = ""
    # Reranker model override for conflict detection (empty = use KG_RERANKER_MODEL)
    KG_CONFLICT_RERANKER_MODEL: str = ""
    # Max document content characters to process (truncation limit)
    KG_CONFLICT_CONTENT_MAX_CHARS: int = 8000
    # Max similar claims to retrieve per extracted claim (Qdrant search limit)
    KG_CONFLICT_SIMILAR_CLAIMS_LIMIT: int = 5
    # Qdrant similarity score threshold for claim matching (0-1)
    KG_CONFLICT_SIMILARITY_THRESHOLD: float = 0.75
    # Max claims to extract per document (safety cap)
    KG_CONFLICT_MAX_CLAIMS: int = 50
    # Human-in-the-loop master switch for high/critical conflict approval
    KG_CONFLICT_HITL_ENABLED: bool = True
    # Base URL for HITL resume endpoint (e.g. "https://app.synapse.ai")
    KG_CONFLICT_HITL_RESUME_URL: str = ""
    # Enable Slack alert channel for high/critical conflicts
    KG_CONFLICT_ENABLE_SLACK: bool = True
    # Enable email alert channel for critical conflicts
    KG_CONFLICT_ENABLE_EMAIL: bool = True
    # Enable outbound webhook dispatch for all conflicts
    KG_CONFLICT_ENABLE_WEBHOOK: bool = True
    # Enable in-app notification for all conflicts
    KG_CONFLICT_ENABLE_IN_APP: bool = True
    # Minimum severity to trigger alerts (low/medium/high/critical)
    KG_CONFLICT_ALERT_MIN_SEVERITY: str = "high"
    # HTTP timeout (seconds) for Slack webhook delivery
    KG_CONFLICT_SLACK_TIMEOUT: int = 10
    # Max consecutive Slack failures before circuit opens (0 = disabled)
    KG_CONFLICT_SLACK_MAX_FAILURES: int = 3
    # Seconds before Slack circuit breaker transitions to half-open
    KG_CONFLICT_SLACK_RESET_TIMEOUT: int = 600
    # Max LangGraph iterations for conflict detection (runaway guard)
    KG_CONFLICT_MAX_ITERATIONS: int = 25
    # Max seconds per conflict detection graph execution
    KG_CONFLICT_GRAPH_TIMEOUT: float = 120.0
    # Consecutive detection failures before circuit opens (0 = disabled)
    KG_CONFLICT_CIRCUIT_BREAKER_THRESHOLD: int = 5
    # Seconds before detection circuit breaker transitions to half-open
    KG_CONFLICT_CIRCUIT_BREAKER_RESET_TIMEOUT: int = 300
    # Enable Prometheus metrics for conflict detection
    KG_CONFLICT_ENABLE_METRICS: bool = True
    # Enable result cache for claim extraction
    KG_CONFLICT_ENABLE_CACHE: bool = True
    # Cache TTL (seconds) for conflict detection results
    KG_CONFLICT_CACHE_TTL: int = 3600
    # Max retry attempts for LLM calls in conflict detection
    KG_CONFLICT_RETRY_MAX_ATTEMPTS: int = 3
    # Exponential backoff factor for LLM retries
    KG_CONFLICT_RETRY_BACKOFF_FACTOR: float = 2.0

    # Document Parser

    # Google Drive (optional, for document ingestion via service account)

    # S3 (optional, for document ingestion from S3/MinIO)

    # === CORS ===
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://localhost:8080"]
    CORS_ALLOW_CREDENTIALS: bool = True
    CORS_ALLOW_METHODS: list[str] = ["*"]
    CORS_ALLOW_HEADERS: list[str] = ["*"]

    @field_validator("CORS_ORIGINS")
    @classmethod
    def validate_cors_origins(cls, v: list[str], info: ValidationInfo) -> list[str]:
        """Warn if CORS_ORIGINS is too permissive in production."""
        env = info.data.get("ENVIRONMENT", "local") if info.data else "local"
        if "*" in v and env == "production":
            raise ValueError(
                "CORS_ORIGINS cannot contain '*' in production! Specify explicit allowed origins."
            )
        return v

    @computed_field  # type: ignore[prop-decorator]
    @property
    def rag(self) -> "RAGSettings":
        """Build RAG-specific settings."""
        from app.rag.config import (
            RAGSettings,
            DocumentParser,
            PdfParser,
            EmbeddingsConfig,
            RerankerConfig,
        )

        pdf_parser = PdfParser()

        return RAGSettings(
            collection_name=self.RAG_DEFAULT_COLLECTION,
            chunk_size=self.RAG_CHUNK_SIZE,
            chunk_overlap=self.RAG_CHUNK_OVERLAP,
            chunking_strategy=self.RAG_CHUNKING_STRATEGY,
            enable_hybrid_search=self.RAG_HYBRID_SEARCH,
            enable_ocr=self.RAG_ENABLE_OCR,
            embeddings_config=EmbeddingsConfig(
                provider=self.EMBEDDING_PROVIDER,
                model=self.EMBEDDING_MODEL,
            ),
            reranker_config=RerankerConfig(
                provider=self.RERANKER_PROVIDER,
                model=self.RERANKER_MODEL,
            ),
            reranker_batch_size=self.RERANKER_BATCH_SIZE,
            document_parser=DocumentParser(),
            pdf_parser=pdf_parser,
            enable_embedding_cache=self.RAG_ENABLE_EMBEDDING_CACHE,
            enable_search_cache=self.RAG_ENABLE_SEARCH_CACHE,
            enable_reranker_cache=self.RAG_ENABLE_RERANKER_CACHE,
            cache_ttl_embedding=self.RAG_CACHE_TTL_EMBEDDING,
            cache_ttl_search=self.RAG_CACHE_TTL_SEARCH,
            cache_lru_embedding_size=self.RAG_CACHE_LRU_EMBEDDING_SIZE,
            cache_lru_search_size=self.RAG_CACHE_LRU_SEARCH_SIZE,
            cache_lru_reranker_size=self.RAG_CACHE_LRU_RERANKER_SIZE,
            enable_hyde=self.RAG_ENABLE_HYDE,
            hyde_confidence_threshold=self.RAG_HYDE_CONFIDENCE_THRESHOLD,
            enable_mmr=self.RAG_ENABLE_MMR,
            mmr_lambda=self.RAG_MMR_LAMBDA,
            max_query_length=self.RAG_MAX_QUERY_LENGTH,
            max_input_tokens=self.RAG_MAX_INPUT_TOKENS,
            rate_limit_queries=self.RAG_RATE_LIMIT_QUERIES,
            multi_hop_max_questions=self.RAG_MULTI_HOP_MAX_QUESTIONS,
            enable_context_compression=self.RAG_ENABLE_CONTEXT_COMPRESSION,
            enable_parent_child_chunking=self.RAG_ENABLE_PARENT_CHILD_CHUNKING,
            parent_chunk_size=self.RAG_PARENT_CHUNK_SIZE,
            child_chunk_size=self.RAG_CHILD_CHUNK_SIZE,
            embedding_batch_size=self.AI_EMBEDDING_BATCH_SIZE,
            cost_per_1k_input_tokens=self.RAG_COST_PER_1K_INPUT_TOKENS,
            cost_per_1k_output_tokens=self.RAG_COST_PER_1K_OUTPUT_TOKENS,
            cost_per_1k_embedding_tokens=self.RAG_COST_PER_1K_EMBEDDING_TOKENS,
        )


# Rebuild Settings to resolve RAGSettings forward reference
from app.rag.config import RAGSettings

Settings.model_rebuild()


settings = Settings()
