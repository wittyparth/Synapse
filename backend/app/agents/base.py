"""AgentBase — shared base for all Synapse LangGraph agents.

Provides model singleton, async checkpointer, Prometheus/LangSmith observability,
token extraction, iteration guards, and execution timeouts.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import logfire
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from app.core.config import settings
from app.core.metrics import (
    agent_duration_seconds,
    agent_invocations_total,
    agent_timeout_total,
    agent_token_usage_total,
)

logger = logging.getLogger(__name__)


class AgentBase:
    """Shared base for all Synapse LangGraph agents.

    Provides:
    - ``get_or_create_model()`` — singleton-per-config model with tools bound
    - ``get_checkpointer()`` — async Postgres saver (thread-safe), MemorySaver fallback
    - ``run_with_metrics()`` — wraps any coroutine with Prometheus + Logfire observability
    - ``extract_tokens()`` — records token usage from LLM responses into Prometheus
    - ``run_with_timeout()`` — enforces a max duration on graph execution
    - ``validate_state()`` — pre/post-condition checks on state schemas

    Subclasses define:
    - ``get_tools()`` — return the list of LangChain tools for this agent
    - ``_build_graph()`` — return a compiled StateGraph
    - ``agent_name`` — human-readable name for metrics labels
    """

    # Class-level singleton cache keyed by (model_name, temperature)
    _model_cache: dict[tuple[str, float], Any] = {}
    _model_cache_lock = asyncio.Lock()

    def __init__(
        self,
        model_name: str | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
    ):
        self.model_name = model_name or settings.AI_MODEL
        self.temperature = temperature or settings.AI_TEMPERATURE
        self.system_prompt = system_prompt
        self._graph: Any = None
        self._checkpointer: Any = MemorySaver()
        self._checkpointer_ready: bool = False
        self._setup_lock = asyncio.Lock()

    # ── Identification ────────────────────────────────────────────────

    @property
    def agent_name(self) -> str:
        return self.__class__.__name__

    # ── Model singleton ───────────────────────────────────────────────

    async def get_or_create_model(self) -> Any:
        """Return a cached model instance keyed by ``(model_name, temperature)``.

        Creates the model on first call and binds tools from ``get_tools()``.
        Thread-safe via ``asyncio.Lock``.
        """
        key = (self.model_name, self.temperature)
        async with self._model_cache_lock:
            if key not in self._model_cache:
                from app.services.llm import get_chat_model_for_assistant

                model = get_chat_model_for_assistant(
                    model=self.model_name,
                    temperature=self.temperature,
                )
                tools = self.get_tools()
                if tools:
                    model = model.bind_tools(tools)
                self._model_cache[key] = model
            return self._model_cache[key]

    def get_tools(self) -> list[Any]:
        """Override in subclasses to provide agent-specific tools.

        Returns an empty list by default for agents that don't use tools.
        """
        return []

    # ── Checkpointer (async Postgres, thread-safe setup) ──────────────

    async def get_checkpointer(self) -> Any:
        """Return an AsyncPostgresSaver with thread-safe one-time setup.

        Uses ``from_conn_string`` to create a persistent connection pool;
        falls back to ``MemorySaver`` if Postgres is unavailable.
        """
        try:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

            # Lazily initialise the Postgres saver on first call
            if not hasattr(self, "_pg_saver") or self._pg_saver is None:
                cm = AsyncPostgresSaver.from_conn_string(settings.DATABASE_URL)
                self._pg_saver = await cm.__aenter__()

            async with self._setup_lock:
                if not self._checkpointer_ready:
                    await self._pg_saver.setup()
                    self._checkpointer_ready = True

            return self._pg_saver

        except Exception:
            logger.warning(
                "Postgres checkpointer unavailable, falling back to MemorySaver",
                exc_info=True,
            )
            return MemorySaver()

    # ── Observability ─────────────────────────────────────────────────

    async def run_with_metrics(
        self,
        coro: Any,
        *,
        method: str = "run",
        extra_labels: dict[str, str] | None = None,
    ) -> Any:
        """Execute *coro* wrapped with Prometheus counters and a Logfire span.

        Records invocation count, duration, and success/failure status.
        """
        labels = {"agent_type": self.agent_name, **(extra_labels or {})}
        agent_invocations_total.labels(**labels, status="started").inc()
        start = time.monotonic()
        span_name = f"{self.agent_name}.{method}"

        with logfire.span(span_name, model=self.model_name, temperature=self.temperature):
            try:
                result = await coro
                agent_invocations_total.labels(**labels, status="success").inc()
                return result
            except asyncio.CancelledError:
                agent_invocations_total.labels(**labels, status="cancelled").inc()
                raise
            except Exception:
                agent_invocations_total.labels(**labels, status="failure").inc()
                raise
            finally:
                elapsed = time.monotonic() - start
                agent_duration_seconds.labels(**labels).observe(elapsed)

    def extract_tokens(self, response: Any) -> dict | None:
        """Record token usage from an LLM response into Prometheus.

        Accepts LangChain ``AIMessage`` with ``usage_metadata``.
        Returns the usage metadata dict if present, otherwise ``None``.
        """
        usage = None
        prompt_tokens = 0
        completion_tokens = 0

        if hasattr(response, "usage_metadata") and response.usage_metadata is not None:
            usage = response.usage_metadata
            if isinstance(usage, dict):
                prompt_tokens = usage.get("input_tokens", 0) or usage.get("prompt_tokens", 0) or 0
                completion_tokens = (
                    usage.get("output_tokens", 0) or usage.get("completion_tokens", 0) or 0
                )
            else:
                prompt_tokens = (
                    getattr(usage, "input_tokens", 0) or getattr(usage, "prompt_tokens", 0) or 0
                )
                completion_tokens = (
                    getattr(usage, "output_tokens", 0)
                    or getattr(usage, "completion_tokens", 0)
                    or 0
                )

        if prompt_tokens or completion_tokens:
            labels = {"agent_type": self.agent_name}
            agent_token_usage_total.labels(**labels, token_type="prompt").inc(prompt_tokens)
            agent_token_usage_total.labels(**labels, token_type="completion").inc(completion_tokens)
            agent_token_usage_total.labels(**labels, token_type="total").inc(
                prompt_tokens + completion_tokens
            )

        return usage

    # ── Execution guardrails ──────────────────────────────────────────

    @staticmethod
    async def run_with_timeout(
        coro: Any,
        *,
        timeout: float | None = None,
        agent_name: str = "unknown",
    ) -> Any:
        resolved_timeout = timeout if timeout is not None else settings.AI_GRAPH_TIMEOUT
        """Run *coro* with a timeout, returning a graceful error on expiry."""
        try:
            return await asyncio.wait_for(coro, timeout=resolved_timeout)
        except TimeoutError:
            logger.error("Agent %s timed out after %.1fs", agent_name, resolved_timeout)
            agent_timeout_total.labels(agent_type=agent_name).inc()
            return {
                "messages": [
                    AIMessage(
                        content="Request timed out. "
                        "Please try a simpler query or split your question into parts."
                    )
                ]
            }

    @staticmethod
    def validate_state(state: dict, *, required_fields: list[str] | None = None) -> list[str]:
        """Return a list of validation errors for *state*.

        Checks that all ``required_fields`` are present and non-None.
        """
        errors: list[str] = []
        for field in required_fields or []:
            if field not in state or state[field] is None:
                errors.append(f"Missing required state field: {field}")
        return errors

    # ── Subclass interface ───────────────────────────────────────────

    def _build_graph(self, checkpointer: Any | None = None) -> Any:
        raise NotImplementedError

    async def run(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    async def stream(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError
