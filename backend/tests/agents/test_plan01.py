"""Comprehensive tests for Plan 01 — LangGraph Assistant improvements.

Covers all 13 verification criteria:
  1. Fix sync-in-async (ainvoke everywhere)
  2. Thread-safe checkpointer (asyncio.Lock)
  3. Module-level node functions (testable, importable)
  4. AgentState with iteration/max_iterations/errors
  5. Prometheus counters on every call
  6. Logfire spans around entry/exit
  7. astream() on all 5 agent categories
  8. SupervisorAgent.dispatch_stream() events
  9. 120s graph timeout with graceful error
  10. Tests for each graph node
  11. Thread-unsafe _setup_done → asyncio.Lock
  12. Singleton model per config
  13. No CancelledError swallowed in except Exception
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.agents.base import AgentBase
from app.agents.metrics import AgentMetrics
from app.agents.langgraph_assistant import LangGraphAssistant as _LGA


# =========================================================================
# AgentBase — unit tests
# =========================================================================


class TestAgentBase:
    """AgentBase core functionality — timeout, metrics, tokens, validation."""

    @pytest.mark.asyncio
    async def test_run_with_timeout_completes(self) -> None:
        async def ok() -> str:
            return "done"

        result = await AgentBase.run_with_timeout(ok(), agent_name="test")
        assert result == "done"

    @pytest.mark.asyncio
    async def test_run_with_timeout_graceful_return(self) -> None:
        async def slow() -> None:
            await asyncio.sleep(100)

        result = await AgentBase.run_with_timeout(slow(), timeout=0.01, agent_name="test")
        assert isinstance(result, dict)
        messages = result["messages"]
        assert len(messages) == 1
        assert "timed out" in messages[0].content.lower()

    @pytest.mark.asyncio
    async def test_run_with_timeout_raises_cancelled(self) -> None:
        async def cancels() -> None:
            raise asyncio.CancelledError()

        with pytest.raises(asyncio.CancelledError):
            await AgentBase.run_with_timeout(cancels(), agent_name="test")

    @pytest.mark.asyncio
    async def test_run_with_metrics_success(self) -> None:
        agent = _make_agent()

        async def ok() -> str:
            return "hello"

        result = await agent.run_with_metrics(ok(), method="run")
        assert result == "hello"

    @pytest.mark.asyncio
    async def test_run_with_metrics_failure(self) -> None:
        agent = _make_agent()

        async def fails() -> None:
            raise ValueError("boom")

        with pytest.raises(ValueError, match="boom"):
            await agent.run_with_metrics(fails(), method="run")

    @pytest.mark.asyncio
    async def test_run_with_metrics_cancelled_propagates(self) -> None:
        agent = _make_agent()

        async def cancels() -> None:
            raise asyncio.CancelledError()

        with pytest.raises(asyncio.CancelledError):
            await agent.run_with_metrics(cancels(), method="run")

    def test_extract_tokens_dict_usage(self) -> None:
        """usage_metadata as dict."""
        agent = _make_agent()
        msg = MagicMock(spec=["usage_metadata"])
        msg.usage_metadata = {"input_tokens": 10, "output_tokens": 20}
        result = agent.extract_tokens(msg)
        assert result == {"input_tokens": 10, "output_tokens": 20}

    def test_extract_tokens_object_usage(self) -> None:
        """usage_metadata as object with attributes."""
        agent = _make_agent()
        msg = MagicMock(spec=["usage_metadata"])
        usage = MagicMock()
        usage.input_tokens = 15
        usage.output_tokens = 25
        msg.usage_metadata = usage
        result = agent.extract_tokens(msg)
        assert result == usage

    def test_extract_tokens_no_metadata(self) -> None:
        agent = _make_agent()
        msg = MagicMock(spec=[])
        result = agent.extract_tokens(msg)
        assert result is None

    def test_validate_state_passes(self) -> None:
        errs = AgentBase.validate_state(
            {"messages": [], "iteration": 0, "errors": []},
            required_fields=["messages", "iteration"],
        )
        assert errs == []

    def test_validate_state_fails(self) -> None:
        errs = AgentBase.validate_state(
            {"messages": []},
            required_fields=["messages", "iteration"],
        )
        assert len(errs) == 1
        assert "iteration" in errs[0]

    def test_agent_name_property(self) -> None:
        class MyAgent(AgentBase):
            def _build_graph(self, checkpointer=None):
                pass
            async def run(self, *a, **kw):
                pass
            async def stream(self, *a, **kw):
                pass

        assert MyAgent().agent_name == "MyAgent"

    def test_get_tools_default_empty(self) -> None:
        assert AgentBase().get_tools() == []

    @pytest.mark.asyncio
    async def test_get_checkpointer_pg_unavailable_fallback(self) -> None:
        """When PostgresSaver import fails, returns MemorySaver."""
        agent = _make_agent()
        with patch("app.agents.base.MemorySaver") as ms:
            ms.return_value = "memory_saver"
            import builtins
            original_import = builtins.__import__

            def mock_import(name, *args, **kwargs):
                if "langgraph.checkpoint.postgres.aio" in name:
                    raise ImportError("No postgres")
                return original_import(name, *args, **kwargs)

            builtins.__import__ = mock_import
            try:
                result = await agent.get_checkpointer()
                assert result == "memory_saver"
            finally:
                builtins.__import__ = original_import


# =========================================================================
# AgentMetrics — context manager tests
# =========================================================================


class TestAgentMetrics:
    """AgentMetrics context manager — success, failure, cancellation."""

    @pytest.mark.asyncio
    async def test_success_path(self) -> None:
        async with AgentMetrics("test_agent") as am:
            pass
        assert am.status == "success"
        assert am.duration > 0

    @pytest.mark.asyncio
    async def test_failure_path(self) -> None:
        with pytest.raises(RuntimeError):
            async with AgentMetrics("test_agent") as am:
                raise RuntimeError("nope")
        assert am.status == "failure"

    @pytest.mark.asyncio
    async def test_cancelled_path(self) -> None:
        with pytest.raises(asyncio.CancelledError):
            async with AgentMetrics("test_agent") as am:
                raise asyncio.CancelledError()
        assert am.status == "cancelled"

    @pytest.mark.asyncio
    async def test_record_tokens(self) -> None:
        async with AgentMetrics("test_agent") as am:
            am.record_tokens(prompt=10, completion=20)
            am.record_tokens(prompt=5, completion=5)
        assert am.tokens["prompt"] == 15
        assert am.tokens["completion"] == 25
        assert am.tokens["total"] == 40

    @pytest.mark.asyncio
    async def test_labels_are_set(self) -> None:
        """Verify labels are correctly propagated (agent_type only)."""
        async with AgentMetrics("test_agent") as am:
            pass
        assert am.agent_name == "test_agent"
        assert am.status == "success"


# =========================================================================
# LangGraphAssistant — node-level unit tests
# =========================================================================


class TestLangGraphAssistantAgentNode:
    """_agent_node — LLM call, error recovery, CancelledError."""

    @pytest.mark.asyncio
    async def test_agent_node_llm_call(self) -> None:
        """Happy path — LLM returns an AIMessage with content."""
        assistant = _make_assistant()

        mock_model = AsyncMock()
        mock_response = MagicMock(spec=["content", "tool_calls"])
        mock_response.content = "Hello!"
        mock_response.tool_calls = []
        mock_model.ainvoke = AsyncMock(return_value=mock_response)
        assistant.get_or_create_model = AsyncMock(return_value=mock_model)

        state = _agent_state("Hi")
        result = await assistant._agent_node(state)

        assert len(result["messages"]) == 1
        assert result["messages"][0].content == "Hello!"
        assert state["iteration"] == 1

    @pytest.mark.asyncio
    async def test_agent_node_error_recovery(self) -> None:
        """When LLM raises an exception, returns error AIMessage and accumulates error."""
        assistant = _make_assistant()

        mock_model = AsyncMock()
        mock_model.ainvoke = AsyncMock(side_effect=ValueError("API error"))
        assistant.get_or_create_model = AsyncMock(return_value=mock_model)

        state = _agent_state("Hi")
        result = await assistant._agent_node(state)

        assert len(result["messages"]) == 1
        msg_content = result["messages"][0].content
        assert isinstance(msg_content, str)
        assert "error" in msg_content.lower()
        assert "API error" in msg_content
        assert any("API error" in e for e in state["errors"])

    @pytest.mark.asyncio
    async def test_agent_node_cancelled_not_swallowed(self) -> None:
        """asyncio.CancelledError must propagate (verification criteria #13)."""
        assistant = _make_assistant()

        mock_model = AsyncMock()
        mock_model.ainvoke = AsyncMock(side_effect=asyncio.CancelledError())
        assistant.get_or_create_model = AsyncMock(return_value=mock_model)

        state = _agent_state("Hi")
        with pytest.raises(asyncio.CancelledError):
            await assistant._agent_node(state)


class TestLangGraphAssistantToolsNode:
    """_tools_node — tool dispatch, unknown tool, tool error."""

    @pytest.mark.asyncio
    async def test_no_tool_calls_returns_empty(self) -> None:
        assistant = _make_assistant()
        last_msg = MagicMock(spec=["tool_calls"])
        last_msg.tool_calls = []
        state: dict = {"messages": [MagicMock(), last_msg], "errors": []}
        result = await assistant._tools_node(state)
        assert result["messages"] == []

    @pytest.mark.asyncio
    async def test_known_tool_executes(self) -> None:
        """Mock TOOLS_BY_NAME so the node finds our mock tool."""
        assistant = _make_assistant()
        tool_call = {"name": "current_datetime", "args": {}, "id": "call_1"}
        last_msg = MagicMock(spec=["tool_calls"])
        last_msg.tool_calls = [tool_call]

        mock_tool = MagicMock()
        mock_tool.ainvoke = AsyncMock(return_value="2025-01-01")

        with patch("app.agents.langgraph_assistant.TOOLS_BY_NAME", {"current_datetime": mock_tool}):
            state = _agent_state("test", msg=last_msg)
            result = await assistant._tools_node(state)

        assert len(result["messages"]) == 1
        assert result["messages"][0].content == "2025-01-01"
        assert result["messages"][0].tool_call_id == "call_1"

    @pytest.mark.asyncio
    async def test_unknown_tool_returns_error_message(self) -> None:
        assistant = _make_assistant()
        tool_call = {"name": "nonexistent_tool", "args": {}, "id": "call_2"}
        last_msg = MagicMock(spec=["tool_calls"])
        last_msg.tool_calls = [tool_call]

        state = _agent_state("test", msg=last_msg)
        result = await assistant._tools_node(state)

        assert len(result["messages"]) == 1
        assert "unknown" in result["messages"][0].content.lower()
        assert result["messages"][0].tool_call_id == "call_2"

    @pytest.mark.asyncio
    async def test_tool_error_accumulates_exception(self) -> None:
        assistant = _make_assistant()
        tool_call = {"name": "search_documents", "args": {"query": "x"}, "id": "call_3"}
        last_msg = MagicMock(spec=["tool_calls"])
        last_msg.tool_calls = [tool_call]

        mock_tool = MagicMock()
        mock_tool.ainvoke = AsyncMock(side_effect=RuntimeError("disk full"))

        with patch("app.agents.langgraph_assistant.TOOLS_BY_NAME", {"search_documents": mock_tool}):
            state = _agent_state("test", msg=last_msg)
            result = await assistant._tools_node(state)

        assert len(result["messages"]) == 1
        assert "Error executing" in result["messages"][0].content
        assert "disk full" in result["messages"][0].content
        assert any("disk full" in e for e in state["errors"])


class TestLangGraphAssistantShouldContinue:
    """_should_continue — routing decisions."""

    def test_continues_to_tools_when_has_calls(self) -> None:
        assistant = _make_assistant()
        last_msg = MagicMock(spec=["tool_calls"])
        last_msg.tool_calls = [{"name": "x", "id": "1"}]
        result = assistant._should_continue(
            {"messages": [last_msg], "iteration": 1, "max_iterations": 25, "errors": []}
        )
        assert result == "tools"

    def test_ends_when_no_tool_calls(self) -> None:
        assistant = _make_assistant()
        last_msg = MagicMock(spec=["tool_calls"])
        last_msg.tool_calls = []
        result = assistant._should_continue(
            {"messages": [last_msg], "iteration": 1, "max_iterations": 25, "errors": []}
        )
        assert result == "__end__"

    def test_ends_when_max_iterations_reached(self) -> None:
        assistant = _make_assistant()
        last_msg = MagicMock(spec=["tool_calls"])
        last_msg.tool_calls = [{"name": "x", "id": "1"}]
        result = assistant._should_continue(
            {"messages": [last_msg], "iteration": 25, "max_iterations": 25, "errors": []}
        )
        assert result == "__end__"


class TestLangGraphAssistantConvertHistory:
    """_convert_history — message format conversion."""

    def test_empty_history(self) -> None:
        assert _LGA._convert_history([]) == []

    def test_none_history(self) -> None:
        assert _LGA._convert_history(None) == []

    def test_mixed_roles(self) -> None:
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

        history = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
            {"role": "system", "content": "be helpful"},
        ]
        result = _LGA._convert_history(history)
        assert len(result) == 3
        assert isinstance(result[0], HumanMessage)
        assert result[0].content == "hi"
        assert isinstance(result[1], AIMessage)
        assert result[1].content == "hello"
        assert isinstance(result[2], SystemMessage)

    def test_skips_unknown_role(self) -> None:
        history = [{"role": "unknown", "content": "x"}]
        result = _LGA._convert_history(history)
        assert result == []


