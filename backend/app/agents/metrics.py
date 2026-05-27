"""AgentMetrics context manager — wraps agent invocations with full observability.

Usage::

    async with AgentMetrics("conflict_detection", method="run") as am:
        result = await agent._graph.ainvoke(input_data)

After the block, ``am.duration``, ``am.status``, and ``am.tokens`` are available.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import logfire

from app.core.metrics import (
    agent_duration_seconds,
    agent_invocations_total,
    agent_token_usage_total,
)


class AgentMetrics:
    """Context manager wrapping an agent invocation with Prometheus + Logfire.

    Records:
    - Invocation count (``synapse_agent_invocations_total``)
    - Duration histogram (``synapse_agent_duration_seconds``)
    - Token usage (``synapse_agent_token_usage_total``)
    - Logfire span for trace correlation

    Attributes:
        duration: Wall-clock duration in seconds (set after ``__aexit__``).
        status: Outcome string — one of ``success``, ``failure``, ``cancelled``.
        tokens: Dict with ``prompt``, ``completion``, ``total`` token counts.
    """

    def __init__(
        self,
        agent_name: str,
        *,
        method: str = "run",
        extra_labels: dict[str, str] | None = None,
    ) -> None:
        self.agent_name = agent_name
        self.method = method
        self.extra_labels = extra_labels or {}
        self.duration: float = 0.0
        self.status: str = "unknown"
        self.tokens: dict[str, int] = {"prompt": 0, "completion": 0, "total": 0}

    async def __aenter__(self) -> AgentMetrics:
        self._start = time.monotonic()
        self._span = logfire.span(f"{self.agent_name}.{self.method}")
        self._span.__enter__()
        self._labels = {"agent_type": self.agent_name, **self.extra_labels}
        agent_invocations_total.labels(**self._labels, status="started").inc()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: Any,
    ) -> None:
        self.duration = time.monotonic() - self._start

        if exc_type is asyncio.CancelledError:
            self.status = "cancelled"
        elif exc_type is not None:
            self.status = "failure"
        else:
            self.status = "success"

        agent_invocations_total.labels(**self._labels, status=self.status).inc()
        agent_duration_seconds.labels(**self._labels).observe(self.duration)

        prompt_tokens = self.tokens.get("prompt", 0)
        completion_tokens = self.tokens.get("completion", 0)
        if prompt_tokens or completion_tokens:
            agent_token_usage_total.labels(**self._labels, token_type="prompt").inc(prompt_tokens)
            agent_token_usage_total.labels(**self._labels, token_type="completion").inc(
                completion_tokens
            )
            agent_token_usage_total.labels(**self._labels, token_type="total").inc(
                prompt_tokens + completion_tokens
            )

        self._span.__exit__(exc_type, exc_val, exc_tb)

    def record_tokens(self, prompt: int = 0, completion: int = 0) -> None:
        """Accumulate token counts (can be called multiple times)."""
        self.tokens["prompt"] += prompt
        self.tokens["completion"] += completion
        self.tokens["total"] += prompt + completion
