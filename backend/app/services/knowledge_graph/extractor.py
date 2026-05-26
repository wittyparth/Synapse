"""Entity and relationship extraction from documents using LLM with structured output.

Implements Paragraph Group Chunking (PGC) for document segmentation and
OpenAI-compatible structured output for type-safe entity/relationship extraction
with validation-guided retry on schema failures.

See: docs/features/02-knowledge-graph.md Part 2
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Extraction output schemas — used both for Pydantic validation and as the
# JSON Schema passed to the LLM's structured-output request.
# ---------------------------------------------------------------------------


class ExtractedEntity(BaseModel):
    """An entity extracted from document text by the LLM."""

    entity_type: Literal[
        "person", "project", "product", "decision", "technology", "team", "document", "concept"
    ]
    name: str = Field(description="Canonical entity name")
    description: str | None = Field(default=None, description="Brief description from context")
    properties: dict[str, Any] = Field(default_factory=dict, description="Key-value properties")
    source_quotes: list[str] = Field(description="Exact text spans that evidence this entity")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class ExtractedRelationship(BaseModel):
    """A relationship extracted from document text by the LLM."""

    source_entity_name: str
    target_entity_name: str
    relationship_type: Literal[
        "works_on",
        "leads",
        "decided_by",
        "mentions",
        "uses",
        "depends_on",
        "contradicts",
        "supersedes",
        "related_to",
    ]
    description: str | None = None
    source_quote: str = Field(description="Exact text span evidencing this relationship")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class ExtractionResult(BaseModel):
    """The result of entity and relationship extraction from a batch of chunks."""

    entities: list[ExtractedEntity]
    relationships: list[ExtractedRelationship]


# ---------------------------------------------------------------------------
# Paragraph Group Chunker
# ---------------------------------------------------------------------------


class ParagraphGroupChunker:
    """Groups paragraphs by topic before LLM extraction (PGC strategy).

    Best-performing strategy for corpus-level retrieval (nDCG@5 ≈ 0.459).
    Each chunk contains ~*paragraphs_per_chunk* paragraphs, capped at
    *max_chunks* total chunks.

    Reference: arXiv:2603.06976
    """

    def __init__(self, max_chunks: int = 5, paragraphs_per_chunk: int = 3) -> None:
        self.max_chunks: int = max_chunks
        self.paragraphs_per_chunk: int = paragraphs_per_chunk

    def chunk(self, text: str) -> list[str]:
        """Split plain-text document content into paragraph-group chunks.

        Args:
            text: Raw document text.

        Returns:
            List of chunk strings, each containing up to ``paragraphs_per_chunk``
            paragraphs joined by double-newline separators.
        """
        paragraphs: list[str] = [p.strip() for p in text.split("\n\n") if p.strip()]
        groups: list[str] = []
        current_group: list[str] = []

        for para in paragraphs:
            if len(current_group) >= self.paragraphs_per_chunk:
                groups.append("\n\n".join(current_group))
                current_group = []
            current_group.append(para)
            if len(groups) >= self.max_chunks:
                break

        if current_group and len(groups) < self.max_chunks:
            groups.append("\n\n".join(current_group))

        return groups


# ---------------------------------------------------------------------------
# Entity Extractor
# ---------------------------------------------------------------------------


class EntityExtractor:
    """LLM-based entity and relationship extractor.

    Accepts any OpenAI-compatible client that exposes
    ``chat.completions.create(**kwargs)``.  Uses structured output (JSON Schema)
    to guarantee type-safe, validated extraction results.

    Typical usage::

        extractor = EntityExtractor()
        chunks = extractor.chunker.chunk(document_text)
        result = await extractor.extract_with_retry(chunks, llm)
    """

    EXTRACTION_SYSTEM_PROMPT: str = """You are extracting entities and relationships from organizational documents.

ENTITY TYPES: person, project, product, decision, technology, team, document, concept
RELATIONSHIP TYPES: works_on, leads, decided_by, mentions, uses, depends_on, contradicts, supersedes, related_to