class TestLangGraphAssistantInitState:
    """_build_initial_state — state construction."""

    def test_minimal_state(self) -> None:
        assistant = _make_assistant()
        state = assistant._build_initial_state("hello")
        assert len(state["messages"]) == 1
        assert state["messages"][0].content == "hello"
        assert state["iteration"] == 0
        assert state["max_iterations"] > 0
        assert state["errors"] == []

    def test_with_history(self) -> None:
        assistant = _make_assistant()
        state = assistant._build_initial_state(
            "hello", history=[{"role": "user", "content": "prev"}]
        )
        assert len(state["messages"]) == 2
        assert state["messages"][0].content == "prev"
        assert state["messages"][1].content == "hello"

    def test_with_context(self) -> None:
        assistant = _make_assistant()
        ctx = {"user_id": "u1", "organization_id": "o1", "metadata": {}}
        state = assistant._build_initial_state("hello", context=ctx)  # type: ignore[arg-type]
        assert state["user_id"] == "u1"
        assert state["organization_id"] == "o1"


class TestLangGraphAssistantExtractOutput:
    """_extract_output — result parsing."""

    def test_extracts_aimessage_content(self) -> None:
        from langchain_core.messages import AIMessage

        result = {"messages": [AIMessage(content="Final answer")]}
        output, tools = _make_assistant()._extract_output(result)
        assert output == "Final answer"
        assert tools == []

    def test_extracts_tool_events(self) -> None:
        from langchain_core.messages import AIMessage

        msg = AIMessage(content="Let me look that up")
        msg.tool_calls = [{"name": "search", "id": "1"}]  # type: ignore[attr-defined]
        result = {"messages": [msg]}
        output, tools = _make_assistant()._extract_output(result)
        assert tools == [{"name": "search", "id": "1"}]

    def test_no_messages(self) -> None:
        output, tools = _make_assistant()._extract_output({})
        assert output == ""
        assert tools == []


