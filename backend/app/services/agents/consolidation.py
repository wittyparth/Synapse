"""Consolidation agent — nightly entity extraction, resolution, and summary synthesis.

Features:
1. Extract entities from recently ingested documents that weren't processed
2. Resolve new entities against existing knowledge graph
3. Generate summary descriptions for newly discovered entity clusters
"""

from __future__ import annotations

import logging
from typing import Any, Protocol
from uuid import UUID

import logfire

logger = logging.getLogger(__name__)


class GraphBuilderProtocol(Protocol):
    async def build_from_document(self, document_id: UUID, org_id: UUID) -> dict: ...

    async def nightly_consolidation(self, org_id: UUID) -> dict: ...


class ConsolidationAgent:
    """Nightly knowledge graph consolidation and summary generation."""

    def __init__(
        self,
        graph_builder: GraphBuilderProtocol,
        db_session: Any = None,
    ) -> None:
        self._builder = graph_builder
        self.db = db_session

    async def run_consolidation(self, org_id: UUID) -> dict[str, Any]:
        """Run full consolidation cycle for an organization."""
        with logfire.span("ConsolidationAgent.run_consolidation", org_id=str(org_id)):
            try:
                result = await self._builder.nightly_consolidation(org_id=org_id)
                logfire.info("Consolidation complete", summary=result.get("summary", "no summary"))
            except Exception as exc:
                logger.exception("Consolidation failed for org %s", org_id)
                logfire.error("Consolidation failed", error=str(exc))
                return {"status": "error", "error": str(exc), "org_id": str(org_id)}
            return {"status": "completed", "org_id": str(org_id), "result": result}
