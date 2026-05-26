"""Research Agent — iterative retrieval with reflection-driven refinement.

A plain async loop (no LangGraph) because the flow is linear:
  gather → synthesize → reflect → (re-search → synthesize → reflect)* → done

LangGraph is reserved for the orchestrator that coordinates the three agents.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import logfire

from app.rag.retrieval import RetrievalService
from app.services.knowledge_graph.querier import GraphQuerier
from app.services.reasoning.state import (
    DecisionRef,
    GraphEntityRef,
    ResearchState,
    RetrievedDocument,
)
from app.services.reasoning.tools import (
    query_decisions,
    query_graph_entities,
    search_documents,
)

logger = logging.getLogger(__name__)

REFLECTION_PROMPT = """You are a research analyst reviewing a draft.
Does it answer the question? Are there gaps or contradictions?

Question: {query}

Draft:
{draft}

Documents: {doc_count} | Graph entities: {entity_count} | Decisions: {decision_count}

If complete and well-supported, respond ONLY with: COMPLETE
Otherwise, suggest 1-2 specific follow-up queries (each on its own line)."""


RESEARCH_SYNTHESIS_PROMPT = """You are an organizational research analyst.
Synthesize the gathered information into a clear research summary.

Question: {query}

--- Documents ---
{documents_section}

--- Knowledge Graph Entities ---
{entities_section}

--- Decisions ---
{decisions_section}

Write a comprehensive summary that:
1. Directly answers the question with key facts
2. Organizes information logically
3. Notes uncertainties or gaps
4. Cites sources as [Document: Title] or [Entity: Name]"""


class ResearchAgent:
    """Iterative research agent. Gathers context, synthesizes, reflects, and
    optionally re-searches with refined sub-queries."""

    def __init__(
        self,
        llm: Any,
        retrieval: RetrievalService,
        graph_querier: GraphQuerier | None = None,
        db: Any = None,
    ) -> None:
        self.llm = llm
        self.retrieval = retrieval
        self.graph_querier = graph_querier
        self.db = db

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def research(
        self, query: str, org_id: UUID, max_iterations: int = 3
    ) -> ResearchState:
        """Run the full research pipeline: gather → synthesize → reflect → re-search → done."""
        with logfire.span("research.run", query=query[:80]):
            state = ResearchState(query=query, org_id=org_id, max_iterations=max_iterations)

            await self._gather_context(state)
            await self._synthesize_draft(state)

            while state.iteration < state.max_iterations:
                reflection = await self._reflect(state)
                state.reflection = reflection
                state.iteration += 1

                if "COMPLETE" in (reflection or "").upper():
                    logger.info("Research complete — reflection marked COMPLETE")
                    break

                sub_queries = self._parse_sub_queries(reflection)
                if not sub_queries:
                    break

                await self._re_search(state, sub_queries)
                await self._synthesize_draft(state)

            logfire.info(
                "research.complete",
                iterations=state.iteration,
                docs=len(state.documents),
                entities=len(state.graph_entities),
            )
            return state

    # ------------------------------------------------------------------
    # Internal steps
    # ------------------------------------------------------------------

    async def _gather_context(self, state: ResearchState) -> None:
        """Initial parallel fetch of all available data sources."""
        with logfire.span("research.gather_context"):
            docs, doc_sources = await search_documents(
                state.query, state.org_id, self.retrieval, top_k=8
            )
            state.documents = docs
            state.sources.extend(doc_sources)

            if self.graph_querier:
                entities, ent_sources = await query_graph_entities(
                    state.query, state.org_id, self.graph_querier
                )
                state.graph_entities = entities
                state.sources.extend(ent_sources)

            if self.db:
                decisions, dec_sources = await query_decisions(
                    state.query, state.org_id, self.db
                )
                state.decisions = decisions
                state.sources.extend(dec_sources)

    async def _synthesize_draft(self, state: ResearchState) -> None:
        """Generate research draft from current context."""
        prompt = RESEARCH_SYNTHESIS_PROMPT.format(
            query=state.query,
            documents_section=self._format_documents(state.documents),
            entities_section=self._format_entities(state.graph_entities),
            decisions_section=self._format_decisions(state.decisions),
        )
        state.research_draft = await self.llm.invoke(prompt)

    async def _reflect(self, state: ResearchState) -> str:
        """Reflect on the draft and identify gaps."""
        prompt = REFLECTION_PROMPT.format(
            query=state.query,
            draft=state.research_draft or "",
            doc_count=len(state.documents),
            entity_count=len(state.graph_entities),
            decision_count=len(state.decisions),
        )
        return await self.llm.invoke(prompt)

    async def _re_search(
        self, state: ResearchState, sub_queries: list[str]
    ) -> None:
        """Execute follow-up searches based on reflection gaps."""
        with logfire.span("research.re_search", sub_queries=sub_queries):
            for sq in sub_queries:
                docs, srcs = await search_documents(
                    sq, state.org_id, self.retrieval, top_k=4
                )
                state.documents.extend(docs)
                state.sources.extend(srcs)

                if self.graph_querier:
                    ents, _ = await query_graph_entities(
                        sq, state.org_id, self.graph_querier
                    )
                    state.graph_entities.extend(ents)

    # ------------------------------------------------------------------
    # Formatting helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _format_documents(docs: list[RetrievedDocument]) -> str:
        lines: list[str] = []
        for i, d in enumerate(docs[:8]):
            lines.append(
                f"[{i + 1}] {d.title} (score={d.score:.3f})\n{d.content[:500]}\n"
            )
        return "\n".join(lines) if lines else "(no documents found)"

    @staticmethod
    def _format_entities(entities: list[GraphEntityRef]) -> str:
        lines: list[str] = []
        for e in entities[:8]:
            lines.append(f"  - {e.name} ({e.entity_type}): {e.description[:200]}")
        return "\n".join(lines) if lines else "(no entities found)"

    @staticmethod
    def _format_decisions(decisions: list[DecisionRef]) -> str:
        lines: list[str] = []
        for d in decisions[:5]:
            lines.append(f"  - {d.title}: {d.description[:200]}")
        return "\n".join(lines) if lines else "(no decisions found)"

    @staticmethod
    def _parse_sub_queries(reflection: str) -> list[str]:
        """Extract follow-up sub-queries from reflection output."""
        lines = [l.strip() for l in reflection.split("\n") if l.strip()]
        queries: list[str] = []
        for l in lines:
            if l.endswith("?") and len(l) > 10:
                queries.append(l)
        return queries[:2]