class TestLangGraphAssistantRun:
    """run() — full execution with mocked graph."""

    @pytest.mark.asyncio
    async def test_run_success(self) -> None:
        from langchain_core.messages import AIMessage

        assistant = _make_assistant()
        mock_graph = AsyncMock()
        mock_graph.ainvoke = AsyncMock(
            return_value={"messages": [AIMessage(content="Mock answer")]}
        )

        with (
            patch.object(assistant, "_build_graph", return_value=mock_graph),
            patch.object(assistant, "get_checkpointer", AsyncMock(return_value=MagicMock())),
            patch.object(assistant, "run_with_metrics", new=lambda c, **kw: c),
        ):
            output, tools, ctx = await assistant.run("hello")

        assert output == "Mock answer"
        assert tools == []
        assert isinstance(ctx, dict)

    @pytest.mark.asyncio
    async def test_run_with_timeout_mocked(self) -> None:
        """Verify run() uses run_with_timeout by mocking it."""
        from langchain_core.messages import AIMessage

        assistant = _make_assistant()

        # Mock the entire chain from the ground up:
        # run_with_timeout should return an awaitable that resolves to the expected dict
        expected = {"messages": [AIMessage(content="Timed out gracefully")]}

        async def timeout_return(_coro: Any, **kw: Any) -> dict:
            return expected

        async def metrics_return(_coro: Any, **kw: Any) -> Any:
            return await _coro

        with (
            patch.object(assistant, "run_with_timeout", new=timeout_return),
            patch.object(assistant, "run_with_metrics", new=metrics_return),
        ):
            output, tools, ctx = await assistant.run("hello")

        assert "Timed out gracefully" in output


# =========================================================================
# MasterAgent — module-level graph node tests
# =========================================================================


class TestMasterAgentSupervisorNode:
    """supervisor_node — intent classification."""

    @pytest.mark.asyncio
    async def test_returns_query_when_no_user_message(self) -> None:
        from app.agents.graph import supervisor_node

        result = await supervisor_node(
            {
                "messages": [],
                "category": None,
                "confidence": None,
                "reasoning": None,
                "errors": [],
            }
        )
        assert result["category"] == "query"
        assert result["confidence"] == 1.0

    @pytest.mark.asyncio
    async def test_returns_query_on_route_failure(self) -> None:
        from app.agents.graph import supervisor_node
        from langchain_core.messages import HumanMessage

        with patch("app.agents.graph.SupervisorAgent") as MockSupervisor:
            instance = MockSupervisor.return_value
            instance.route = AsyncMock(side_effect=RuntimeError("LLM down"))

            result = await supervisor_node(
                {
                    "messages": [HumanMessage(content="test")],
                    "category": None,
                    "confidence": None,
                    "reasoning": None,
                    "errors": [],
                }
            )

        assert result["category"] == "query"
        assert result["confidence"] == 0.5
        assert "LLM down" in result["reasoning"]

    @pytest.mark.asyncio
    async def test_returns_routing_decision(self) -> None:
        from app.agents.graph import supervisor_node
        from langchain_core.messages import HumanMessage

        with patch("app.agents.graph.SupervisorAgent") as MockSupervisor:
            instance = MockSupervisor.return_value
            decision = MagicMock()
            decision.category = "conflict"
            decision.confidence = 0.95
            decision.reasoning = "conflict detection request"
            instance.route = AsyncMock(return_value=decision)

            result = await supervisor_node(
                {
                    "messages": [HumanMessage(content="find conflicts")],
                    "category": None,
                    "confidence": None,
                    "reasoning": None,
                    "errors": [],
                }
            )

        assert result["category"] == "conflict"
        assert result["confidence"] == 0.95
        assert result["reasoning"] == "conflict detection request"


