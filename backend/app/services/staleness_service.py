"""Staleness detection service with scoring algorithm and review queue.

Scoring factors: age (40%), contradiction (30%), update frequency (15%),
source reliability (10%), access pattern (5%).
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.repositories import staleness_repo
from app.schemas.staleness import StalenessReviewUpdate

logger = logging.getLogger(__name__)

BASE_WEIGHTS = {
    "age": 0.40,
    "contradiction": 0.30,
    "update_frequency": 0.15,
    "source_reliability": 0.10,
    "access_pattern": 0.05,
}


def compute_staleness_score(
    age_days: int,
    has_contradiction: bool = False,
    update_frequency_days: float | None = None,
    source_is_active: bool = True,
) -> float:
    """Compute a 0-1 staleness score.

    Higher scores mean more stale.
    """
    age_score = min(1.0, math.log(age_days + 1, 2) / math.log(730 + 1, 2))
    contradiction_score = 1.0 if has_contradiction else 0.0
    freq_score = 0.0 if source_is_active else 0.5
    if update_frequency_days and update_frequency_days > 365:
        freq_score = 0.5

    return (
        age_score * BASE_WEIGHTS["age"]
        + contradiction_score * BASE_WEIGHTS["contradiction"]
        + freq_score * BASE_WEIGHTS["update_frequency"]
    ) / (BASE_WEIGHTS["age"] + BASE_WEIGHTS["contradiction"] + BASE_WEIGHTS["update_frequency"])


class StalenessService:
    """Service for staleness scoring, review queue management, and dashboards."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create_review(
        self,
        *,
        organization_id: UUID,
        resource_type: str,
        resource_id: UUID,
        resource_title: str | None = None,
        staleness_score: float | None = None,
    ) -> dict:
        review = await staleness_repo.create(
            self.db,
            organization_id=organization_id,
            resource_type=resource_type,
            resource_id=resource_id,
            staleness_score=staleness_score,
        )
        return {"id": str(review.id), "status": review.status, "score": review.staleness_score}

    async def get_review(self, review_id: UUID) -> dict:
        review = await staleness_repo.get_by_id(self.db, review_id)
        if review is None:
            raise NotFoundError(message="Staleness review not found")
        return {
            "id": str(review.id),
            "resource_type": review.resource_type,
            "resource_id": str(review.resource_id),
            "staleness_score": review.staleness_score,
            "status": review.status,
            "has_contradiction": review.has_contradiction,
            "age_days": review.age_days,
        }

    async def list_reviews(
        self,
        organization_id: UUID,
        *,
        status: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> dict:
        reviews, total = await staleness_repo.get_list(
            self.db, organization_id, status=status, skip=skip, limit=limit
        )
        return {
            "items": [{"id": str(r.id), "resource_type": r.resource_type, "score": r.staleness_score, "status": r.status} for r in reviews],
            "total": total,
        }

    async def update_review(self, review_id: UUID, data: StalenessReviewUpdate) -> dict:
        review = await staleness_repo.get_by_id(self.db, review_id)
        if review is None:
            raise NotFoundError(message="Staleness review not found")
        await staleness_repo.update(self.db, review, data)
        return await self.get_review(review_id)

    async def dashboard(self, organization_id: UUID) -> dict:
        return await staleness_repo.get_dashboard(self.db, organization_id)

    async def run_staleness_scan(self, organization_id: UUID) -> dict:
        """Scan documents and create review records."""
        reviews_created = 0
        now = datetime.now(UTC)

        stale_items = await staleness_repo.get_stale_documents(
            self.db, organization_id, older_than_days=180
        )
        for item in stale_items:
            last_updated = item.get("updated_at") or item.get("created_at") or now
            age_days = (now - last_updated).days
            score = compute_staleness_score(age_days)
            try:
                await self.create_review(
                    organization_id=organization_id,
                    resource_type=item.get("resource_type", "document"),
                    resource_id=UUID(str(item["id"])),
                    staleness_score=score,
                )
                reviews_created += 1
            except Exception:
                continue

        return {"reviews_created": reviews_created}
