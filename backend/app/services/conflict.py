"""Conflict detection service (PostgreSQL async)."""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.repositories import conflict_repo
from app.schemas.conflict import ConflictCreate, ConflictUpdate

logger = logging.getLogger(__name__)


class ConflictService:
    """Service for conflict CRUD and resolution."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, data: ConflictCreate) -> dict:
        """Create a new conflict."""
        conflict = await conflict_repo.create(
            self.db,
            organization_id=data.organization_id,
            title=data.title,
            description=data.description,
            severity=data.severity,
            status=data.status,
            source_a_type=data.source_a_type,
            source_a_id=data.source_a_id,
            source_b_type=data.source_b_type,
            source_b_id=data.source_b_id,
            detection_method=data.detection_method,
        )
        return {"id": str(conflict.id), "severity": conflict.severity, "status": conflict.status}

    async def get(self, conflict_id: UUID) -> dict:
        """Get a conflict with evidence."""
        conflict = await conflict_repo.get_by_id(self.db, conflict_id)
        if conflict is None:
            raise NotFoundError(
                message="Conflict not found",
                details={"conflict_id": str(conflict_id)},
            )
        evidence = await conflict_repo.get_evidence(self.db, conflict_id)
        return {
            "id": str(conflict.id),
            "organization_id": str(conflict.organization_id),
            "title": conflict.title,
            "description": conflict.description,
            "severity": conflict.severity,
            "status": conflict.status,
            "source_a_type": conflict.source_a_type,
            "source_a_id": str(conflict.source_a_id) if conflict.source_a_id else None,
            "source_a_excerpt": conflict.source_a_excerpt,
            "source_b_type": conflict.source_b_type,
            "source_b_id": str(conflict.source_b_id) if conflict.source_b_id else None,
            "source_b_excerpt": conflict.source_b_excerpt,
            "detection_method": conflict.detection_method,
            "detection_confidence": conflict.detection_confidence,
            "detection_context": conflict.detection_context,
            "resolved_by_user_id": str(conflict.resolved_by_user_id)
            if conflict.resolved_by_user_id
            else None,
            "resolved_at": conflict.resolved_at.isoformat() if conflict.resolved_at else None,
            "resolution_note": conflict.resolution_note,
            "resolution_type": conflict.resolution_type,
            "created_at": conflict.created_at.isoformat(),
            "evidence": [
                {
                    "id": str(e.id),
                    "evidence_type": e.evidence_type,
                    "evidence_id": str(e.evidence_id) if e.evidence_id else None,
                    "relevance_score": e.relevance_score,
                    "excerpt": e.excerpt,
                }
                for e in evidence
            ],
        }

    async def update(self, conflict_id: UUID, data: ConflictUpdate) -> dict:
        """Update a conflict."""
        conflict = await conflict_repo.get_by_id(self.db, conflict_id)
        if conflict is None:
            raise NotFoundError(
                message="Conflict not found",
                details={"conflict_id": str(conflict_id)},
            )
        await conflict_repo.update(self.db, conflict, data)
        return await self.get(conflict_id)

    async def list(
        self,
        organization_id: UUID,
        *,
        status: str | None = None,
        severity: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> dict:
        """List conflicts with filters."""
        conflicts, total = await conflict_repo.get_list(
            self.db,
            organization_id,
            status=status,
            severity=severity,
            skip=skip,
            limit=limit,
        )
        return {
            "items": [
                {
                    "id": str(c.id),
                    "title": c.title,
                    "severity": c.severity,
                    "status": c.status,
                    "source_a_type": c.source_a_type,
                    "source_b_type": c.source_b_type,
                    "detection_method": c.detection_method,
                    "created_at": c.created_at.isoformat(),
                }
                for c in conflicts
            ],
            "total": total,
        }

    async def dashboard(self, organization_id: UUID) -> dict:
        """Get conflict dashboard stats."""
        return await conflict_repo.get_dashboard(self.db, organization_id)

    async def resolve(
        self,
        conflict_id: UUID,
        user_id: UUID,
        *,
        resolution_type: str,
        resolution_note: str | None = None,
    ) -> dict:
        """Resolve a conflict."""
        from datetime import UTC, datetime

        conflict = await conflict_repo.get_by_id(self.db, conflict_id)
        if conflict is None:
            raise NotFoundError(
                message="Conflict not found",
                details={"conflict_id": str(conflict_id)},
            )
        data = ConflictUpdate(
            status="resolved",
            resolution_type=resolution_type,
            resolution_note=resolution_note,
        )
        conflict.resolved_by_user_id = user_id
        conflict.resolved_at = datetime.now(UTC)
        await conflict_repo.update(self.db, conflict, data)
        return await self.get(conflict_id)