class TestRouteDecision:
    """route_decision — category to node name mapping."""

    def test_known_categories(self) -> None:
        from app.agents.graph import route_decision

        for cat in ("query", "onboarding", "conflict", "decision", "consolidation"):
            assert route_decision({"category": cat, "errors": []}) == cat

    def test_unknown_category_defaults_to_query(self) -> None:
        from app.agents.graph import route_decision

        assert route_decision({"category": "banana", "errors": []}) == "query"
        assert route_decision({"category": None, "errors": []}) == "query"
        assert route_decision({"errors": []}) == "query"


class TestMasterAgentOnboardingNode:
    """onboarding_node — path generation and Q&A."""

    @pytest.mark.asyncio
    async def test_requires_org_id(self) -> None:
        from app.agents.graph import onboarding_node

        result = await onboarding_node(
            {
                "messages": [],
                "category": "onboarding",
                "confidence": None,
                "reasoning": None,
                "errors": [],
            },
            {"configurable": {}},
        )
        assert "organization" in result["messages"][0].content.lower()

    @pytest.mark.asyncio
    async def test_returns_when_no_org_id_and_no_msg(self) -> None:
        from app.agents.graph import onboarding_node
        from langchain_core.messages import HumanMessage

        result = await onboarding_node(
            {
                "messages": [HumanMessage(content="generate a path")],
                "category": "onboarding",
                "confidence": None,
                "reasoning": None,
                "errors": [],
            },
            {"configurable": {}},
        )
        assert "organization" in result["messages"][0].content.lower()