RULES:
1. Every entity MUST have at least one source_quote — the exact text that proves it exists.
2. Every relationship MUST have a source_quote — the text that proves the connection.
3. Use canonical names (e.g., "Authentication Service" not "auth service" or "auth svc").
4. Extract properties as key-value pairs (e.g., {"status": "deprecated", "owner": "Security Team"}).
5. If confidence is below 0.5, do NOT include the entity/relationship.
6. Do not invent entities — only extract what is in the text."""

    def __init__(
        self,
        model_name: str | None = None,
        chunker: ParagraphGroupChunker | None = None,
    ) -> None:
        from app.core.config import settings

        self.model_name: str = model_name or settings.AI_MODEL
        self.chunker: ParagraphGroupChunker = chunker or ParagraphGroupChunker()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def extract_from_query(
        self,
        query: str,
        llm: Any,
        *,
        model: str | None = None,
    ) -> list[str]:
        """Extract entity names from a user query string using the LLM.

        Returns a list of canonical entity names mentioned in the query.
        """
        from app.core.config import settings

        prompt = (
            "Extract the names of known entities (people, projects, technologies, "
            "teams, documents, products) from this query. Return ONLY a JSON array "
            "of strings, nothing else. If no entities are found, return an empty array.\n\n"
            f"Query: {query}"
        )
        response = await llm.chat.completions.create(
            model=model or self.model_name,
            messages=[
                {"role": "system", "content": "You extract entity names from search queries. Respond ONLY with a JSON array of strings."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=256,
        )
        content: str | None = response.choices[0].message.content
        if not content:
            return []
        import json

        try:
            names = json.loads(content)
            return list(names) if isinstance(names, list) else []
        except (json.JSONDecodeError, TypeError):
            return []

    async def extract_batch(
        self,
        chunks: list[str],
        llm: Any,
        *,
        model: str | None = None,
    ) -> ExtractionResult:
        """Extract entities and relationships from a batch of text chunks.

        Sends all chunks in a single LLM API call, separated by delimiter
        markers for chunk attribution.

        Args:
            chunks: Text chunks to extract from (1-5 recommended).
            llm: OpenAI-compatible client with ``chat.completions.create()``.
            model: Override the default model name.  Falls back to
                   the class-level ``model_name``.

        Returns:
            Validated ``ExtractionResult`` with entities and relationships.
        """
        documents_text: str = "\n\n---\n\n".join(
            f"[CHUNK {i}]\n{chunk}" for i, chunk in enumerate(chunks)
        )

        response = await llm.chat.completions.create(
            model=model or self.model_name,
            messages=[
                {"role": "system", "content": self.EXTRACTION_SYSTEM_PROMPT},
                {"role": "user", "content": documents_text},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "extraction",
                    "strict": True,
                    "schema": ExtractionResult.model_json_schema(),
                },
            },
            max_tokens=4096,
        )

        content: str | None = response.choices[0].message.content
        if content is None:
            raise ValueError("LLM response contained no content")

        logger.info("Extraction complete — %d chars of JSON response", len(content))
        return ExtractionResult.model_validate_json(content)

    async def extract_with_retry(
        self,
        chunks: list[str],
        llm: Any,
        *,
        max_retries: int = 2,
        model: str | None = None,
    ) -> ExtractionResult:
        """Extract with validation retry and error feedback.

        When Pydantic validation fails, the raw LLM output and validation
        errors are appended to the conversation for the retry attempt,
        achieving ~92% error reduction over single-shot extraction.

        Args:
            chunks: Text chunks to extract from.
            llm: OpenAI-compatible client with ``chat.completions.create()``.
            max_retries: Maximum retry attempts (default 2 = 3 total attempts).
            model: Override the default model name.

        Returns:
            Validated ``ExtractionResult``.

        Raises:
            ValidationError: If all attempts (including retries) fail validation.
        """
        documents_text: str = "\n\n---\n\n".join(
            f"[CHUNK {i}]\n{chunk}" for i, chunk in enumerate(chunks)
        )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": self.EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": documents_text},
        ]

        content: str | None = None

        for attempt in range(max_retries + 1):
            try:
                response = await llm.chat.completions.create(
                    model=model or self.model_name,
                    messages=messages,
                    response_format={
                        "type": "json_schema",
                        "json_schema": {
                            "name": "extraction",
                            "strict": True,
                            "schema": ExtractionResult.model_json_schema(),
                        },
                    },
                    max_tokens=4096,
                )

                content = response.choices[0].message.content
                if content is None:
                    raise ValueError("LLM response contained no content")

                result = ExtractionResult.model_validate_json(content)
                logger.info(
                    "Extraction succeeded on attempt %d/%d",
                    attempt + 1,
                    max_retries + 1,
                )
                return result

            except (ValidationError, ValueError) as exc:
                logger.warning(
                    "Extraction attempt %d/%d failed: %s", attempt + 1, max_retries + 1, exc
                )
                if attempt >= max_retries:
                    raise

                # Append the failed response and error feedback for the next attempt,
                # so the LLM can self-correct.
                if content is not None:
                    messages.append({"role": "assistant", "content": content})
                messages.append({"role": "user", "content": f"Fix validation errors: {exc!s}"})

        raise RuntimeError("Unreachable: retry loop should have raised")
