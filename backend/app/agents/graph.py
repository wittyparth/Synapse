"""Master agent graph that routes user messages using SupervisorAgent.

Integrates:
- SupervisorNode (intent routing classification)
- LangGraphAssistant (factual RAG search)
- OnboardingAgent (LLM-driven path Q&A)
- ConflictDetectionAgent (contradiction query logs list)
- DecisionExtractorAgent (structured decision query list)
- ConsolidationAgent (nightly summary trigger)
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal, TypedDict
from uuid import UUID

from langchain_core.messages import BaseMessage, AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages

from app.core.config import settings
from app.services.agents.supervisor import SupervisorAgent
from app.agents.langgraph_assistant import LangGraphAssistant

logger = logging.getLogger(__name__)


class MasterAgentState(TypedDict):
    """State for the Master Agent Graph."""

    messages: Annotated[list[BaseMessage], add_messages]
    category: str | None
    confidence: float | None
    reasoning: str | None


class MasterAgent(LangGraphAssistant):
    """Master agent with supervisor routing.

    Subclasses LangGraphAssistant to inherit the ReAct loop for factual RAG searches.
    """

    def _build_graph(self, checkpointer=None) -> Any:
        workflow = StateGraph(MasterAgentState)

        # 1. Add supervisor node
        async def supervisor_node(state: MasterAgentState) -> dict:
            from app.services.llm import get_chat_model_for_assistant
            model = get_chat_model_for_assistant(
                model=self.model_name,
                temperature=self.temperature,
            )
            supervisor = SupervisorAgent(llm=model)
            
            # Find last HumanMessage
            last_msg = ""
            for msg in reversed(state["messages"]):
                if isinstance(msg, HumanMessage):
                    last_msg = msg.content
                    break
                    
            if not last_msg:
                return {"category": "query", "confidence": 1.0, "reasoning": "No user message"}

            decision = await supervisor.route(last_msg)
            return {
                "category": decision.category,
                "confidence": decision.confidence,
                "reasoning": decision.reasoning,
            }

        # 2. Add specialized sub-agent nodes
        async def onboarding_node(state: MasterAgentState, config: dict) -> dict:
            from app.services.agents.onboarding import OnboardingAgent
            from app.services.llm import get_chat_model_for_assistant
            from app.db.session import get_db_context
            from sqlalchemy import select
            from app.db.models.analytics import OnboardingPath as DBOnboardingPath

            model = get_chat_model_for_assistant(model=self.model_name, temperature=self.temperature)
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
                agent = OnboardingAgent(llm=model, db_session=db)
                
                # Check for path generation vs Q&A
                if any(k in user_msg.lower() for k in ["generate", "path", "onboard", "orientation"]):
                    role = "Software Engineer"
                    if "product" in user_msg.lower():
                        role = "Product Manager"
                    elif "designer" in user_msg.lower():
                        role = "Product Designer"
                    
                    path = await agent.generate_path(role=role, org_id=org_id)
                    db_path = DBOnboardingPath(
                        organization_id=org_id,
                        created_for_user_id=user_id,
                        role=role,
                        steps=[s.model_dump() for s in path.steps],
                    )
                    db.add(db_path)
                    await db.commit()
                    
                    resp = f"I have generated a new Onboarding Path for **{role}**.\n\n"
                    resp += f"**Domains:** {', '.join(path.knowledge_domains)}\n"
                    for step in path.steps:
                        resp += f"- Step {step.order}: {step.title} ({step.estimated_minutes}m) — {step.query}\n"
                    return {"messages": [AIMessage(content=resp)]}
                else:
                    stmt = select(DBOnboardingPath).where(
                        DBOnboardingPath.organization_id == org_id
                    ).order_by(DBOnboardingPath.created_at.desc()).limit(1)
                    res = await db.execute(stmt)
                    db_path = res.scalar_one_or_none()
                    
                    if db_path:
                        ans = await agent.ask(db_path.id, user_msg, org_id, db)
                        ans_text = ans.get("answer", "I couldn't answer that.")
                        return {"messages": [AIMessage(content=ans_text)]}
                    
                    return {"messages": [AIMessage(content="I couldn't find an onboarding path. Ask me to 'generate onboarding path' to begin!")]}

        async def conflict_node(state: MasterAgentState, config: dict) -> dict:
            from app.db.session import get_db_context
            from sqlalchemy import select
            from app.db.models.conflict import Conflict as DBConflict

            org_id = config.get("configurable", {}).get("organization_id")
            if not org_id:
                return {"messages": [AIMessage(content="No organization scope provided for conflicts.")]}

            async with get_db_context() as db:
                stmt = select(DBConflict).where(
                    DBConflict.organization_id == org_id
                ).order_by(DBConflict.created_at.desc()).limit(5)
                res = await db.execute(stmt)
                conflicts = res.scalars().all()
                
                if conflicts:
                    resp = "**Active Inconsistencies/Conflicts:**\n\n"
                    for c in conflicts:
                        resp += f"- **{c.title}** [Severity: {c.severity.upper()}]: {c.description}\n"
                    return {"messages": [AIMessage(content=resp)]}
                return {"messages": [AIMessage(content="No conflicts detected in your organization.")]}

        async def decision_node(state: MasterAgentState, config: dict) -> dict:
            from app.db.session import get_db_context
            from sqlalchemy import select
            from app.db.models.decision import Decision as DBDecision
            from sqlalchemy import or_

            user_msg = ""
            for msg in reversed(state["messages"]):
                if isinstance(msg, HumanMessage):
                    user_msg = msg.content
                    break

            org_id = config.get("configurable", {}).get("organization_id")
            if not org_id:
                return {"messages": [AIMessage(content="No organization scope provided for decisions.")]}

            async with get_db_context() as db:
                # Search decisions in Postgres
                stmt = select(DBDecision).where(
                    DBDecision.organization_id == org_id
                ).where(
                    or_(
                        DBDecision.title.ilike(f"%{user_msg.strip()}%"),
                        DBDecision.description.ilike(f"%{user_msg.strip()}%")
                    )
                ).limit(5)
                res = await db.execute(stmt)
                decisions = res.scalars().all()
                
                if decisions:
                    resp = "**Recent Decisions Captured:**\n\n"
                    for d in decisions:
                        resp += f"- **{d.title}** (Status: {d.status}): {d.description}\n"
                    return {"messages": [AIMessage(content=resp)]}
                return {"messages": [AIMessage(content="No matching decisions found.")]}

        async def consolidation_node(state: MasterAgentState, config: dict) -> dict:
            from app.db.session import get_db_context
            from app.services.agents.consolidation import ConsolidationAgent
            from app.services.knowledge_graph.builder import GraphBuilder
            from app.services.llm import get_chat_model_for_assistant

            model = get_chat_model_for_assistant(model=self.model_name, temperature=self.temperature)
            user_msg = ""
            for msg in reversed(state["messages"]):
                if isinstance(msg, HumanMessage):
                    user_msg = msg.content
                    break

            org_id = config.get("configurable", {}).get("organization_id")
            if not org_id:
                return {"messages": [AIMessage(content="No organization scope provided for consolidation.")]}

            async with get_db_context() as db:
                builder = GraphBuilder(db=db, llm=model)
                agent = ConsolidationAgent(graph_builder=builder)
                
                if any(k in user_msg.lower() for k in ["run", "trigger", "consolidate"]):
                    res = await agent.run_consolidation(org_id)
                    return {"messages": [AIMessage(content=f"Consolidation complete. Status: {res.get('status')}")]}
                
                # Default status
                from app.repositories import entity_repo
                _, total_ent = await entity_repo.search_entities(db, org_id, query="", limit=1)
                return {"messages": [AIMessage(content=f"Consolidation dashboard. Current Graph Size: {total_ent} entities. Say 'run consolidation' to trigger update.")]}

        # Add Nodes
        workflow.add_node("supervisor", supervisor_node)
        workflow.add_node("agent", self._agent_node)
        workflow.add_node("tools", self._tools_node)
        workflow.add_node("onboarding", onboarding_node)
        workflow.add_node("conflict", conflict_node)
        workflow.add_node("decision", decision_node)
        workflow.add_node("consolidation", consolidation_node)

        # Set Entry Point
        workflow.set_entry_point("supervisor")

        # Routing decision edge
        def route_decision(state: MasterAgentState) -> str:
            category = state.get("category", "query")
            if category in ("query", "onboarding", "conflict", "decision", "consolidation"):
                return category
            return "query"

        # Add Conditional Edges
        workflow.add_conditional_edges(
            "supervisor",
            route_decision,
            {
                "query": "agent",
                "onboarding": "onboarding",
                "conflict": "conflict",
                "decision": "decision",
                "consolidation": "consolidation",
            }
        )

        workflow.add_conditional_edges(
            "agent",
            self._should_continue,
            {"tools": "tools", "__end__": END},
        )

        workflow.add_edge("tools", "agent")
        workflow.add_edge("onboarding", END)
        workflow.add_edge("conflict", END)
        workflow.add_edge("decision", END)
        workflow.add_edge("consolidation", END)

        return workflow.compile(checkpointer=checkpointer or self._checkpointer)