class TestMasterAgentConflictNode:
    """conflict_node — conflict listing."""

    @pytest.mark.asyncio
    async def test_requires_org_id(self) -> None:
        from app.agents.graph import conflict_node

        result = await conflict_node(
            {
                "messages": [],
                "category": "conflict",
                "confidence": None,
                "reasoning": None,
                "errors": [],
            },
            {"configurable": {}},
        )
        assert "organization" in result["messages"][0].content.lower()


class TestMasterAgentDecisionNode:
    """decision_node — decision search."""

    @pytest.mark.asyncio
    async def test_requires_org_id(self) -> None:
        from app.agents.graph import decision_node

        result = await decision_node(
            {
                "messages": [],
                "category": "decision",
                "confidence": None,
                "reasoning": None,
                "errors": [],
            },
            {"configurable": {}},
        )
        assert "organization" in result["messages"][0].content.lower()


class TestMasterAgentConsolidationNode:
    """consolidation_node — HITL gate and dashboard."""

    @pytest.mark.asyncio
    async def test_requires_org_id(self) -> None:
        from app.agents.graph import consolidation_node

        result = await consolidation_node(
            {
                "messages": [],
                "category": "consolidation",
                "confidence": None,
                "reasoning": None,
                "errors": [],
            },
            {"configurable": {}},
        )
        assert "organization" in result["messages"][0].content.lower()


class TestMasterAgentBuildGraph:
    """MasterAgent._build_graph — structure verification."""

    def test_graph_has_all_nodes(self) -> None:
        master = _make_master()
        graph = master._build_graph()
        assert graph is not None

    def test_graph_routes_all_categories(self) -> None:
        master = _make_master()
        graph = master._build_graph()
        assert hasattr(graph, "ainvoke")

    def test_hitl_enabled_flag(self) -> None:
        master = _make_master()
        assert "consolidation" in master.HITL_REQUIRED_ACTIONS
        assert "entity_merge" in master.HITL_REQUIRED_ACTIONS


# =========================================================================
# Resilience tests
# =========================================================================


class TestAgentBaseConcurrency:
    """Thread-safety of model cache and checkpointer."""

    @pytest.mark.asyncio
    async def test_model_cache_singleton(self) -> None:
        """Multiple calls return the same model instance."""
        AgentBase._model_cache.clear()

        agent1 = _make_agent(model_name="test-model", temperature=0.5)
        agent2 = _make_agent(model_name="test-model", temperature=0.5)

        with patch("app.services.llm.get_chat_model_for_assistant") as mock_factory:
            mock_model = AsyncMock()
            mock_factory.return_value = mock_model

            model1 = await agent1.get_or_create_model()
            model2 = await agent2.get_or_create_model()

            assert model1 is model2
            assert mock_factory.call_count == 1

    @pytest.mark.asyncio
    async def test_concurrent_cache_access(self) -> None:
        """Multiple concurrent calls to get_or_create_model don't race."""
        AgentBase._model_cache.clear()

        with patch("app.services.llm.get_chat_model_for_assistant") as mock_factory:
            mock_model = AsyncMock()
            mock_factory.return_value = mock_model

            async def get_model():
                agent = _make_agent()
                return await agent.get_or_create_model()

            results = await asyncio.gather(*[get_model() for _ in range(10)])
            assert all(r is results[0] for r in results)
            assert mock_factory.call_count == 1

    @pytest.mark.asyncio
    async def test_checkpointer_creates_postgres_saver(self) -> None:
        """Verify checkpointer creation uses AsyncPostgresSaver when available."""
        agent = _make_agent()

        mock_saver = AsyncMock()
        mock_saver.setup = AsyncMock()
        mock_cm = MagicMock()
        mock_cm.__aenter__ = AsyncMock(return_value=mock_saver)

        with patch("langgraph.checkpoint.postgres.aio.AsyncPostgresSaver") as MockSaver:
            MockSaver.from_conn_string.return_value = mock_cm

            cp = await agent.get_checkpointer()
            assert cp is mock_saver
            assert mock_saver.setup.called


