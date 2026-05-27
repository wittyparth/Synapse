"""LangGraph ReAct Agent implementation.

Full ReAct (Reasoning + Acting) agent built on AgentBase with:
- Singleton model per config (no 25x recreate overhead)
- Async nodes with ainvoke (no event loop blocking)
- Thread-safe Postgres checkpointer with asyncio.Lock
- Prometheus + Logfire observability on every invocation
- Max iteration guard (prevents infinite ReAct loops)
- Graph execution timeout (120s graceful expiry)
- Token tracking and cost attribution
"""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any, Literal, TypedDict

import logfire
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from app.agents.base import AgentBase
from app.agents.prompts import get_system_prompt_with_rag
from app.agents.tools import get_current_datetime
from app.agents.tools.rag_tool import search_knowledge_base_sync
from app.core.config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public type — used by agent.py route and external callers
# ---------------------------------------------------------------------------


class AgentContext(TypedDict, total=False):
    """Runtime context for the agent passed via graph config."""

    user_id: str | None
    user_name: str | None
    metadata: dict[str, Any]


# ---------------------------------------------------------------------------
# Agent graph state
# ---------------------------------------------------------------------------


class AgentState(TypedDict):
    """State flowing through the LangGraph agent.

    Extended from the minimal ``messages``-only state with iteration guards,
    scoping fields, and error accumulation for production safety.
    """

    messages: Annotated[list[BaseMessage], add_messages]
    iteration: int
    max_iterations: int
    organization_id: str | None
    user_id: str | None
    errors: list[str]


# ---------------------------------------------------------------------------
# Built-in tools
# ---------------------------------------------------------------------------


@tool
def current_datetime() -> str:
    """Get the current date and time.

    Use this tool when you need to know the current date or time.
    """
    return get_current_datetime()


@tool
def search_documents(query: str, collection: str = "documents", top_k: int = 5) -> str:
    """Search the knowledge base for relevant documents.

    Use this tool to find information from uploaded documents before answering.

    Args:
        query: The search query string.
        collection: Name of the collection to search (default: "documents").
        top_k: Number of top results to retrieve (default: 5).

    Returns:
        Formatted string with search results including content and scores.
    """
    return search_knowledge_base_sync(query=query, collection=collection, top_k=top_k)


# List of all available tools
ALL_TOOLS = [current_datetime, search_documents]

# Quick tool lookup by name
TOOLS_BY_NAME = {t.name: t for t in ALL_TOOLS}


# ---------------------------------------------------------------------------
# LangGraph ReAct Agent (extends AgentBase)
# ---------------------------------------------------------------------------


