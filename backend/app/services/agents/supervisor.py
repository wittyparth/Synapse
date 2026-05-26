"""Supervisor agent — routes user queries to the appropriate sub-agent.

Intent classification via LLM with confidence scoring:
- factual/question answering → QueryAgent
- contradiction/conflict → ConflictDetectionAgent
- decision extraction → DecisionExtractorAgent
- knowledge consolidation → ConsolidationAgent
- general chat/onboarding → OnboardingAgent

Routing decisions are logged to `analytics_events` for dashboard visibility.
Each sub-agent call gets a separate LangSmith project tag for clean cost tracking.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Literal, Protocol
from uuid import UUID

import logfire
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Routing intent model
# ---------------------------------------------------------------------------

AgentName = Literal["query", "conflict", "decision", "consolidation", "onboarding"]

AGENT_DESCRIPTION: dict[AgentName, str] = {
    "query": "factual question, information seeking, 'how does X work', 'what is Y', 'find docs about'",
    "conflict": "contradiction detection, 'these two things don't match', 'find inconsistencies', 'conflicting info'",
    "decision": "capturing/extracting decisions, 'what was decided about X', 'find decisions', 'who decided'",
    "consolidation": "summarization, 'summarize what we know about X', 'give me a full picture of'",
    "onboarding": "getting started, 'how do I use this', 'what can Synapse do', general chat, introductions",
}

ROUTING_PROMPT = """You are a routing agent for a knowledge management system called Synapse.
Classify this user query into exactly ONE of these categories:

{agent_descriptions}

Query: {query}

Respond with ONLY a JSON object in this exact format:
{{"category": "<one of: query|conflict|decision|consolidation|onboarding>", "confidence": <0.0-1.0>, "reasoning": "<one sentence why>"}}

