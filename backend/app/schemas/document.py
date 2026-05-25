"""Unified document and chunk schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema

# --- UnifiedDocument ---


class UnifiedDocumentBase(BaseSchema):
    """Base unified document schema."""

    source_type: str = Field(max_length=20)
    external_id: str | None = Field(default=None, max_length=512)
    title: str | None = Field(default=None, max_length=1024)
    content: str | None = None
    content_type: str | None = Field(default=None, max_length=50)
    language: str | None = Field(default=None, max_length=20)
    author_name: str | None = Field(default=None, max_length=256)
    author_email: str | None = Field(default=None, max_length=256)


class UnifiedDocumentCreate(UnifiedDocumentBase):
    """Schema for creating a unified document."""

    organization_id: UUID


class UnifiedDocumentUpdate(BaseSchema):
    """Schema for updating a unified document."""

    source_type: str | None = Field(default=None, max_length=20)
    external_id: str | None = Field(default=None, max_length=512)
    title: str | None = Field(default=None, max_length=1024)
    content: str | None = None
    content_type: str | None = Field(default=None, max_length=50)
    language: str | None = Field(default=None, max_length=20)
    author_name: str | None = Field(default=None, max_length=256)
    author_email: str | None = Field(default=None, max_length=256)
    is_indexed: bool | None = None


class UnifiedDocumentRead(UnifiedDocumentBase, TimestampSchema):
    """Schema for reading a unified document."""

    id: UUID
    organization_id: UUID
    connector_id: UUID | None = None
    external_url: str | None = None
    content_hash: str | None = None
    source_created_at: datetime | None = None
    source_updated_at: datetime | None = None
    vector_collection_name: str | None = None
    chunk_count: int = 0
    is_indexed: bool = False
    last_indexed_at: datetime | None = None


# --- DocumentChunk ---


class DocumentChunkBase(BaseSchema):
    """Base document chunk schema."""

    chunk_index: int
    content: str
    section_heading: str | None = Field(default=None, max_length=512)


class DocumentChunkCreate(DocumentChunkBase):
    """Schema for creating a document chunk."""

    document_id: UUID


class DocumentChunkUpdate(BaseSchema):
    """Schema for updating a document chunk."""

    chunk_index: int | None = None
    content: str | None = None
    section_heading: str | None = Field(default=None, max_length=512)


class DocumentChunkRead(DocumentChunkBase, TimestampSchema):
    """Schema for reading a document chunk."""

    id: UUID
    document_id: UUID
    content_hash: str | None = None
    token_count: int | None = None
    vector_point_id: UUID | None = None
