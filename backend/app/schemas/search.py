"""Search and query reasoning schemas."""

from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema


class SearchRequest(BaseSchema):
    """Request body for the search/ask endpoint."""

    query: str = Field(..., min_length=1, max_length=1024, description="Search query")


class SearchCitation(BaseSchema):
    """A single citation from a search result."""

    title: str = ""
    source_type: str = "unknown"
    source_id: str = ""
    relevance_score: float = 0.0
    excerpt: str = ""


class SearchResponse(BaseSchema):
    """Response from the search/ask endpoint."""

    query: str
    answer: str
    citations: list[SearchCitation] = Field(default_factory=list)
    entities: list[dict] = Field(default_factory=list)


class SuggestResponse(BaseSchema):
    """Response from the search/suggest endpoint."""

    suggestions: list[str] = Field(default_factory=list)


class RelatedRequest(BaseSchema):
    """Request body for the search/related endpoint."""

    document_id: UUID
    limit: int = Field(default=5, ge=1, le=20)


class RelatedItem(BaseSchema):
    """A related document item."""

    id: str
    title: str = ""
    score: float = 0.0
    excerpt: str = ""


class RelatedResponse(BaseSchema):
    """Response from the search/related endpoint."""

    items: list[RelatedItem] = Field(default_factory=list)
    total: int = 0
