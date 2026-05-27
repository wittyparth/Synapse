"""RAG configuration."""

from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class DocumentExtensions(StrEnum):
    """Extensions supported by the RAG ingestion pipeline."""

    PDF = ".pdf"
    DOCX = ".docx"
    MD = ".md"
    TXT = ".txt"


# Supported file formats per parser
PYMUPDF_FORMATS: set[str] = {".pdf", ".docx", ".txt", ".md"}

LITEPARSE_FORMATS: set[str] = {
    ".pdf",
    ".docx",
    ".xlsx",
    ".pptx",
    ".txt",
    ".md",
    ".jpg",
    ".jpeg",
    ".png",
    ".tiff",
}

LLAMAPARSE_FORMATS: set[str] = {
    # Documents
    ".pdf",
    ".docx",
    ".doc",
    ".pptx",
    ".ppt",
    ".rtf",
    ".txt",
    ".md",
    ".epub",
    # Images
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
    ".tiff",
    ".webp",
    # Spreadsheets
    ".xlsx",
    ".xls",
    ".csv",
    ".tsv",
    ".ods",
    # Audio
    ".mp3",
    ".mp4",
    ".wav",
    ".m4a",
    ".webm",
    # Web
    ".html",
    ".htm",
    ".xml",
}

PARSER_FORMATS: dict[str, set[str]] = {
    "pymupdf": PYMUPDF_FORMATS,
    "liteparse": LITEPARSE_FORMATS,
    "llamaparse": LLAMAPARSE_FORMATS,
}


def get_supported_formats(parser_name: str = "pymupdf") -> set[str]:
    """Get supported file formats for a given parser."""
    return PARSER_FORMATS.get(parser_name, PYMUPDF_FORMATS)


# Known embedding models and their output dimensions.
# Used to auto-set vector store dimension from model name.
EMBEDDING_DIMENSIONS: dict[str, int] = {
    # OpenAI
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
    # Voyage AI
    "voyage-3": 1024,
    "voyage-3-lite": 512,
    "voyage-code-3": 1024,
    # Google Gemini (all output 3072d)
    "gemini-embedding-001": 3072,
    "gemini-embedding-2-preview": 3072,
    "gemini-embedding-2": 3072,
    # Ollama / local models
    "qwen3-embedding": 1024,
    "nomic-embed-text": 768,
    "mxbai-embed-large": 1024,
    "snowflake-arctic-embed": 1024,
    "all-minilm": 384,
    # SentenceTransformers (local)
    "all-MiniLM-L6-v2": 384,
    "all-mpnet-base-v2": 768,
    "bge-small-en-v1.5": 384,
    "bge-base-en-v1.5": 768,
    "bge-large-en-v1.5": 1024,
}


class EmbeddingsConfig(BaseModel):
    """Embeddings configuration. Dimension is auto-derived from model name."""

    provider: str = "gemini"  # openai, gemini, ollama
    model: str = "gemini-embedding-2"
    dim: int = 3072

    @model_validator(mode="after")
    def set_dim_from_model(self) -> "EmbeddingsConfig":
        if self.model in EMBEDDING_DIMENSIONS:
            self.dim = EMBEDDING_DIMENSIONS[self.model]
        return self


CROSS_ENCODER_MODELS: dict[str, int] = {
    "BAAI/bge-reranker-v2-m3": 1024,
    "BAAI/bge-reranker-v2-gemma": 8192,
    "BAAI/bge-reranker-v2-minicpm-layerwise": 512,
    "BAAI/bge-reranker-large": 512,
    "BAAI/bge-reranker-base": 512,
    "cross-encoder/ms-marco-MiniLM-L-6-v2": 512,
    "cross-encoder/ms-marco-MiniLM-L-12-v2": 512,
    "cross-encoder/ms-marco-TinyBERT-L-6": 512,
}


class RerankerConfig(BaseModel):
    """Reranker configuration."""

    provider: str = "cross-encoder"  # cohere or cross-encoder
    model: str = "BAAI/bge-reranker-v2-m3"

    @model_validator(mode="after")
    def validate_defaults(self) -> "RerankerConfig":
        if self.provider == "cross-encoder" and not self.model.startswith("BAAI/") and not self.model.startswith("cross-encoder/"):
            raise ValueError(
                f"Unknown cross-encoder model: {self.model}. "
                f"Available: {', '.join(sorted(CROSS_ENCODER_MODELS))}"
            )
        return self


class DocumentParser(BaseModel):
    """Document parsing settings (non-PDF files)."""

    method: str = "python_native"


class PdfParser(BaseModel):
    """PDF parsing settings."""

    method: str = "pymupdf"


class RAGSettings(BaseModel):
    """RAG pipeline configuration."""

    collection_name: str = "documents"

    allowed_extensions: list[DocumentExtensions] = Field(
        default_factory=lambda: list(DocumentExtensions)
    )

    # Chunking
    chunk_size: int = 512
    chunk_overlap: int = 50
    chunking_strategy: str = "recursive"
    enable_hybrid_search: bool = False
    enable_ocr: bool = False

    # Embeddings
    embeddings_config: EmbeddingsConfig = Field(default_factory=EmbeddingsConfig)
    # Reranker
    reranker_config: RerankerConfig = Field(default_factory=RerankerConfig)
    reranker_batch_size: int = 32

    # Parsers
    document_parser: DocumentParser = Field(default_factory=DocumentParser)
    pdf_parser: PdfParser = Field(default_factory=PdfParser)

    # Sources
    gdrive_ingestion: bool = False

    # Cache
    enable_embedding_cache: bool = True
    enable_search_cache: bool = True
    enable_reranker_cache: bool = True
    cache_ttl_embedding: int = 86400
    cache_ttl_search: int = 300
    cache_lru_embedding_size: int = 10000
    cache_lru_search_size: int = 1000
    cache_lru_reranker_size: int = 500

    # Query transformation
    enable_hyde: bool = False
    hyde_confidence_threshold: float = 0.8

    # MMR diversity
    enable_mmr: bool = False
    mmr_lambda: float = 0.7

    # Guardrails
    max_query_length: int = 500
    max_input_tokens: int = 4000
    rate_limit_queries: int = 60
    multi_hop_max_questions: int = 3

    # Context compression
    enable_context_compression: bool = False

    # Parent-child chunking
    enable_parent_child_chunking: bool = False
    parent_chunk_size: int = 2048
    child_chunk_size: int = 256

    # Embedding batching
    embedding_batch_size: int = 20

    # Cost tracking
    cost_per_1k_input_tokens: float = 0.0025
    cost_per_1k_output_tokens: float = 0.01
    cost_per_1k_embedding_tokens: float = 0.00002
