"""Staleness agent — age-based document scoring and review queue management.

Features:
1. Score documents by age since last update
2. Flag documents older than the configurable threshold
3. Create StalenessReview records for flagged documents
4. Prioritize review queue by staleness score x importance
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

import logfire

logger = logging.getLogger(__name__)

# Default thresholds in days
STALE_THRESHOLD_DAYS = 180
CRITICAL_THRESHOLD_DAYS = 365


class DocumentRepoProtocol(Protocol):
    async def get_stale_documents(
        self, db: Any, org_id: UUID, *, older_than_days: int
    ) -> list[dict]: ...


class StalenessReviewRepoProtocol(Protocol):
    async def create(
        self, db: Any, *, organization_id: UUID, document_id: UUID, score: float, reason: str
    ) -> Any: ...


class StalenessAgent:
    """Score documents by staleness and create review records."""

    def __init__(
        self,
        document_repo: DocumentRepoProtocol,
        review_repo: StalenessReviewRepoProtocol,
        db_session: Any,
        stale_threshold_days: int = STALE_THRESHOLD_DAYS,
    ) -> None:
        self._doc_repo = document_repo
        self._review_repo = review_repo
        self.db = db_session
        self.threshold = stale_threshold_days

    async def check_org(self, org_id: UUID) -> dict[str, Any]:
        """Score all documents in an org for staleness and create reviews."""
        with logfire.span(
            "StalenessAgent.check_org", org_id=str(org_id), threshold_days=self.threshold
        ):
            now = datetime.now(UTC)

            stale_docs = await self._doc_repo.get_stale_documents(
                self.db, org_id, older_than_days=self.threshold
            )

            reviews_created = 0
            for doc in stale_docs:
                last_updated = doc.get("updated_at") or doc.get("created_at")
                if not last_updated:
                    continue
                age_days = (now - last_updated).days
                score = min(age_days / CRITICAL_THRESHOLD_DAYS, 1.0)
                try:
                    await self._review_repo.create(
                        self.db,
                        organization_id=org_id,
                        document_id=doc["id"],
                        score=score,
                        reason=f"Document not updated in {age_days} days (threshold: {self.threshold}d)",
                    )
                    reviews_created += 1
                except Exception as exc:
                    logger.warning(
                        "Failed to create staleness review for doc %s: %s", doc.get("id"), exc
                    )
                    continue

            logfire.info(
                "Staleness check complete",
                stale_docs=len(stale_docs),
                reviews_created=reviews_created,
            )
            return {
                "org_id": str(org_id),
                "stale_docs_found": len(stale_docs),
                "reviews_created": reviews_created,
            }
