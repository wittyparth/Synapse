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
from typing import Any, Literal, Protocol, AsyncGenerator
from uuid import UUID

import logfire
from pydantic import BaseModel, Field
from sqlmodel import select, or_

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

    CONFIDENCE_THRESHOLD = 0.6  # Default, overridden by settings.AI_CONFIDENCE_THRESHOLD if set

    def __init__(
        self,
        llm: LLMProtocol,
        analytics_repo: AnalyticsRepoProtocol | None = None,
    ) -> None:
        self.llm = llm
        self.analytics_repo = analytics_repo
        self.confidence_threshold = self._resolve_confidence_threshold()

    @staticmethod
    def _resolve_confidence_threshold() -> float:
        """Return the configured confidence threshold, defaulting to 0.6."""
        try:
            from app.core.config import settings
            return settings.AI_CONFIDENCE_THRESHOLD
        except Exception:
            return 0.6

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
            if decision.confidence < self.confidence_threshold:
                logger.info(
                    "Low confidence routing (%.2f < %.2f) for '%s...', "
                    "overriding %r → 'query'",
                    decision.confidence,
                    self.confidence_threshold,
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
        """Route query to sub-agent, execute it, and return structured result with metadata.

        Logs routing decision to analytics_events table for dashboard visibility.
        Sets LangSmith project environment variable for the target agent.

        Args:
            query: The user's input query.
            organization_id: Organization scope for this query.
            user_id: Optional user who submitted the query.
            db: Optional DB session for analytics logging.

        Returns:
            Dict with agent name, routing decision metadata, output response, and LangSmith project.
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

            response_text = ""

            # Execute real sub-agent logic based on the routing decision
            if db is not None:
                try:
                    if decision.category == "query":
                        from app.services.query_reasoning import AnswerSynthesizer, HybridSearchService
                        from app.rag.retrieval import RetrievalService
                        from app.rag.embeddings import EmbeddingService
                        from qdrant_client import AsyncQdrantClient
                        from app.core.config import settings
                        from app.repositories import entity_repo

                        embedder = EmbeddingService(settings=settings.rag)
                        qdrant_client = AsyncQdrantClient(
                            host=settings.QDRANT_HOST,
                            port=settings.QDRANT_PORT,
                            api_key=settings.QDRANT_API_KEY or None,
                        )
                        retrieval = RetrievalService(qdrant_client=qdrant_client, embedder=embedder)
                        hybrid_search = HybridSearchService(retrieval_service=retrieval, embedder=embedder)

                        documents = await hybrid_search.search(query, organization_id)
                        entities, _ = await entity_repo.search_entities(db, organization_id, query=query, limit=5)
                        graph_entities = [
                            {
                                "id": str(e.id),
                                "name": e.name,
                                "entity_type": e.entity_type,
                                "description": e.description,
                            }
                            for e in entities
                        ]

                        synthesizer = AnswerSynthesizer(self.llm)
                        res = await synthesizer.synthesize(query, documents, graph_entities)
                        response_text = res.get("answer", "")

                    elif decision.category == "onboarding":
                        from app.services.agents.onboarding import OnboardingAgent
                        from app.db.models.analytics import OnboardingPath as DBOnboardingPath

                        agent = OnboardingAgent(llm=self.llm, db_session=db)
                        if any(k in query.lower() for k in ["generate", "path", "onboard", "orientation"]):
                            role = "Software Engineer"
                            if "product" in query.lower():
                                role = "Product Manager"
                            elif "designer" in query.lower():
                                role = "Product Designer"
                            path = await agent.generate_path(role=role, org_id=organization_id)
                            db_path = DBOnboardingPath(
                                organization_id=organization_id,
                                created_for_user_id=user_id,
                                role=role,
                                steps=[s.model_dump() for s in path.steps],
                            )
                            db.add(db_path)
                            await db.flush()

                            resp = f"I have generated a new Onboarding Path for **{role}**.\n\n"
                            resp += f"**Domains:** {', '.join(path.knowledge_domains)}\n"
                            for step in path.steps:
                                resp += f"- Step {step.order}: {step.title} ({step.estimated_minutes}m) — {step.query}\n"
                            response_text = resp
                        else:
                            stmt = select(DBOnboardingPath).where(
                                DBOnboardingPath.organization_id == organization_id
                            ).order_by(DBOnboardingPath.created_at.desc()).limit(1)
                            res = await db.execute(stmt)
                            db_path = res.scalar_one_or_none()
                            if db_path:
                                ans = await agent.ask(db_path.id, query, organization_id, db)
                                response_text = ans.get("answer", "I couldn't answer that.")
                            else:
                                response_text = "I couldn't find an onboarding path. Ask me to 'generate onboarding path' to begin!"

                    elif decision.category == "conflict":
                        from app.db.models.conflict import Conflict as DBConflict
                        stmt = select(DBConflict).where(
                            DBConflict.organization_id == organization_id
                        ).order_by(DBConflict.created_at.desc()).limit(5)
                        res = await db.execute(stmt)
                        conflicts = res.scalars().all()
                        if conflicts:
                            resp = "**Active Inconsistencies/Conflicts:**\n\n"
                            for c in conflicts:
                                resp += f"- **{c.title}** [Severity: {c.severity.upper()}]: {c.description}\n"
                            response_text = resp
                        else:
                            response_text = "No conflicts detected in your organization."

                    elif decision.category == "decision":
                        from app.db.models.decision import Decision as DBDecision
                        if len(query) > 100:
                            from app.services.agents.decision_extractor import DecisionExtractorAgent
                            import uuid
                            extractor = DecisionExtractorAgent(llm=self.llm, db_session=db)
                            extracted = await extractor.extract(query, uuid.uuid4(), organization_id)
                            if extracted:
                                resp = "**Extracted Decisions:**\n\n"
                                for d in extracted:
                                    resp += f"- **{d['title']}** (Confidence: {d['extraction_confidence']:.2f}): {d['description']}\n"
                                response_text = resp
                            else:
                                response_text = "No decisions could be extracted from the text."
                        else:
                            stmt = select(DBDecision).where(
                                DBDecision.organization_id == organization_id
                            ).where(
                                or_(
                                    DBDecision.title.ilike(f"%{query.strip()}%"),
                                    DBDecision.description.ilike(f"%{query.strip()}%")
                                )
                            ).limit(5)
                            res = await db.execute(stmt)
                            decisions = res.scalars().all()
                            if decisions:
                                resp = "**Recent Decisions Captured:**\n\n"
                                for d in decisions:
                                    resp += f"- **{d.title}** (Status: {d.status}): {d.description}\n"
                                response_text = resp
                            else:
                                response_text = "No matching decisions found."

                    elif decision.category == "consolidation":
                        from app.services.agents.consolidation import ConsolidationAgent
                        from app.services.knowledge_graph.builder import GraphBuilder
                        from app.repositories import entity_repo

                        builder = GraphBuilder(db=db, llm=self.llm)
                        agent = ConsolidationAgent(graph_builder=builder)
                        if any(k in query.lower() for k in ["run", "trigger", "consolidate"]):
                            res = await agent.run_consolidation(organization_id)
                            response_text = f"Consolidation complete. Status: {res.get('status')}"
                        else:
                            _, total_ent = await entity_repo.search_entities(db, organization_id, query="", limit=1)
                            response_text = f"Consolidation dashboard. Current Graph Size: {total_ent} entities. Say 'run consolidation' to trigger update."

                except Exception as exc:
                    logger.exception("Supervisor failed executing sub-agent %s: %s", decision.category, exc)
                    response_text = f"Error executing {decision.category} agent: {exc}"
            else:
                response_text = f"Fell back to mock routing (category: {decision.category}) due to missing DB session."

            return {
                "agent": decision.category,
                "query": query,
                "confidence": decision.confidence,
                "reasoning": decision.reasoning,
                "response": response_text,
                "langsmith_project": langsmith_project,
                "organization_id": str(organization_id),
            }

    async def dispatch_stream(
        self,
        query: str,
        organization_id: UUID,
        user_id: UUID | None = None,
        db: Any = None,
    ) -> AsyncGenerator[str, None]:
        """Route query to sub-agent and stream back results token-by-token or in chunks.

        Yields:
            JSON-serializable dict events:
            - {"type": "route", ...} — routing decision metadata
            - {"type": "token", "data": ...} — streaming text tokens
            - {"type": "error", "message": ...} — error messages
            - {"type": "result", "data": ...} — single-shot result for non-streaming agents
        """
        decision = await self.route(query)

        # Always yield the routing decision first so the frontend can show it
        yield {
            "type": "route",
            "category": decision.category,
            "confidence": decision.confidence,
            "reasoning": decision.reasoning,
        }

        if db is None:
            yield {"type": "result", "data": "No database session available for this query."}
            return

        try:
            if decision.category == "query":
                from app.services.query_reasoning import AnswerSynthesizer, HybridSearchService
                from app.rag.retrieval import RetrievalService
                from app.rag.embeddings import EmbeddingService
                from qdrant_client import AsyncQdrantClient
                from app.core.config import settings
                from app.repositories import entity_repo

                embedder = EmbeddingService(settings=settings.rag)
                qdrant_client = AsyncQdrantClient(
                    host=settings.QDRANT_HOST,
                    port=settings.QDRANT_PORT,
                    api_key=settings.QDRANT_API_KEY or None,
                )
                retrieval = RetrievalService(qdrant_client=qdrant_client, embedder=embedder)
                hybrid_search = HybridSearchService(
                    retrieval_service=retrieval, embedder=embedder
                )

                documents = await hybrid_search.search(query, organization_id)
                entities, _ = await entity_repo.search_entities(
                    db, organization_id, query=query, limit=5
                )
                graph_entities = [
                    {
                        "id": str(e.id),
                        "name": e.name,
                        "entity_type": e.entity_type,
                        "description": e.description,
                    }
                    for e in entities
                ]

                synthesizer = AnswerSynthesizer(self.llm)
                async for event in synthesizer.synthesize_stream(
                    query, documents, graph_entities
                ):
                    if event["type"] == "token":
                        yield {"type": "token", "data": event["data"]}

            elif decision.category == "onboarding":
                from app.db.models.analytics import OnboardingPath as DBOnboardingPath
                from app.services.agents.onboarding import OnboardingAgent
                from sqlalchemy import select

                agent = OnboardingAgent(llm=self.llm, db_session=db)
                if any(
                    k in query.lower()
                    for k in ("generate", "path", "onboard", "orientation")
                ):
                    role = (
                        "Product Manager"
                        if "product" in query.lower()
                        else "Product Designer" if "designer" in query.lower()
                        else "Software Engineer"
                    )
                    path = await agent.generate_path(role=role, org_id=organization_id)
                    db_path = DBOnboardingPath(
                        organization_id=organization_id,
                        created_for_user_id=user_id,
                        role=role,
                        steps=[s.model_dump() for s in path.steps],
                    )
                    db.add(db_path)
                    await db.flush()

                    resp = f"I have generated a new Onboarding Path for **{role}**.\n\n"
                    resp += f"**Domains:** {', '.join(path.knowledge_domains)}\n"
                    for step in path.steps:
                        resp += f"- Step {step.order}: {step.title} ({step.estimated_minutes}m) — {step.query}\n"
                    yield {"type": "token", "data": resp}
                else:
                    stmt = (
                        select(DBOnboardingPath)
                        .where(DBOnboardingPath.organization_id == organization_id)
                        .order_by(DBOnboardingPath.created_at.desc())
                        .limit(1)
                    )
                    res = await db.execute(stmt)
                    db_path = res.scalar_one_or_none()
                    if db_path:
                        ans = await agent.ask(db_path.id, query, organization_id, db)
                        ans_text = ans.get("answer", "I couldn't answer that.")
                        yield {"type": "token", "data": ans_text}
                    else:
                        yield {
                            "type": "token",
                            "data": "I couldn't find an onboarding path. "
                            "Ask me to 'generate onboarding path' to begin!",
                        }

            elif decision.category == "conflict":
                from app.db.models.conflict import Conflict as DBConflict
                from sqlalchemy import select

                stmt = (
                    select(DBConflict)
                    .where(DBConflict.organization_id == organization_id)
                    .order_by(DBConflict.created_at.desc())
                    .limit(5)
                )
                res = await db.execute(stmt)
                conflicts = res.scalars().all()
                if conflicts:
                    resp = "**Active Inconsistencies/Conflicts:**\n\n"
                    for c in conflicts:
                        resp += f"- **{c.title}** [Severity: {c.severity.upper()}]: {c.description}\n"
                    yield {"type": "token", "data": resp}
                else:
                    yield {
                        "type": "token",
                        "data": "No conflicts detected in your organization.",
                    }

            elif decision.category == "decision":
                from app.db.models.decision import Decision as DBDecision
                from sqlalchemy import or_, select

                if len(query) > 100:
                    from app.services.agents.decision_extractor import (
                        DecisionExtractorAgent,
                    )

                    import uuid

                    extractor = DecisionExtractorAgent(llm=self.llm, db_session=db)
                    extracted = await extractor.extract(
                        query, uuid.uuid4(), organization_id
                    )
                    if extracted:
                        resp = "**Extracted Decisions:**\n\n"
                        for d in extracted:
                            resp += f"- **{d['title']}** (Confidence: {d['extraction_confidence']:.2f}): {d['description']}\n"
                        yield {"type": "token", "data": resp}
                    else:
                        yield {
                            "type": "token",
                            "data": "No decisions could be extracted from the text.",
                        }
                else:
                    stmt = (
                        select(DBDecision)
                        .where(DBDecision.organization_id == organization_id)
                        .where(
                            or_(
                                DBDecision.title.ilike(f"%{query.strip()}%"),
                                DBDecision.description.ilike(f"%{query.strip()}%"),
                            )
                        )
                        .limit(5)
                    )
                    res = await db.execute(stmt)
                    decisions = res.scalars().all()
                    if decisions:
                        resp = "**Recent Decisions Captured:**\n\n"
                        for d in decisions:
                            resp += f"- **{d.title}** (Status: {d.status}): {d.description}\n"
                        yield {"type": "token", "data": resp}
                    else:
                        yield {
                            "type": "token",
                            "data": "No matching decisions found.",
                        }

            elif decision.category == "consolidation":
                from app.services.agents.consolidation import ConsolidationAgent
                from app.services.knowledge_graph.builder import GraphBuilder
                from app.repositories import entity_repo

                builder = GraphBuilder(db=db, llm=self.llm)
                agent = ConsolidationAgent(graph_builder=builder)
                if any(k in query.lower() for k in ("run", "trigger", "consolidate")):
                    res = await agent.run_consolidation(organization_id)
                    yield {
                        "type": "token",
                        "data": f"Consolidation complete. Status: {res.get('status')}",
                    }
                else:
                    _, total_ent = await entity_repo.search_entities(
                        db, organization_id, query="", limit=1
                    )
                    yield {
                        "type": "token",
                        "data": f"Consolidation dashboard. Current Graph Size: {total_ent} entities. "
                        "Say 'run consolidation' to trigger update.",
                    }

        except Exception as exc:
            logger.exception(
                "Supervisor failed streaming sub-agent %s: %s",
                decision.category,
                exc,
            )
            yield {"type": "error", "message": f"Error: {exc}"}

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
