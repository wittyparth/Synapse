"""Onboarding service — role-based learning path generation.

Uses the onboarding agent for LLM-based path generation and interactive Q&A.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.repositories import analytics_repo
from app.schemas.analytics import OnboardingPathUpdate
from app.services.agents.onboarding import OnboardingAgent
from app.services.llm import get_default_llm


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
        """Generate a learning path using the OnboardingAgent and persist it."""
        llm = get_default_llm()
        agent = OnboardingAgent(llm, self.db)
        
        path_data = await agent.generate_path(role, organization_id, self.db)
        
        path = await analytics_repo.create_path(
            self.db,
            organization_id=organization_id,
            created_for_user_id=created_for_user_id,
            role=role,
            steps=[step.model_dump() for step in path_data.steps],
        )
        return {
            "id": str(path.id),
            "role": path.role,
            "step_count": len(path.steps),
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

    async def ask_question(self, path_id: UUID, question: str, org_id: UUID) -> dict:
        """Ask a question in the context of the onboarding path."""
        path = await analytics_repo.get_path(self.db, path_id)
        if path is None:
            raise NotFoundError(message="Onboarding path not found")
        
        llm = get_default_llm()
        agent = OnboardingAgent(llm, self.db)
        return await agent.ask(path_id, question, org_id, self.db)

    async def get_progress(self, path_id: UUID) -> dict:
        """Compute the progress percentage of an onboarding path."""
        path = await analytics_repo.get_path(self.db, path_id)
        if path is None:
            raise NotFoundError(message="Onboarding path not found")
        
        total_steps = len(path.steps)
        completed_steps = path.completed_steps
        progress_percentage = round((completed_steps / total_steps) * 100, 2) if total_steps > 0 else 0.0
        
        return {
            "path_id": str(path.id),
            "completed_steps": completed_steps,
            "total_steps": total_steps,
            "progress_percentage": progress_percentage,
        }
