"""Unified document creation and deduplication service."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.db.models.document import UnifiedDocument
from app.services.connectors.base import ConnectorDocument


class DocumentService:
    """Creates and manages UnifiedDocuments from connector output."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _compute_hash(self, content: str) -> str:
        """Compute SHA-256 hash for deduplication."""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    async def create_document(
        self,
        organization_id: UUID,
        source_type: str,
        connector_id: UUID | None,
        doc: ConnectorDocument,
    ) -> UnifiedDocument:
        """Create or update a unified document from a connector document."""
        content_hash = self._compute_hash(doc.content)

        existing = await self._find_existing(
            organization_id=organization_id,
            source_type=source_type,
            external_id=doc.external_id,
            connector_id=connector_id,
        )

        if existing:
            return await self._update_existing(existing, doc, content_hash)

        return await self._create_new(
            organization_id=organization_id,
            source_type=source_type,
            connector_id=connector_id,
            doc=doc,
            content_hash=content_hash,
        )

    async def _find_existing(
        self,
        organization_id: UUID,
        source_type: str,
        external_id: str,
        connector_id: UUID | None,
    ) -> UnifiedDocument | None:
        """Find an existing document by source + external_id."""

        if connector_id:
            result = await self.db.execute(
                select(UnifiedDocument).where(
                    UnifiedDocument.organization_id == organization_id,
                    UnifiedDocument.source_type == source_type,
                    UnifiedDocument.connector_id == connector_id,
                    UnifiedDocument.external_id == external_id,
                )
            )
        else:
            result = await self.db.execute(
                select(UnifiedDocument).where(
                    UnifiedDocument.organization_id == organization_id,
                    UnifiedDocument.source_type == source_type,
                    UnifiedDocument.external_id == external_id,
                )
            )
        return result.scalar_one_or_none()

    async def _update_existing(
        self,
        existing: UnifiedDocument,
        doc: ConnectorDocument,
        content_hash: str,
    ) -> UnifiedDocument:
        """Update an existing document if content changed."""
        if existing.content_hash == content_hash:
            return existing

        existing.content = doc.content
        existing.content_hash = content_hash
        existing.title = doc.title or existing.title
        existing.external_url = doc.external_url or existing.external_url
        existing.author_name = doc.author_name or existing.author_name
        existing.author_email = doc.author_email or existing.author_email
        existing.source_updated_at = doc.source_updated_at or existing.source_updated_at
        existing.language = doc.language or existing.language
        existing.is_indexed = False

        await self.db.flush()
        await self.db.refresh(existing)
        return existing

    async def _create_new(
        self,
        organization_id: UUID,
        source_type: str,
        connector_id: UUID | None,
        doc: ConnectorDocument,
        content_hash: str,
    ) -> UnifiedDocument:
        """Create a new unified document."""
        document = UnifiedDocument(
            organization_id=organization_id,
            connector_id=connector_id,
            source_type=source_type,
            external_id=doc.external_id,
            external_url=doc.external_url,
            title=doc.title,
            content=doc.content,
            content_hash=content_hash,
            content_type=doc.content_type,
            language=doc.language or "en",
            author_name=doc.author_name,
            author_email=doc.author_email,
            source_created_at=doc.source_created_at,
            source_updated_at=doc.source_updated_at,
            is_indexed=False,
        )
        self.db.add(document)
        await self.db.flush()
        await self.db.refresh(document)
        return document

    async def mark_indexed(self, document_id: UUID) -> None:
        """Mark a document as indexed in the vector store."""
        from sqlalchemy import update

        await self.db.execute(
            update(UnifiedDocument)
            .where(UnifiedDocument.id == document_id)
            .values(is_indexed=True, last_indexed_at=datetime.now(timezone.utc))
        )
        await self.db.flush()

    async def get_document(self, document_id: UUID, organization_id: UUID) -> UnifiedDocument:
        """Get a document by ID, scoped to organization."""
        result = await self.db.execute(
            select(UnifiedDocument).where(
                UnifiedDocument.id == document_id,
                UnifiedDocument.organization_id == organization_id,
            )
        )
        doc = result.scalar_one_or_none()
        if not doc:
            from app.core.exceptions import NotFoundError

            raise NotFoundError(
                message="Document not found",
                details={"document_id": str(document_id)},
            )
        return doc
