from __future__ import annotations

import logging
from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.models.decision import Decision
from app.repositories import decision_repo
from app.schemas.decision import (
    DecisionCreate,
    DecisionOptionCreate,
    DecisionOutcomeCreate,
    DecisionUpdate,
)

logger = logging.getLogger(__name__)


class DecisionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, data: DecisionCreate, user_id: UUID | None = None) -> Decision:
        decision = await decision_repo.create(
            self.db,
            organization_id=data.organization_id,
            title=data.title,
            description=data.description,
            context=data.context,
            decision_type=data.decision_type,
            status=data.status,
            decided_by_user_id=user_id,
            decided_at=data.decided_at,
            effective_at=data.effective_at,
            tags=data.tags,
        )
        return decision

    async def get(self, decision_id: UUID) -> Decision:
        decision = await decision_repo.get_by_id(self.db, decision_id)
        if decision is None:
            raise NotFoundError(
                message="Decision not found",
                details={"decision_id": str(decision_id)},
            )
        return decision

    async def update(self, decision_id: UUID, data: DecisionUpdate) -> Decision:
        decision = await self.get(decision_id)
        return await decision_repo.update(self.db, decision, data)

    async def delete(self, decision_id: UUID) -> None:
        decision = await self.get(decision_id)
        await decision_repo.delete(self.db, decision)

    async def list(
        self,
        organization_id: UUID,
        *,
        status: str | None = None,
        decision_type: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> list[dict]:
        decisions, total = await decision_repo.get_list(
            self.db,
            organization_id,
            status=status,
            decision_type=decision_type,
            skip=skip,
            limit=limit,
        )
        return [
            {
                "id": str(d.id),
                "title": d.title,
                "decision_type": d.decision_type,
                "status": d.status,
                "decided_at": d.decided_at.isoformat() if d.decided_at else None,
            }
            for d in decisions
        ]

    async def search(
        self,
        organization_id: UUID,
        *,
        query: str | None = None,
        entity_id: UUID | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[Decision], int]:
        return await decision_repo.search(
            self.db,
            organization_id,
            query=query,
            entity_id=entity_id,
            date_from=date_from,
            date_to=date_to,
            skip=skip,
            limit=limit,
        )

    async def timeline(
        self,
        organization_id: UUID,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> list[dict]:
        return await decision_repo.get_timeline(
            self.db,
            organization_id,
            date_from=date_from,
            date_to=date_to,
        )

    async def add_option(self, decision_id: UUID, data: DecisionOptionCreate) -> Decision:
        await self.get(decision_id)
        await decision_repo.create_option(
            self.db,
            decision_id=decision_id,
            title=data.title,
            description=data.description,
            pros=data.pros,
            cons=data.cons,
            is_chosen=data.is_chosen,
            rank=data.rank,
        )
        return await self.get(decision_id)

    async def get_options(self, decision_id: UUID) -> list:
        await self.get(decision_id)
        return await decision_repo.get_options(self.db, decision_id)

    async def add_outcome(
        self, decision_id: UUID, data: DecisionOutcomeCreate, user_id: UUID | None = None
    ) -> Decision:
        await self.get(decision_id)
        await decision_repo.create_outcome(
            self.db,
            decision_id=decision_id,
            rating=data.rating,
            summary=data.summary,
            evidence=data.evidence,
            documented_by_user_id=user_id,
        )
        return await self.get(decision_id)

    async def get_outcomes(self, decision_id: UUID) -> list:
        await self.get(decision_id)
        return await decision_repo.get_outcomes(self.db, decision_id)
