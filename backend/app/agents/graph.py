"""Master agent graph that routes user messages using SupervisorAgent.

Module-level node functions (not closures) for testability.

Architecture:
  Supervisor → MasterGraph
    ├── agent_node (ReAct with tools)
    ├── conflict_node
    ├── consolidation_node
    ├── decision_node
    ├── onboarding_node
    └── staleness_subgraph (future)
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, TypedDict

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    ToolMessage,
)
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt

from app.agents.langgraph_assistant import LangGraphAssistant
from app.core.config import settings
from app.services.agents.supervisor import SupervisorAgent

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


class MasterAgentState(TypedDict):
    """State for the Master Agent Graph with supervisor routing metadata."""

    messages: Annotated[list[BaseMessage], add_messages]
    category: str | None
    confidence: float | None
    reasoning: str | None
    errors: list[str]


# ---------------------------------------------------------------------------
# Module-level node functions (not closures — testable, importable)
# ---------------------------------------------------------------------------


async def supervisor_node(state: MasterAgentState) -> dict:
    """Classify user intent using SupervisorAgent.

    Extracts the last HumanMessage and routes it. Falls back to 'query'
    on failure.
    """
    last_msg = ""
    for msg in reversed(state["messages"]):
        if isinstance(msg, HumanMessage):
            last_msg = msg.content
            break

    if not last_msg:
        return {"category": "query", "confidence": 1.0, "reasoning": "No user message"}

    try:
        from app.services.llm import get_chat_model_for_assistant

        model = get_chat_model_for_assistant(
            model=settings.AI_CHEAP_MODEL,
            temperature=0.1,  # Low temperature for deterministic routing
        )
        supervisor = SupervisorAgent(llm=model)
        decision = await supervisor.route(last_msg)
        return {
            "category": decision.category,
            "confidence": decision.confidence,
            "reasoning": decision.reasoning,
        }
    except Exception as exc:
        logger.exception("Supervisor routing failed: %s", exc)
        return {
            "category": "query",
            "confidence": 0.5,
            "reasoning": f"Routing fallback: {exc}",
        }


async def onboarding_node(state: MasterAgentState, config: dict) -> dict:
    """Handle onboarding path generation and Q&A."""
    from sqlalchemy import select

    from app.db.models.analytics import OnboardingPath as DBOnboardingPath
    from app.db.session import get_db_context
    from app.services.agents.onboarding import OnboardingAgent
    from app.services.llm import get_chat_model_for_assistant

    user_msg = ""
    for msg in reversed(state["messages"]):
        if isinstance(msg, HumanMessage):
            user_msg = msg.content
            break

    org_id = config.get("configurable", {}).get("organization_id")
    user_id = config.get("configurable", {}).get("user_id")

    if not org_id:
        return {"messages": [AIMessage(content="No organization scope provided for onboarding.")]}

    async with get_db_context() as db:
        model = get_chat_model_for_assistant(
            model=settings.AI_MODEL,
            temperature=settings.AI_TEMPERATURE,
        )
        agent = OnboardingAgent(llm=model, db_session=db)

        if any(k in user_msg.lower() for k in ("generate", "path", "onboard", "orientation")):
            role = (
                "Product Manager"
                if "product" in user_msg.lower()
                else "Product Designer"
                if "designer" in user_msg.lower()
                else "Software Engineer"
            )

            path = await agent.generate_path(role=role, org_id=org_id)
            db_path = DBOnboardingPath(
                organization_id=org_id,
                created_for_user_id=user_id,
                role=role,
                steps=[s.model_dump() for s in path.steps],
            )
            db.add(db_path)
            await db.flush()

            resp = f"I have generated a new Onboarding Path for **{role}**.\n\n"
            resp += f"**Domains:** {', '.join(path.knowledge_domains)}\n"
            for step in path.steps:
                resp += (
                    f"- Step {step.order}: {step.title} ({step.estimated_minutes}m)"
                    f" — {step.query}\n"
                )
            return {"messages": [AIMessage(content=resp)]}

        # Q&A against existing path
        stmt = (
            select(DBOnboardingPath)
            .where(DBOnboardingPath.organization_id == org_id)
            .order_by(DBOnboardingPath.created_at.desc())
            .limit(1)
        )
        res = await db.execute(stmt)
        db_path = res.scalar_one_or_none()

        if db_path:
            ans = await agent.ask(db_path.id, user_msg, org_id, db)
            ans_text = ans.get("answer", "I couldn't answer that.")
            return {"messages": [AIMessage(content=ans_text)]}

        return {
            "messages": [
                AIMessage(
                    content="I couldn't find an onboarding path. "
                    "Ask me to 'generate onboarding path' to begin!"
                )
            ]
        }


async def conflict_node(state: MasterAgentState, config: dict) -> dict:
    """List recent conflicts for the organization."""
    from sqlalchemy import select

    from app.db.models.conflict import Conflict as DBConflict
    from app.db.session import get_db_context

    org_id = config.get("configurable", {}).get("organization_id")
    if not org_id:
        return {"messages": [AIMessage(content="No organization scope provided for conflicts.")]}

    async with get_db_context() as db:
        stmt = (
            select(DBConflict)
            .where(DBConflict.organization_id == org_id)
            .order_by(DBConflict.created_at.desc())
            .limit(5)
        )
        res = await db.execute(stmt)
        conflicts = res.scalars().all()

        if conflicts:
            resp = "**Active Inconsistencies/Conflicts:**\n\n"
            for c in conflicts:
                resp += f"- **{c.title}** [Severity: {c.severity.upper()}]: {c.description}\n"
            return {"messages": [AIMessage(content=resp)]}

        return {"messages": [AIMessage(content="No conflicts detected in your organization.")]}


async def decision_node(state: MasterAgentState, config: dict) -> dict:
    """Search or extract decisions."""
    from sqlalchemy import or_, select

    from app.db.models.decision import Decision as DBDecision
    from app.db.session import get_db_context

    user_msg = ""
    for msg in reversed(state["messages"]):
        if isinstance(msg, HumanMessage):
            user_msg = msg.content
            break

    org_id = config.get("configurable", {}).get("organization_id")
    if not org_id:
        return {"messages": [AIMessage(content="No organization scope provided for decisions.")]}

    async with get_db_context() as db:
        stmt = (
            select(DBDecision)
            .where(DBDecision.organization_id == org_id)
            .where(
                or_(
                    DBDecision.title.ilike(f"%{user_msg.strip()}%"),
                    DBDecision.description.ilike(f"%{user_msg.strip()}%"),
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
            return {"messages": [AIMessage(content=resp)]}

        return {"messages": [AIMessage(content="No matching decisions found.")]}


async def consolidation_node(state: MasterAgentState, config: dict) -> dict:
    """Trigger consolidation or show status."""
    from app.db.session import get_db_context
    from app.repositories import entity_repo
    from app.services.agents.consolidation import ConsolidationAgent
    from app.services.knowledge_graph.builder import GraphBuilder
    from app.services.llm import get_chat_model_for_assistant

    user_msg = ""
    for msg in reversed(state["messages"]):
        if isinstance(msg, HumanMessage):
            user_msg = msg.content
            break

    org_id = config.get("configurable", {}).get("organization_id")
    if not org_id:
        return {
            "messages": [AIMessage(content="No organization scope provided for consolidation.")]
        }

    async with get_db_context() as db:
        model = get_chat_model_for_assistant(
            model=settings.AI_MODEL,
            temperature=settings.AI_TEMPERATURE,
        )
        builder = GraphBuilder(db=db, llm=model)
        agent = ConsolidationAgent(graph_builder=builder)

        if any(k in user_msg.lower() for k in ("run", "trigger", "consolidate")):
            # HITL gate for destructive consolidation operations
            if settings.HITL_ENABLED:
                decision = interrupt(
                    {
                        "type": "approval",
                        "action": "consolidation",
                        "message": f"Request to run consolidation for org {org_id}",
                    }
                )
                if not decision.get("approved"):
                    return {
                        "messages": [
                            ToolMessage(
                                content="Consolidation was rejected by the user.",
                                tool_call_id="",
                            )
                        ]
                    }

            res = await agent.run_consolidation(org_id)
            return {
                "messages": [
                    AIMessage(content=f"Consolidation complete. Status: {res.get('status')}")
                ]
            }

        _, total_ent = await entity_repo.search_entities(db, org_id, query="", limit=1)
        return {
            "messages": [
                AIMessage(
                    content=f"Consolidation dashboard. Current Graph Size: {total_ent} entities. "
                    "Say 'run consolidation' to trigger update."
                )
            ]
        }


# ---------------------------------------------------------------------------
# Routing helper
# ---------------------------------------------------------------------------


def route_decision(state: MasterAgentState) -> str:
    """Map supervisor category to sub-agent node name."""
    category = state.get("category", "query")
    if category in ("query", "onboarding", "conflict", "decision", "consolidation"):
        return category
    logger.warning("Unknown category %r, defaulting to query", category)
    return "query"


# ---------------------------------------------------------------------------
# MasterAgent (extends LangGraphAssistant → AgentBase)
# ---------------------------------------------------------------------------


class MasterAgent(LangGraphAssistant):
    """Master agent with supervisor routing.

    Routes user messages through:
    1. SupervisorAgent for intent classification
    2. Specialized sub-agent node based on routing decision
    3. All nodes are module-level functions (testable, importable)
    """

    HITL_REQUIRED_ACTIONS: frozenset[str] = frozenset(
        {
            "consolidation",
            "entity_merge",
            "conflict_resolve_high",
        }
    )

    def __init__(
        self,
        model_name: str | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
    ):
        super().__init__(
            model_name=model_name,
            temperature=temperature,
            system_prompt=system_prompt,
        )
        self._required_approvals: set[str] = set(self.HITL_REQUIRED_ACTIONS)

    def _build_graph(self, checkpointer: Any | None = None) -> Any:
        """Build the Master Graph with supervisor routing and sub-agent nodes."""
        workflow = StateGraph(MasterAgentState)

        # Nodes
        workflow.add_node("supervisor", supervisor_node)
        workflow.add_node("agent", self._agent_node)
        workflow.add_node("tools", self._tools_node)
        workflow.add_node("onboarding", onboarding_node)
        workflow.add_node("conflict", conflict_node)
        workflow.add_node("decision", decision_node)
        workflow.add_node("consolidation", consolidation_node)

        # Entry point
        workflow.set_entry_point("supervisor")

        # Supervisor → conditional routing
        workflow.add_conditional_edges(
            "supervisor",
            route_decision,
            {
                "query": "agent",
                "onboarding": "onboarding",
                "conflict": "conflict",
                "decision": "decision",
                "consolidation": "consolidation",
            },
        )

        # ReAct loop for query agent
        workflow.add_conditional_edges(
            "agent",
            self._should_continue,
            {"tools": "tools", "__end__": END},
        )
        workflow.add_edge("tools", "agent")

        # Leaf nodes → end
        workflow.add_edge("onboarding", END)
        workflow.add_edge("conflict", END)
        workflow.add_edge("decision", END)
        workflow.add_edge("consolidation", END)

        return workflow.compile(checkpointer=checkpointer or self._checkpointer)

    # -- HITL gates --------------------------------------------------------

    async def run_with_hitl(
        self,
        state: MasterAgentState,
        config: dict,
    ) -> dict:
        """Execute the graph with HITL gates for destructive operations.

        If the node requests approval via ``interrupt``, the caller (typically
        a WebSocket handler) must ``Command(resume=...)`` to continue.
        """
        graph = self._build_graph(checkpointer=await self.get_checkpointer())
        return await graph.ainvoke(state, config=config)