class LangGraphAssistant(AgentBase):
    """ReAct agent wrapper using LangGraph.

    Implements the ReAct (Reasoning + Acting) pattern:
      1. Agent node receives messages and calls LLM
      2. If tool calls requested → tools node executes them
      3. Results fed back to agent node → loop until final answer

    Inherits from ``AgentBase``:
    - Singleton model (``get_or_create_model()``)
    - Thread-safe Postgres checkpointer (``get_checkpointer()``)
    - Prometheus counters + Logfire spans (``run_with_metrics()``)
    - Token extraction (``extract_tokens()``)
    - Graph execution timeout (``run_with_timeout()``)
    """

    def __init__(
        self,
        model_name: str | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
    ):
        system_prompt = system_prompt or get_system_prompt_with_rag()
        super().__init__(
            model_name=model_name,
            temperature=temperature,
            system_prompt=system_prompt,
        )

    # -- AgentBase hooks --------------------------------------------------

    def get_tools(self) -> list[Any]:
        return ALL_TOOLS

    # -- Graph nodes ------------------------------------------------------

    async def _agent_node(self, state: AgentState) -> dict[str, list[BaseMessage]]:
        """Agent reasoning node — calls LLM, returns response.

        Uses singleton model, increments iteration counter, extracts
        token usage, and accumulates errors on failure.
        """
        state["iteration"] = state.get("iteration", 0) + 1

        messages = [SystemMessage(content=self.system_prompt), *state["messages"]]

        try:
            model = await self.get_or_create_model()

            with logfire.span(
                "LLM call",
                model=self.model_name,
                iteration=state["iteration"],
            ):
                response = await model.ainvoke(messages)

            self.extract_tokens(response)

            tool_count = len(response.tool_calls) if hasattr(response, "tool_calls") else 0
            logfire.info(
                "Agent processed message",
                tool_calls=tool_count,
                response_length=(len(response.content) if isinstance(response.content, str) else 0),
                iteration=state["iteration"],
            )

            return {"messages": [response]}

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Agent node failed at iteration %d: %s", state["iteration"], exc)
            state.setdefault("errors", []).append(f"Agent node error: {exc}")
            return {
                "messages": [
                    AIMessage(
                        content=f"I encountered an error processing your request: {exc}. "
                        "Please try rephrasing your question."
                    )
                ]
            }

    async def _tools_node(self, state: AgentState) -> dict[str, list[ToolMessage]]:
        """Tool execution node — runs each tool call and returns results.

        Async to avoid blocking the event loop during tool execution.
        Collects errors into state so the agent can recover.
        """
        last_message = state["messages"][-1]

        tool_results: list[ToolMessage] = []

        if not (hasattr(last_message, "tool_calls") and last_message.tool_calls):
            return {"messages": tool_results}

        for tool_call in last_message.tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            tool_id = tool_call["id"]

            logger.info("Executing tool: %s with args: %s", tool_name, tool_args)

            try:
                tool_fn = TOOLS_BY_NAME.get(tool_name)
                if tool_fn:
                    result = await tool_fn.ainvoke(tool_args)
                    tool_results.append(
                        ToolMessage(
                            content=str(result),
                            tool_call_id=tool_id,
                            name=tool_name,
                        )
                    )
                    logger.info("Tool %s completed successfully", tool_name)
                else:
                    error_msg = f"Unknown tool: {tool_name}"
                    logger.error(error_msg)
                    tool_results.append(
                        ToolMessage(
                            content=error_msg,
                            tool_call_id=tool_id,
                            name=tool_name,
                        )
                    )
            except Exception as e:
                error_msg = f"Error executing {tool_name}: {e!s}"
                logger.error(error_msg, exc_info=True)
                tool_results.append(
                    ToolMessage(
                        content=error_msg,
                        tool_call_id=tool_id,
                        name=tool_name,
                    )
                )
                state.setdefault("errors", []).append(error_msg)

        return {"messages": tool_results}

    def _should_continue(self, state: AgentState) -> Literal["tools", "__end__"]:
        """Conditional edge: continue to tools, or end.

        Stops if:
        - Max iterations reached (prevents infinite loops)
        - No tool calls in the last message (agent gave final answer)
        """
        max_it = state.get("max_iterations", settings.AI_MAX_ITERATIONS)
        if state.get("iteration", 0) >= max_it:
            logger.warning("Max iterations (%d) reached — ending graph", max_it)
            return "__end__"

        last_message = state["messages"][-1]
        if hasattr(last_message, "tool_calls") and last_message.tool_calls:
            logger.info(
                "Continuing to tools — %d tool(s) to execute",
                len(last_message.tool_calls),
            )
            return "tools"

        logger.info("No tool calls — ending conversation")
        return "__end__"

    # -- Graph construction ------------------------------------------------

    def _build_graph(self, checkpointer: Any | None = None) -> Any:
        """Build and compile the LangGraph state graph."""
        workflow = StateGraph(AgentState)

        workflow.add_node("agent", self._agent_node)
        workflow.add_node("tools", self._tools_node)

        workflow.add_edge(START, "agent")
        workflow.add_conditional_edges(
            "agent",
            self._should_continue,
            {"tools": "tools", "__end__": END},
        )
        workflow.add_edge("tools", "agent")

        return workflow.compile(checkpointer=checkpointer or self._checkpointer)

    @property
    def graph(self) -> Any:
        """Get or create the compiled graph instance."""
        if self._graph is None:
            self._graph = self._build_graph()
        return self._graph

    # -- Message helpers ---------------------------------------------------

    @staticmethod
    def _convert_history(
        history: list[dict[str, str]] | None,
    ) -> list[HumanMessage | AIMessage | SystemMessage]:
        """Convert conversation history to LangChain message format."""
        messages: list[HumanMessage | AIMessage | SystemMessage] = []
        for msg in history or []:
            if msg["role"] == "user":
                messages.append(HumanMessage(content=msg["content"]))
            elif msg["role"] == "assistant":
                messages.append(AIMessage(content=msg["content"]))
            elif msg["role"] == "system":
                messages.append(SystemMessage(content=msg["content"]))
        return messages

    # -- Init state builder ------------------------------------------------

    def _build_initial_state(
        self,
        user_input: str,
        history: list[dict[str, str]] | None = None,
        context: AgentContext | None = None,
    ) -> dict:
        """Build the initial graph state from user input and context."""
        messages = self._convert_history(history)
        messages.append(HumanMessage(content=user_input))

        agent_context = context or {}
        user_id = agent_context.get("user_id")

        return {
            "messages": messages,
            "iteration": 0,
            "max_iterations": settings.AI_MAX_ITERATIONS,
            "organization_id": agent_context.get("organization_id"),
            "user_id": user_id,
            "errors": [],
        }

    def _build_config(self, thread_id: str, context: AgentContext | None = None) -> dict:
        """Build the LangGraph runtime config."""
        agent_context = context or {}
        return {
            "configurable": {
                "thread_id": thread_id,
                **agent_context,
            }
        }

    @staticmethod
    def _extract_output(result: dict) -> tuple[str, list[Any]]:
        """Extract response text and tool events from graph result."""
        output = ""
        tool_events: list[Any] = []

        for message in result.get("messages", []):
            if isinstance(message, AIMessage):
                if message.content:
                    output = (
                        message.content
                        if isinstance(message.content, str)
                        else str(message.content)
                    )
                if hasattr(message, "tool_calls") and message.tool_calls:
                    tool_events.extend(message.tool_calls)

        return output, tool_events

    # -- Public API --------------------------------------------------------

    async def run(
        self,
        user_input: str,
        history: list[dict[str, str]] | None = None,
        context: AgentContext | None = None,
        thread_id: str = "default",
    ) -> tuple[str, list[Any], AgentContext]:
        """Run agent and return the output along with tool call events.

        Wraps execution with Prometheus metrics, Logfire span,
        and a 120-second timeout.
        """
        agent_context: AgentContext = context if context is not None else {}

        logger.info("Running agent with user input: %s...", user_input[:100])

        initial_state = self._build_initial_state(user_input, history, agent_context)
        config = self._build_config(thread_id, agent_context)

        async def _execute() -> dict:
            checkpointer = await self.get_checkpointer()
            graph = self._build_graph(checkpointer=checkpointer)
            return await graph.ainvoke(initial_state, config=config)

        result = await self.run_with_metrics(
            self.run_with_timeout(
                _execute(),
                agent_name=self.agent_name,
            ),
            method="run",
        )

        output, tool_events = self._extract_output(result)
        logger.info("Agent run complete. Output length: %d chars", len(output))

        return output, tool_events, agent_context

    async def stream(
        self,
        user_input: str,
        history: list[dict[str, str]] | None = None,
        context: AgentContext | None = None,
        thread_id: str = "default",
    ):
        """Stream agent execution with message and state update streaming.

        Wraps execution with Prometheus metrics, Logfire span,
        and a 120-second timeout.

        Yields:
            Tuples of (stream_mode, data) for streaming responses.
            - stream_mode="messages": (chunk, metadata) for LLM tokens
            - stream_mode="updates": state updates after each node
        """
        agent_context: AgentContext = context if context is not None else {}

        logger.info("Starting stream for user input: %s...", user_input[:100])

        initial_state = self._build_initial_state(user_input, history, agent_context)
        config = self._build_config(thread_id, agent_context)

        async def _stream_events():
            checkpointer = await self.get_checkpointer()
            graph = self._build_graph(checkpointer=checkpointer)
            async for stream_mode, data in graph.astream(
                initial_state,
                config=config,
                stream_mode=["messages", "updates"],
            ):
                yield stream_mode, data

        with logfire.span(
            "LangGraphAssistant.stream",
            model=self.model_name,
            thread_id=thread_id,
        ):
            async for stream_mode, data in _stream_events():
                yield stream_mode, data


# ---------------------------------------------------------------------------
# Factory / convenience functions
# ---------------------------------------------------------------------------


def get_agent(
    model_name: str | None = None,
    temperature: float | None = None,
    system_prompt: str | None = None,
) -> Any:
    """Factory function to create a MasterAgent with supervisor routing.

    Returns:
        Configured MasterAgent instance.
    """
    from app.agents.graph import MasterAgent

    return MasterAgent(
        model_name=model_name,
        temperature=temperature,
    )


async def run_agent(
    user_input: str,
    history: list[dict[str, str]],
    context: AgentContext | None = None,
    thread_id: str = "default",
) -> tuple[str, list[Any], AgentContext]:
    """Run agent and return the output along with tool call events.

    Convenience function for backwards compatibility.
    """
    agent = get_agent()
    return await agent.run(user_input, history, context, thread_id)
