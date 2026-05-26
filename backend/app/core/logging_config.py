"""Structured JSON logging configuration using structlog."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable
from uuid import UUID

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
import structlog
from structlog.types import EventDict, WrappedLogger

from app.core.logging import PiiRedactionFilter

# Re-use PII patterns from logging.py for redaction
_PII_PATTERNS = [(p[0], p[1]) for p in PiiRedactionFilter.PATTERNS]


def pii_redaction_processor(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """Structlog processor to redact PII from log keys and messages."""
    def redact(val: Any) -> Any:
        if not isinstance(val, str):
            return val
        for pattern, replacement in _PII_PATTERNS:
            val = pattern.sub(replacement, val)
        return val

    # Redact event message
    if "event" in event_dict:
        event_dict["event"] = redact(event_dict["event"])

    # Redact key-value pairs
    for key, value in list(event_dict.items()):
        if key != "event":
            event_dict[key] = redact(value)

    return event_dict


def configure_structlog(environment: str = "production") -> None:
    """Configure structlog for JSON logging in production and pretty console logs in dev."""
    processors: list[Callable[[WrappedLogger, str, EventDict], EventDict | str | bytes]] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        pii_redaction_processor,
    ]

    if environment == "production":
        # Production JSON output
        processors.extend([
            structlog.processors.dict_tracebacks,
            structlog.processors.JSONRenderer(),
        ])
    else:
        # Dev pretty console output
        processors.append(structlog.dev.ConsoleRenderer())

    structlog.configure(
        processors=processors,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Setup stdlib logging to bridge through structlog or filter PII
    logging.basicConfig(level=logging.INFO)
    root = logging.getLogger()
    if not any(isinstance(f, PiiRedactionFilter) for f in root.filters):
        root.addFilter(PiiRedactionFilter())


def get_logger(name: str) -> structlog.BoundLogger:
    """Return a configured structlog logger."""
    return structlog.get_logger(name)


def bind_org_context(org_id: UUID | str, user_id: UUID | str | None = None) -> None:
    """Bind organization and user context to current async context variables."""
    structlog.contextvars.bind_contextvars(
        org_id=str(org_id),
        user_id=str(user_id) if user_id else None
    )


def clear_context() -> None:
    """Clear the structlog context variables for the current context."""
    structlog.contextvars.clear_contextvars()


class StructlogMiddleware(BaseHTTPMiddleware):
    """FastAPI Middleware to inject request context and log requests using structlog."""

    async def dispatch(self, request: Request, call_next: Callable[[Request], Any]) -> Response:
        import uuid
        request_id = str(uuid.uuid4())

        # Bind request-level variables
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            client_ip=request.client.host if request.client else "unknown",
        )

        logger = get_logger("http_request")
        logger.info("request_started")

        start_time = time.perf_counter()
        try:
            response: Response = await call_next(request)
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)

            structlog.contextvars.bind_contextvars(
                status_code=response.status_code,
                duration_ms=duration_ms,
            )
            logger.info("request_finished")
            return response
        except Exception as e:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            structlog.contextvars.bind_contextvars(
                status_code=500,
                duration_ms=duration_ms,
                error=str(e),
            )
            logger.error("request_failed")
            raise e
        finally:
            structlog.contextvars.clear_contextvars()