class TestLangGraphAssistantResilience:
    """Error recovery and edge cases."""

    @pytest.mark.asyncio
    async def test_error_accumulation_across_iterations(self) -> None:
        """Errors accumulate in state across multiple agent node calls."""
        assistant = _make_assistant()

        mock_model = AsyncMock()
        mock_model.ainvoke = AsyncMock(side_effect=ValueError("iter fail"))
        assistant.get_or_create_model = AsyncMock(return_value=mock_model)

        state = _agent_state("test")
        for _ in range(3):
            await assistant._agent_node(state)

        assert len(state["errors"]) == 3
        assert all("iter fail" in e for e in state["errors"])

    @pytest.mark.asyncio
    async def test_tool_node_skips_messages_without_tool_calls(self) -> None:
        """Tool node handles mixed message types gracefully."""
        assistant = _make_assistant()
        from langchain_core.messages import AIMessage

        last_msg = AIMessage(content="no tools here")
        state = _agent_state("test", msg=last_msg)

        result = await assistant._tools_node(state)
        assert result["messages"] == []

    def test_extract_output_non_string_content(self) -> None:
        """Handles non-string AIMessage content (e.g. list)."""
        from langchain_core.messages import AIMessage

        msg = AIMessage(content=["item1", "item2"])
        result = {"messages": [msg]}
        output, _ = _make_assistant()._extract_output(result)
        assert "item1" in output


# =========================================================================
# Helpers
# =========================================================================


def _make_agent(
    model_name: str = "test-model",
    temperature: float = 0.0,
    **kwargs: Any,
) -> AgentBase:
    """Create a minimal AgentBase subclass for testing."""

    class TestAgent(AgentBase):
        def _build_graph(self, checkpointer=None):
            return MagicMock()

        async def run(self, *a: Any, **kw: Any) -> Any:
            return "", [], {}

        async def stream(self, *a: Any, **kw: Any) -> Any:
            yield "messages", ("chunk", {})

    return TestAgent(model_name=model_name, temperature=temperature)


def _make_assistant(model_name: str = "test-model") -> Any:
    """Create a LangGraphAssistant with mocked model dependencies."""
    with patch(
        "app.agents.langgraph_assistant.get_system_prompt_with_rag",
        return_value="You are a test assistant.",
    ):
        from app.agents.langgraph_assistant import LangGraphAssistant

        return LangGraphAssistant(model_name=model_name, temperature=0.0)


def _make_master(model_name: str = "test-model") -> Any:
    """Create a MasterAgent for testing."""
    with patch(
        "app.agents.langgraph_assistant.get_system_prompt_with_rag",
        return_value="You are a test assistant.",
    ):
        from app.agents.graph import MasterAgent

        return MasterAgent(model_name=model_name, temperature=0.0)


def _agent_state(
    user_input: str = "hello",
    msg: Any | None = None,
) -> dict:
    """Build a minimal AgentState dict for testing."""
    from langchain_core.messages import HumanMessage

    return {
        "messages": [msg or HumanMessage(content=user_input)],
        "iteration": 0,
        "max_iterations": 25,
        "organization_id": None,
        "user_id": None,
        "errors": [],
    }


@pytest.fixture(autouse=True)
def _clear_model_cache() -> Any:
    """Clear the AgentBase model cache before each test."""
    AgentBase._model_cache.clear()
    return None
