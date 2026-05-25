"""Supervisor agent — routes user queries to the appropriate sub-agent.

Intent classification via LLM:
- factual/question answering → QueryAgent
- contradiction/conflict → ConflictDetectionAgent
- decision extraction → DecisionExtractorAgent
- general chat/onboarding → OnboardingAgent
"""

from __future__ import annotations

import logging
from typing import Any, Protocol
from uuid import UUID

import logfire

logger = logging.getLogger(__name__)

ROUTING_PROMPT = """Classify this user query into exactly one category:

- query: factual question, information seeking, "how does X work", "what is Y"
- conflict: contradiction detection, "these two things don't match", "find inconsistencies"
- decision: capturing/extracting decisions, "what was decided about X", "find decisions"
- consolidation: summarization, "summarize what we know about X"
- onboarding: getting started, "how do I use this", "what can Synapse do", general chat

Query: {query}
Category:"""


class LLMProtocol(Protocol):
    async def invoke(self, prompt: str) -> str: ...


class SupervisorAgent:
    """Routes queries to the correct sub-agent based on intent classification."""

    def __init__(self, llm: LLMProtocol) -> None:
        self.llm = llm

    async def route(self, query: str) -> str:
        """Classify query intent and return the target agent name."""
        with logfire.span("SupervisorAgent.route", query_length=len(query)):
            response = await self.llm.invoke(ROUTING_PROMPT.format(query=query))
            category = response.strip().lower()
            valid = {"query", "conflict", "decision", "consolidation", "onboarding"}
            if category in valid:
                logfire.info("Supervisor routed", category=category)
                return category
            logger.warning("Unknown category '%s', defaulting to 'query'", category)
            return "query"

    async def dispatch(
        self,
        query: str,
        organization_id: UUID,
        user_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Route query to sub-agent and return result."""
        with logfire.span("SupervisorAgent.dispatch", organization_id=str(organization_id)):
            agent = await self.route(query)
            logger.info("Routing query '%s' to agent: %s", query[:50], agent)
            return {"agent": agent, "query": query}
