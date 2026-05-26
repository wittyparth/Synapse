"""Unified document and chunk models for normalized content storage."""

import uuid
from datetime import datetime

from sqlalchemy import JSON as SA_JSON
from sqlalchemy import Column, DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel

from app.db.base import TimestampMixin


class UnifiedDocument(TimestampMixin, SQLModel, table=True):
    """Normalized representation of any ingested content."""

    __tablename__ = "unified_documents"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    organization_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    connector_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True), ForeignKey("connectors.id", ondelete="SET NULL"), nullable=True
        ),
    )
    # Source tracking
    source_type: str = Field(
        max_length=20
    )  # notion|confluence|google_drive|slack|github|jira|manual
    external_id: str | None = Field(default=None, max_length=512)
    external_url: str | None = Field(default=None, max_length=2048)
    # Content
    title: str | None = Field(default=None, max_length=1024)
    content: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    content_hash: str | None = Field(default=None, max_length=64)  # SHA-256 for dedup
    content_type: str | None = Field(default=None, max_length=50)  # markdown|text|html|pdf|code
    language: str | None = Field(default=None, max_length=20)
    # Author / provenance
    author_name: str | None = Field(default=None, max_length=256)
    author_email: str | None = Field(default=None, max_length=256)
    source_created_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    source_updated_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    # Vector store reference
    vector_collection_name: str | None = Field(default=None, max_length=255)
    vector_document_ids: list[str] = Field(default=[], sa_column=Column(SA_JSON, default=[]))
    chunk_count: int = Field(default=0)
    # Synapse metadata
    is_indexed: bool = Field(default=False)
    last_indexed_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    last_kg_processed_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )

    def __repr__(self) -> str:
        return f"<UnifiedDocument(id={self.id}, title={self.title}, source={self.source_type})>"


class DocumentChunk(SQLModel, table=True):
    """Individual chunk of a unified document."""

    __tablename__ = "document_chunks"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    document_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("unified_documents.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    chunk_index: int = Field()
    content: str = Field(sa_column=Column(Text, nullable=False))
    content_hash: str | None = Field(default=None, max_length=64)
    token_count: int | None = Field(default=None)
    # Chunk metadata
    parent_chunk_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("document_chunks.id"), nullable=True),
    )
    section_heading: str | None = Field(default=None, max_length=512)
    # Vector reference
    vector_point_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), nullable=True),
    )
    # Audit
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<DocumentChunk(id={self.id}, doc={self.document_id}, index={self.chunk_index})>"
