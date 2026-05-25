"""Onboarding agent — role-based orientation path generation from the knowledge graph.

Generates personalized learning paths for new users based on their role
and the entities/relationships already in the knowledge graph.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol
from uuid import UUID

import logfire

logger = logging.getLogger(__name__)

ONBOARDING_PROMPT = """You are a Synapse onboarding assistant. Generate a personalized
introduction for a new team member in {organization_name}.

Their role is: {role}

Based on the following knowledge graph entities from their organization,
create a brief orientation (3-5 bullet points) that helps them understand
the key systems, decisions, and people they should know:

{entity_summaries}

Orientation:"""


class LLMProtocol(Protocol):
    async def invoke(self, prompt: str) -> str: ...


class GraphQuerierProtocol(Protocol):
    async def search_by_query(
        self, db: Any, query: str, org_id: UUID, *, limit: int
    ) -> list[dict]: ...


class OnboardingAgent:
    """Generate personalized onboarding content from the knowledge graph."""

    def __init__(
        self,
        llm: LLMProtocol,
        graph_querier: GraphQuerierProtocol,
        db_session: Any,
    ) -> None:
        self.llm = llm
        self.querier = graph_querier
        self.db = db_session

    async def generate_orientation(
        self,
        org_id: UUID,
        organization_name: str = "the organization",
        role: str = "team member",
    ) -> dict[str, Any]:
        """Generate a personalized onboarding orientation from KG entities."""
        with logfire.span("OnboardingAgent.generate_orientation", org_id=str(org_id), role=role):
            entities = await self.querier.search_by_query(
                self.db,
                query="key systems decisions people",
                org_id=org_id,
                limit=20,
            )

            summaries = "\n".join(
                f"- {e.get('name', 'Unnamed')} ({e.get('entity_type', 'unknown')})"
                for e in entities[:10]
            )
            if not summaries:
                return {
                    "orientation": "Welcome! The knowledge graph is still being built.",
                    "entity_count": 0,
                }

            prompt = ONBOARDING_PROMPT.format(
                organization_name=organization_name,
                role=role,
                entity_summaries=summaries,
            )
            orientation = await self.llm.invoke(prompt)
            logfire.info("Onboarding generated", entity_count=len(entities))

            return {"orientation": orientation, "entity_count": len(entities)}
