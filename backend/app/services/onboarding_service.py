"""Onboarding service — role-based learning path generation.

Uses the existing OnboardingAgent for LLM-based path generation
and the analytics repository for path persistence.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.repositories import analytics_repo, entity_repo
from app.schemas.analytics import OnboardingPathUpdate


class OnboardingService:
    """Service for creating and managing onboarding learning paths."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def generate_path(
        self,
        organization_id: UUID,
        role: str,
        created_for_user_id: UUID | None = None,
    ) -> dict:
        """Generate a learning path from KG entities and persist it."""
        entities = [
            {"name": e.get("name", ""), "entity_type": e.get("entity_type", "")}
            async for e in entity_repo.search(
                self.db, query=role, org_id=organization_id, limit=10
            )
        ]
        path = await analytics_repo.create_path(
            self.db,
            organization_id=organization_id,
            created_for_user_id=created_for_user_id,
            role=role,
            steps=[{"title": f"Learn about {e.get('name', 'topic')}", "entity": e} for e in entities],
        )
        return {
            "id": str(path.id),
            "role": path.role,
            "step_count": len(entities),
            "is_completed": path.is_completed,
        }

    async def get_path(self, path_id: UUID) -> dict:
        path = await analytics_repo.get_path(self.db, path_id)
        if path is None:
            raise NotFoundError(message="Onboarding path not found")
        return {
            "id": str(path.id),
            "role": path.role,
            "steps": path.steps,
            "is_completed": path.is_completed,
            "completed_steps": path.completed_steps,
        }

    async def list_paths(
        self,
        organization_id: UUID,
        *,
        skip: int = 0,
        limit: int = 50,
    ) -> dict:
        paths, total = await analytics_repo.get_paths(self.db, organization_id, skip=skip, limit=limit)
        return {
            "items": [
                {"id": str(p.id), "role": p.role, "step_count": len(p.steps), "is_completed": p.is_completed}
                for p in paths
            ],
            "total": total,
        }

    async def update_path(self, path_id: UUID, data: OnboardingPathUpdate) -> dict:
        path = await analytics_repo.get_path(self.db, path_id)
        if path is None:
            raise NotFoundError(message="Onboarding path not found")
        await analytics_repo.update_path(self.db, path, data)
        return await self.get_path(path_id)