If confidence is below 0.6, use "query" as the fallback category.
JSON:"""


class RoutingDecision(BaseModel):
    """Structured output from the supervisor routing step."""

    category: AgentName = Field(description="The target agent name")
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence in routing decision")
    reasoning: str = Field(description="One-sentence explanation of the routing decision")


# ---------------------------------------------------------------------------
# Protocols
# ---------------------------------------------------------------------------


class LLMProtocol(Protocol):
    async def invoke(self, prompt: str) -> str: ...


class AnalyticsRepoProtocol(Protocol):
    async def create_event(
        self,
        db: Any,
        *,
        organization_id: UUID,
        event_type: str,
        actor_user_id: UUID | None = None,
        properties: dict | None = None,
    ) -> Any: ...


# ---------------------------------------------------------------------------
# Supervisor Agent
# ---------------------------------------------------------------------------


class SupervisorAgent:
    """Routes queries to the correct sub-agent based on intent classification.

    Features:
    - LLM-based intent classification with confidence scoring
    - Confidence < 0.6 → fallback to QueryAgent
    - Routing decision logged to analytics_events table
    - LangSmith project tag per agent for clean cost attribution
    - Logfire span tracing for every routing decision
    """

    # LangSmith project names per agent (set via LANGCHAIN_PROJECT env var per call)
    LANGSMITH_PROJECTS: dict[AgentName, str] = {
        "query": "synapse-query-agent",
        "conflict": "synapse-conflict-agent",
        "decision": "synapse-decision-agent",
        "consolidation": "synapse-consolidation-agent",
        "onboarding": "synapse-onboarding-agent",
    }

    CONFIDENCE_THRESHOLD = 0.6

    def __init__(
        self,
        llm: LLMProtocol,
        analytics_repo: AnalyticsRepoProtocol | None = None,
    ) -> None:
        self.llm = llm
        self.analytics_repo = analytics_repo

    async def route(self, query: str) -> RoutingDecision:
        """Classify query intent and return a structured routing decision.

        Uses the LLM to classify intent with confidence scoring.
        Falls back to 'query' agent if confidence < threshold or LLM fails.

        Args:
            query: The user's input query.

        Returns:
            RoutingDecision with category, confidence, and reasoning.
        """
        with logfire.span("SupervisorAgent.route", query_length=len(query)):
            start = time.monotonic()

            agent_desc_text = "\n".join(
                f"- {name}: {desc}" for name, desc in AGENT_DESCRIPTION.items()
            )
            prompt = ROUTING_PROMPT.format(
                agent_descriptions=agent_desc_text,
                query=query,
            )

            try:
                raw_response = await self.llm.invoke(prompt)
                decision = self._parse_routing_decision(raw_response)
            except Exception as exc:
                logger.warning("Supervisor routing failed: %s — defaulting to 'query'", exc)
                decision = RoutingDecision(
                    category="query",
                    confidence=0.5,
                    reasoning="Routing failed, defaulting to query agent",
                )

            # Apply confidence threshold fallback
            if decision.confidence < self.CONFIDENCE_THRESHOLD:
                logger.info(
                    "Low confidence routing (%.2f < %.2f) for '%s...', "
                    "overriding %r → 'query'",
                    decision.confidence,
                    self.CONFIDENCE_THRESHOLD,
                    query[:40],
                    decision.category,
                )
                decision = RoutingDecision(
                    category="query",
                    confidence=decision.confidence,
                    reasoning=f"Low confidence override from {decision.category}: {decision.reasoning}",
                )

            elapsed = time.monotonic() - start
            logfire.info(
                "Supervisor routed",
                category=decision.category,
                confidence=decision.confidence,
                elapsed_ms=round(elapsed * 1000, 1),
            )
            return decision

    async def dispatch(
        self,
        query: str,
        organization_id: UUID,
        user_id: UUID | None = None,
        db: Any = None,
    ) -> dict[str, Any]:
        """Route query to sub-agent and return structured result with metadata.

        Logs routing decision to analytics_events table for dashboard visibility.
        Sets LangSmith project environment variable for the target agent.

        Args:
            query: The user's input query.
            organization_id: Organization scope for this query.
            user_id: Optional user who submitted the query.
            db: Optional DB session for analytics logging.

        Returns:
            Dict with agent name, routing decision metadata, and LangSmith project.
        """
        with logfire.span(
            "SupervisorAgent.dispatch",
            organization_id=str(organization_id),
            user_id=str(user_id) if user_id else None,
        ):
            decision = await self.route(query)
            langsmith_project = self.LANGSMITH_PROJECTS.get(decision.category, "synapse-query-agent")

            # Log routing decision to analytics for dashboard visibility
            if self.analytics_repo and db:
                try:
                    await self.analytics_repo.create_event(
                        db,
                        organization_id=organization_id,
                        event_type="supervisor.routing_decision",
                        actor_user_id=user_id,
                        properties={
                            "query_preview": query[:100],
                            "target_agent": decision.category,
                            "confidence": decision.confidence,
                            "reasoning": decision.reasoning,
                            "langsmith_project": langsmith_project,
                        },
                    )
                except Exception as exc:
                    logger.warning("Failed to log routing decision to analytics: %s", exc)

            logger.info(
                "Supervisor dispatching '%s...' → agent=%s (confidence=%.2f)",
                query[:50],
                decision.category,
                decision.confidence,
            )

            return {
                "agent": decision.category,
                "query": query,
                "confidence": decision.confidence,
                "reasoning": decision.reasoning,
                "langsmith_project": langsmith_project,
                "organization_id": str(organization_id),
            }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _parse_routing_decision(self, raw: str) -> RoutingDecision:
        """Parse LLM routing response into a RoutingDecision model.

        Tries JSON parse first, falls back to keyword extraction.
        """
        import json
        import re

        # Try clean JSON parse
        try:
            # Strip markdown code fences if present
            clean = re.sub(r"```(?:json)?\s*", "", raw).strip().rstrip("```").strip()
            # Find first JSON object
            match = re.search(r"\{[^}]+\}", clean, re.DOTALL)
            if match:
                data = json.loads(match.group())
                category = data.get("category", "query").lower().strip()
                if category not in AGENT_DESCRIPTION:
                    category = "query"
                return RoutingDecision(
                    category=category,  # type: ignore[arg-type]
                    confidence=float(data.get("confidence", 0.5)),
                    reasoning=str(data.get("reasoning", "JSON parsed")),
                )
        except Exception:
            pass

        # Fallback: keyword extraction
        raw_lower = raw.lower()
        for name in ["conflict", "decision", "consolidation", "onboarding", "query"]:
            if name in raw_lower:
                return RoutingDecision(
                    category=name,  # type: ignore[arg-type]
                    confidence=0.55,
                    reasoning="Keyword extraction fallback",
                )

        return RoutingDecision(
            category="query",
            confidence=0.5,
            reasoning="No clear category found, defaulting to query",
        )
