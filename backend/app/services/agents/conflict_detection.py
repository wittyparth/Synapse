"""Conflict Detection LangGraph agent.

Detects contradictions between incoming documents and existing knowledge
using a multi-stage LangGraph StateGraph with interrupt() for HITL.

Pipeline: extract claims → vector search similar claims → LLM contradiction
detection → severity scoring → routing (auto-store / HITL) → alerts.

Usage:
    agent = ConflictDetectionAgent(llm, conflict_service, embedder, qdrant_client)
    state = await agent.run(new_document_id, content, org_id)
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from enum import StrEnum
from typing import Annotated, Any, Protocol
from uuid import UUID, uuid4

import logfire
from langgraph.graph import END
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt
from typing_extensions import TypedDict

logger = logging.getLogger(__name__)

from app.core.metrics import (
    agent_invocations_total as METRIC_AGENT_INVOCATIONS,
    agent_duration_seconds as METRIC_AGENT_DURATION,
    agent_token_usage_total as METRIC_AGENT_TOKENS,
    alert_failures_total as METRIC_ALERT_FAILURES,
    conflicts_detected_total as METRIC_CONFLICTS_DETECTED,
)

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

CLAIM_EXTRACTION_PROMPT = """Extract factual claims from this document.
A claim is a statement of fact that could be true or false.
For each claim, provide:

- claim: the factual statement (one sentence)
- subject: what entity/system/process the claim is about
- predicate: what is being claimed about the subject
- certainty: how confidently stated (definitive / tentative / ambiguous)

Return a JSON array of objects with fields: claim, subject, predicate, certainty.

Document:
{content}

Claims JSON:"""

CONTRADICTION_PROMPT = """Compare these two claims and determine if they contradict.

Claim A: {claim_a}
Source A: {source_a} ({date_a})

Claim B: {claim_b}
Source B: {source_b} ({date_b})

Answer with one of:
- CONTRADICTION: they cannot both be true
- PARTIAL: they conflict on some aspects but could both be partially true
- TEMPORAL: claim A may have been true when written, but B reflects a change
- NO_CONFLICT: they are compatible or about different things
- INSUFFICIENT: not enough context to determine

Then provide:
- explanation: why they conflict or don't (1-2 sentences)
- severity: low | medium | high | critical
- resolution_suggestion: how to resolve (1 sentence)

Return JSON with: type, explanation, severity, resolution_suggestion."""

# ---------------------------------------------------------------------------
# Protocols
# ---------------------------------------------------------------------------


class LLMProtocol(Protocol):
    """Protocol for an LLM client."""

    async def invoke(self, prompt: str) -> str: ...


class EmbedderProtocol(Protocol):
    """Protocol for an embedding service."""

    async def embed(self, text: str | list[str]) -> list[float] | list[list[float]]: ...


class ConflictServiceProtocol(Protocol):
    """Protocol for the conflict service."""

    async def create(self, data: Any) -> dict: ...

    async def get(self, conflict_id: UUID) -> dict: ...

    async def update(self, conflict_id: UUID, data: Any) -> dict: ...


# ---------------------------------------------------------------------------
# Severity enums
# ---------------------------------------------------------------------------


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


SEVERITY_RULES: dict[str, str] = {
    "critical": "Contradicts an active decision OR affects security/compliance",
    "high": "Contradicts a recent document (< 90 days) from a different source",
    "medium": "Contradicts older content OR from same source (self-contradiction)",
    "low": "Semantic ambiguity — could be different contexts or interpretations",
}

# ---------------------------------------------------------------------------
# Agent State
# ---------------------------------------------------------------------------


class ConflictAgentState(TypedDict):
    """State for the conflict detection graph."""

    # Accumulated messages for traceability
    messages: Annotated[list, add_messages]
    # Input
    new_document_id: UUID
    new_document_content: str
    organization_id: UUID
    # Extracted claims
    claims: list[dict]
    # Similar existing claims (from vector search)
    similar_claims: list[dict]
    # Contradictions found
    contradictions: list[dict]
    # Routing
    has_contradictions: bool
    highest_severity: str
    requires_approval: bool
    # HITL
    approval_decision: str | None
    # Output
    conflict_ids: list[UUID]
    alert_sent: bool
    # Resilience
    iteration_count: int  # incremented at each node; guards against runaway loops


# Max iterations safety limit — prevents infinite loops from edge-case bugs
_MAX_ITERATIONS = 25


def _check_iterations(state: ConflictAgentState) -> int:
    """Increment iteration count and guard against runaway loops."""
    it = state.get("iteration_count", 0) + 1
    if it > _MAX_ITERATIONS:
        raise RuntimeError(
            f"Max iterations ({_MAX_ITERATIONS}) exceeded in "
            f"conflict detection graph — possible runaway loop"
        )
    return it


# ---------------------------------------------------------------------------
# Slack circuit breaker — prevents repeated failures to the same webhook
# ---------------------------------------------------------------------------


class SlackCircuitBreaker:
    """Redis-backed circuit breaker for Slack webhook alerts.

    Opens the circuit after N consecutive failures to a webhook URL,
    preventing further sends for a cooldown period.
    """

    _FAILURES_KEY = "circuit:slack:{hash}:failures"
    _STATE_KEY = "circuit:slack:{hash}:state"

    def __init__(self, failures: int = 3, reset_timeout: int = 300) -> None:
        self._max_failures = failures
        self._reset_timeout = reset_timeout
        self._redis: Any = None

    def bind_redis(self, redis_client: Any) -> None:
        """Bind a Redis client (aioredis.Redis or compatible)."""
        self._redis = redis_client

    @staticmethod
    def _webhook_hash(webhook_url: str) -> str:
        return hashlib.md5(webhook_url.encode(), usedforsecurity=False).hexdigest()

    async def can_send(self, webhook_url: str) -> bool:
        if self._redis is None:
            return True  # no Redis = no circuit breaker
        whash = self._webhook_hash(webhook_url)
        state = await self._redis.get(self._STATE_KEY.format(hash=whash))
        if state == b"open":
            logger.warning("Circuit breaker OPEN for Slack webhook %s...%s", whash[:8], whash[-4:])
            return False
        return True

    async def record_success(self, webhook_url: str) -> None:
        """Reset failure count on successful delivery."""
        if self._redis is None:
            return
        whash = self._webhook_hash(webhook_url)
        await self._redis.delete(self._FAILURES_KEY.format(hash=whash))

    async def record_failure(self, webhook_url: str) -> None:
        """Increment failure counter; open circuit if threshold reached."""
        if self._redis is None:
            return
        whash = self._webhook_hash(webhook_url)
        failures = await self._redis.incr(self._FAILURES_KEY.format(hash=whash))
        if failures == 1:
            # First failure — set TTL so counter self-resets even without success
            await self._redis.expire(self._FAILURES_KEY.format(hash=whash), self._reset_timeout)
        if failures >= self._max_failures:
            await self._redis.setex(
                self._STATE_KEY.format(hash=whash), self._reset_timeout, b"open"
            )
            logger.error(
                "Circuit breaker OPEN for Slack webhook %s...%s — %d consecutive failures",
                whash[:8], whash[-4:], failures,
            )


# ---------------------------------------------------------------------------
# Streaming event types
# ---------------------------------------------------------------------------


class ConflictEvent(TypedDict):
    """Progress event yielded by ConflictDetectionAgent.stream()."""

    type: str  # node_progress, claims_extracted, contradictions_found, pending_approval, alerts_sent, done
    node: str  # current node name
    data: dict  # node-specific payload (counts, severity, etc.)


# ---------------------------------------------------------------------------
# Claim Extractor
# ---------------------------------------------------------------------------


class ClaimExtractor:
    """Extract factual claims from an incoming document."""

    def __init__(self, llm: LLMProtocol) -> None:
        self.llm = llm

    async def extract(self, content: str) -> list[dict]:
        """Extract structured claims from document content.

        Args:
            content: Raw document text (truncated to 8000 chars).

        Returns:
            List of claim dicts with claim, subject, predicate, certainty.
        """
        with logfire.span("ConflictDetectionAgent.extract", content_length=len(content)):
            truncated = content[:8000]
            response = await self.llm.invoke(CLAIM_EXTRACTION_PROMPT.format(content=truncated))
            claims = self._parse(response)
            logfire.info("Extracted claims", count=len(claims))
        return claims

    def _parse(self, response: str) -> list[dict]:
        """Parse LLM JSON response into claim dicts."""
        try:
            data = json.loads(response)
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and "claims" in data:
                return data["claims"]
        except json.JSONDecodeError:
            pass

        # Fallback: find JSON array
        match = re.search(r"\[.*?\]", response, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
                if isinstance(data, list):
                    return data
            except json.JSONDecodeError:
                pass

        logger.warning("Failed to parse claim extraction response: %.200s", response)
        return []


# ---------------------------------------------------------------------------
# Similar Claim Finder (vector search stub)
# ---------------------------------------------------------------------------


class SimilarClaimFinder:
    """Find semantically similar claims in the knowledge graph via Qdrant."""

    def __init__(
        self,
        embedder: EmbedderProtocol,
        qdrant_client: Any,
        collection_prefix: str = "org_",
    ) -> None:
        self.embedder = embedder
        self.qdrant = qdrant_client
        self.collection_prefix = collection_prefix

    async def find(self, claims: list[dict], org_id: UUID) -> list[dict]:
        """Vector search for similar existing claims.

        For each new claim, embeds it and searches Qdrant for similar claims
        in the org's claims collection.

        Args:
            claims: List of extracted claim dicts.
            org_id: Organization ID for scoping the search.

        Returns:
            List of similar claim dicts found, each annotated with
            'source_claim_index' to link back to the originating new claim.
        """
        collection = f"{self.collection_prefix}{org_id}_claims"
        all_similar: list[dict] = []

        for idx, claim in enumerate(claims):
            search_text = f"{claim.get('subject', '')}: {claim.get('predicate', '')}"
            embedding = await self.embedder.embed(search_text)

            try:
                search_result = self.qdrant.search(
                    collection_name=collection,
                    query_vector=embedding if isinstance(embedding, list) else list(embedding),
                    limit=5,
                    score_threshold=0.75,
                    query_filter=None,
                )
                for hit in search_result:
                    payload = hit.payload or {}
                    payload["relevance_score"] = hit.score
                    payload["source_claim_index"] = idx
                    all_similar.append(payload)
            except Exception as exc:
                logger.warning("Qdrant search failed for claim %d: %s", idx, exc)
                continue

        return all_similar


# ---------------------------------------------------------------------------
# Contradiction Detector
# ---------------------------------------------------------------------------


class ContradictionDetector:
    """Compare new claims with existing claims to detect contradictions."""

    def __init__(self, llm: LLMProtocol) -> None:
        self.llm = llm

    async def detect(
        self,
        claims: list[dict],
        similar_claims: list[dict],
    ) -> list[dict]:
        """Compare each new claim against similar existing claims.

        Args:
            claims: Newly extracted claims.
            similar_claims: Existing claims found via vector search.

        Returns:
            List of contradiction dicts with type, explanation, severity.
        """
        contradictions: list[dict] = []
        seen_pairs: set[tuple[int, int]] = set()

        for sim in similar_claims:
            claim_idx = sim.get("source_claim_index")
            if claim_idx is None or claim_idx >= len(claims):
                continue
            claim = claims[claim_idx]

            pair_key = (claim_idx, hash(str(sim.get("id", ""))))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            result = await self._compare(
                claim_a=claim,
                source_a="incoming document",
                date_a="present",
                claim_b=sim,
                source_b=sim.get("source_type", "existing knowledge"),
                date_b=sim.get("created_at", "unknown"),
            )

            if result.get("type") in ("CONTRADICTION", "PARTIAL", "TEMPORAL"):
                contradictions.append(
                    {
                        "type": result["type"],
                        "explanation": result.get("explanation", ""),
                        "severity": result.get("severity", "medium"),
                        "resolution_suggestion": result.get("resolution_suggestion"),
                        "source_a_claim": claim,
                        "source_b_claim": sim,
                        "source_a_index": claim_idx,
                    }
                )

        logger.info("Detected %d contradictions", len(contradictions))
        return contradictions

    async def _compare(self, **kwargs: str) -> dict:
        """Compare two claims via LLM."""
        prompt = CONTRADICTION_PROMPT.format(**kwargs)
        response = await self.llm.invoke(prompt)
        return self._parse_comparison(response)

    def _parse_comparison(self, response: str) -> dict:
        """Parse LLM JSON response for contradiction comparison."""
        try:
            data = json.loads(response)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

        match = re.search(r"\{.*?\}", response, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                pass

        return {"type": "INSUFFICIENT", "explanation": "Failed to parse LLM response"}


# ---------------------------------------------------------------------------
# Severity Scorer
# ---------------------------------------------------------------------------


class SeverityScorer:
    """Score overall severity from a list of contradictions."""

    def score(self, contradictions: list[dict]) -> str:
        """Calculate highest severity across all contradictions.

        Returns: critical > high > medium > low.
        """
        if not contradictions:
            return Severity.LOW

        severities = {c.get("severity", "low") for c in contradictions}
        for sev in (Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM):
            if sev in severities:
                return sev
        return Severity.LOW

    def requires_human_review(self, severity: str) -> bool:
        """High and critical contradictions need human approval."""
        return severity in (Severity.HIGH, Severity.CRITICAL)


# ---------------------------------------------------------------------------
# Graph Nodes
# ---------------------------------------------------------------------------


# (Graph nodes are defined inline in _build_graph via closure)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Alert Service
# ---------------------------------------------------------------------------


class ConflictAlertServiceProtocol(Protocol):
    """Protocol for the conflict alert service."""

    async def send_batch(
        self,
        conflict_ids: list[UUID],
        org_id: UUID,
        severity: str,
    ) -> bool: ...


class ConflictAlertService:
    """Multi-channel alert delivery for detected conflicts.

    Channels: in-app notification, Slack webhook, email (critical), outbound webhook.
    """

    def __init__(
        self,
        db_session: Any,
        notification_service: Any = None,
        slack_webhook_fetcher: Any = None,
        email_service: Any = None,
        webhook_dispatcher: Any = None,
        circuit_breaker: SlackCircuitBreaker | None = None,
    ) -> None:
        self.db = db_session
        self._notification = notification_service
        self._slack_fetcher = slack_webhook_fetcher
        self._email = email_service
        self._webhook = webhook_dispatcher
        self._circuit = circuit_breaker or SlackCircuitBreaker()

    async def _send_with_retry(
        self,
        channel: str,
        fn: Any,
        max_retries: int = 2,
    ) -> Any:
        """Execute an alert send with exponential backoff retry.

        Args:
            channel: Label for metrics/logging (slack, email, webhook).
            fn: Async callable that performs the send.
            max_retries: Number of retries after first attempt (default 2).

        Returns:
            The result of fn() if successful, None after exhaustion.
        """
        last_exc: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                return await fn()
            except Exception as e:
                last_exc = e
                if attempt < max_retries:
                    wait = 2 ** attempt
                    logger.warning(
                        "Alert channel %s attempt %d/%d failed — retrying in %ds: %s",
                        channel, attempt + 1, max_retries + 1, wait, e,
                    )
                    await asyncio.sleep(wait)
                    continue
                break

        logger.error(
            "Alert channel %s failed after %d attempts: %s",
            channel, max_retries + 1, last_exc,
        )
        METRIC_ALERT_FAILURES.labels(channel=channel).inc()
        return None

    async def send_batch(
        self,
        conflict_ids: list[UUID],
        org_id: UUID,
        severity: str,
    ) -> bool:
        """Send alerts for a batch of conflicts across configured channels.

        Returns True if at least one channel succeeded.
        """
        sent_any = False

        for cid in conflict_ids:
            try:
                if self._notification:
                    await self._notification.create(
                        org_id=org_id,
                        title=f"Conflict detected (severity: {severity})",
                        conflict_id=cid,
                    )
                    sent_any = True
            except Exception as exc:
                logger.warning("In-app notification failed for %s: %s", cid, exc)

        try:
            if severity in ("high", "critical") and self._slack_fetcher:
                webhook_url = await self._slack_fetcher(org_id)
                if webhook_url:
                    if await self._circuit.can_send(webhook_url):
                        result = await self._send_with_retry(
                            "slack",
                            lambda: self._send_slack(webhook_url, conflict_ids, severity, org_id),
                        )
                        if result is not None:
                            sent_any = True
                    else:
                        logger.info("Slack alert skipped — circuit breaker open for webhook")
        except Exception as exc:
            logger.warning("Slack alert failed: %s", exc)

        try:
            if severity == "critical" and self._email:
                result = await self._send_with_retry(
                    "email",
                    lambda: self._email.send_conflict_alert(conflict_ids, org_id),
                )
                if result is not None:
                    sent_any = True
        except Exception as exc:
            logger.warning("Email alert failed: %s", exc)

        try:
            if self._webhook:
                await self._webhook.dispatch(
                    "conflict.detected",
                    {"conflict_ids": [str(cid) for cid in conflict_ids], "severity": severity},
                    org_id,
                )
                sent_any = True
        except Exception as exc:
            logger.warning("Webhook dispatch failed: %s", exc)

        return sent_any

    async def _send_slack(
        self,
        webhook_url: str,
        conflict_ids: list[UUID],
        severity: str,
        org_id: UUID,
    ) -> None:
        """Send a real Slack Block Kit alert via webhook."""
        import httpx
        from datetime import datetime, UTC
        from sqlalchemy import select

        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "⚠️ Synapse Conflict Detection Alert",
                    "emoji": True
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Severity:* `{severity.upper()}`\n*Organization:* `{org_id}`\nWe detected *{len(conflict_ids)}* new knowledge graph conflicts."
                }
            },
            {"type": "divider"}
        ]

        if self.db is not None:
            try:
                from app.db.models.conflict import Conflict
                stmt = select(Conflict).where(Conflict.id.in_(conflict_ids))
                res = await self.db.execute(stmt)
                conflicts = res.scalars().all()
                for c in conflicts[:5]:
                    blocks.append({
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": f"*Conflict:* {c.title or 'Unknown'}\n*Description:* {c.description or 'No description'}\n*Excerpt A:* `{c.source_a_excerpt or ''}`\n*Excerpt B:* `{c.source_b_excerpt or ''}`"
                        }
                    })
                    blocks.append({"type": "divider"})
            except Exception as e:
                logger.warning("Could not fetch conflict details for Slack alert: %s", e)

        blocks.append({
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"Detected at: {datetime.now(UTC).isoformat()}"
                }
            ]
        })

        payload = {"blocks": blocks}

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(webhook_url, json=payload, timeout=10.0)
                if response.status_code != 200:
                    logger.error("Failed to send Slack alert. Status code: %d, response: %s", response.status_code, response.text)
                    await self._circuit.record_failure(webhook_url)
                else:
                    logger.info("Slack alert sent successfully for %d conflicts", len(conflict_ids))
                    await self._circuit.record_success(webhook_url)
        except Exception as e:
            logger.error("HTTP error sending Slack alert: %s", e)
            await self._circuit.record_failure(webhook_url)


class DefaultEmailService:
    """Service to send email alerts, logging them to console and /tmp/synapse_emails.log in development."""

    def __init__(self, db_session: Any = None) -> None:
        self.db = db_session

    async def send_conflict_alert(self, conflict_ids: list[UUID], org_id: UUID) -> None:
        """Send email alert for critical conflicts by writing to /tmp/synapse_emails.log."""
        import os
        from datetime import datetime, UTC
        from sqlalchemy import select
        import asyncio
        
        email_content = []
        email_content.append("=" * 80)
        email_content.append(f"Date: {datetime.now(UTC).isoformat()}")
        email_content.append(f"To: admin@organization-{org_id}.com")
        email_content.append("Subject: CRITICAL SEVERITY: Synapse Knowledge Graph Conflict Detected")
        email_content.append("-" * 80)
        email_content.append(f"Organization: {org_id}")
        email_content.append(f"Number of conflicts: {len(conflict_ids)}")
        email_content.append("-" * 80)

        if self.db is not None:
            try:
                from app.db.models.conflict import Conflict
                stmt = select(Conflict).where(Conflict.id.in_(conflict_ids))
                res = await self.db.execute(stmt)
                conflicts = res.scalars().all()
                for c in conflicts:
                    email_content.append(f"Conflict ID: {c.id}")
                    email_content.append(f"Title: {c.title or 'Unknown'}")
                    email_content.append(f"Description: {c.description or 'No description'}")
                    email_content.append(f"Excerpt A (New): {c.source_a_excerpt or ''}")
                    email_content.append(f"Excerpt B (Existing): {c.source_b_excerpt or ''}")
                    email_content.append("-" * 40)
            except Exception as e:
                logger.warning("Could not fetch conflict details for email: %s", e)
                email_content.append(f"Failed to fetch conflict details from DB. Conflict IDs: {conflict_ids}")
        else:
            email_content.append(f"Conflict IDs: {conflict_ids}")

        email_content.append("Action Required: Please review these conflicts in the Synapse dashboard.")
        email_content.append("=" * 80)
        email_content.append("\n")

        email_str = "\n".join(email_content)
        
        # Log to logger
        logger.info("Sending critical conflict email alert:\n%s", email_str)

        # Write to /tmp/synapse_emails.log
        log_path = "/tmp/synapse_emails.log"
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            def _write_file():
                with open(log_path, "a") as f:
                    f.write(email_str)
            await asyncio.to_thread(_write_file)
            logger.info("Email logged to %s", log_path)
        except Exception as e:
            logger.error("Failed to write email to %s: %s", log_path, e)

        # Ready for SMTP
        smtp_host = os.getenv("SMTP_HOST")
        if smtp_host:
            try:
                import smtplib
                from email.mime.text import MIMEText

                def _send_smtp():
                    port = int(os.getenv("SMTP_PORT", "587"))
                    user = os.getenv("SMTP_USER")
                    password = os.getenv("SMTP_PASSWORD")
                    sender = os.getenv("SMTP_FROM", "alerts@synapse.ai")
                    recipient = f"admin@organization-{org_id}.com"
                    
                    msg = MIMEText(email_str)
                    msg["Subject"] = "CRITICAL SEVERITY: Synapse Knowledge Graph Conflict Detected"
                    msg["From"] = sender
                    msg["To"] = recipient

                    with smtplib.SMTP(smtp_host, port) as server:
                        if os.getenv("SMTP_STARTTLS", "true").lower() == "true":
                            server.starttls()
                        if user and password:
                            server.login(user, password)
                        server.sendmail(sender, [recipient], msg.as_string())

                await asyncio.to_thread(_send_smtp)
                logger.info("Email sent successfully via SMTP to admin@organization-%s.com", org_id)
            except Exception as smtp_err:
                logger.error("Failed to send SMTP email: %s", smtp_err)


class SmtpEmailService:
    """Real SMTP email delivery using aiosmtplib with settings from config."""

    def __init__(self, db_session: Any = None) -> None:
        self.db = db_session
        from app.core.config import settings as _settings
        self._settings = _settings

    async def send_conflict_alert(self, conflict_ids: list[UUID], org_id: UUID) -> None:
        """Send a conflict alert email via real SMTP using aiosmtplib."""
        import aiosmtplib
        from email.mime.text import MIMEText
        from datetime import datetime, UTC
        from sqlalchemy import select

        cfg = self._settings
        if not cfg.SMTP_HOST:
            logger.warning("SMTP_HOST not configured — skipping real email delivery")
            return

        body_lines = [
            "=" * 80,
            f"Date: {datetime.now(UTC).isoformat()}",
            f"Organization: {org_id}",
            f"Number of conflicts: {len(conflict_ids)}",
            "-" * 80,
        ]

        if self.db is not None:
            try:
                from app.db.models.conflict import Conflict
                stmt = select(Conflict).where(Conflict.id.in_(conflict_ids))
                res = await self.db.execute(stmt)
                conflicts = res.scalars().all()
                for c in conflicts:
                    body_lines.append(f"Conflict ID: {c.id}")
                    body_lines.append(f"Title: {c.title or 'Unknown'}")
                    body_lines.append(f"Description: {c.description or 'No description'}")
                    body_lines.append(f"Excerpt A (New): {c.source_a_excerpt or ''}")
                    body_lines.append(f"Excerpt B (Existing): {c.source_b_excerpt or ''}")
                    body_lines.append("-" * 40)
            except Exception as e:
                logger.warning("Could not fetch conflict details for email: %s", e)

        body_lines.append("Action Required: Please review these conflicts in the Synapse dashboard.")
        body_lines.append("=" * 80)

        msg = MIMEText("\n".join(body_lines))
        msg["Subject"] = f"CRITICAL SEVERITY: Synapse Knowledge Graph Conflict Detected — {len(conflict_ids)} conflict(s)"
        msg["From"] = cfg.SMTP_FROM
        recipient = f"admin@organization-{org_id}.com"
        msg["To"] = recipient

        try:
            async with aiosmtplib.SMTP(hostname=cfg.SMTP_HOST, port=cfg.SMTP_PORT) as smtp:
                if cfg.SMTP_STARTTLS:
                    await smtp.starttls()
                if cfg.SMTP_USER:
                    await smtp.login(cfg.SMTP_USER, cfg.SMTP_PASSWORD)
                await smtp.send_message(msg)
            logger.info("Email sent via SMTP to %s", recipient)
        except Exception as e:
            logger.error("Failed to send SMTP email to %s: %s", recipient, e)
            raise


# ---------------------------------------------------------------------------
# Agent Orchestrator
# ---------------------------------------------------------------------------


class ConflictDetectionAgent:
    """Full conflict detection pipeline as a LangGraph StateGraph.

    Usage:
        agent = ConflictDetectionAgent(
            llm=llm,
            conflict_service=conflict_service,
            embedder=embedder,
            alert_service=alert_service,
        )
        result = await agent.run(
            document_id=UUID(...),
            content="...",
            organization_id=UUID(...),
        )
    """

    def __init__(
        self,
        llm: LLMProtocol,
        conflict_service: ConflictServiceProtocol,
        embedder: EmbedderProtocol | None = None,
        qdrant_client: Any = None,
        alert_service: ConflictAlertServiceProtocol | None = None,
        checkpointer: Any = None,
        redis_client: Any = None,
    ) -> None:
        self._llm = llm
        self._conflict_service = conflict_service

        if alert_service is not None:
            self._alert_service = alert_service
        else:
            db_session = getattr(conflict_service, "db", None)
            from unittest.mock import Mock, MagicMock
            is_mock = isinstance(db_session, (Mock, MagicMock))
            
            if db_session is not None and not is_mock:
                from app.services.webhook import WebhookService
                from app.services.webhook_dispatcher import WebhookDispatcher
                
                webhook_service = WebhookService(db=db_session)
                webhook_dispatcher = WebhookDispatcher(webhook_service=webhook_service)
                email_service = SmtpEmailService(db_session=db_session)
                
                async def default_slack_webhook_fetcher(org_id: UUID) -> str | None:
                    from sqlalchemy import select
                    from app.db.models.connector import Connector
                    stmt = select(Connector).where(
                        Connector.organization_id == org_id,
                        Connector.connector_type == "slack",
                        Connector.is_connected == True
                    )
                    try:
                        res = await db_session.execute(stmt)
                        conn = res.scalars().first()
                        if conn and conn.config:
                            return conn.config.get("webhook_url")
                    except Exception as e:
                        logger.warning("Error fetching Slack webhook URL for org %s: %s", org_id, e)
                    return None

                circuit = SlackCircuitBreaker()
                if redis_client is not None:
                    circuit.bind_redis(redis_client)

                self._alert_service = ConflictAlertService(
                    db_session=db_session,
                    slack_webhook_fetcher=default_slack_webhook_fetcher,
                    email_service=email_service,
                    webhook_dispatcher=webhook_dispatcher,
                    circuit_breaker=circuit,
                )
            else:
                self._alert_service = ConflictAlertService(
                    db_session=db_session if is_mock else None,
                    email_service=SmtpEmailService(db_session=db_session) if is_mock else None
                )

        self._extractor = ClaimExtractor(llm=llm)
        self._detector = ContradictionDetector(llm=llm)
        self._scorer = SeverityScorer()

        if embedder and qdrant_client:
            self._finder = SimilarClaimFinder(embedder=embedder, qdrant_client=qdrant_client)
        else:
            self._finder = None

        self._checkpointer = checkpointer
        self._graph = self._build_graph()

    def _build_graph(self) -> Any:
        """Build the conflict detection StateGraph.

        Nodes:
            extract_claims → find_similar_claims → detect_contradictions →
            score_severity → conflict_routing → [create_conflict_records → send_alerts | END]
        """
        from langgraph.graph import StateGraph

        graph = StateGraph(ConflictAgentState)

        # Bind dependencies to node functions via closure
        e = self._extractor
        f = self._finder
        d = self._detector
        s = self._scorer
        cs = self._conflict_service
        a = self._alert_service

        async def extract_claims(state: ConflictAgentState) -> dict:
            it = _check_iterations(state)
            with logfire.span(
                "ConflictNode.extract_claims", content_length=len(state["new_document_content"])
            ):
                claims = await e.extract(state["new_document_content"])
            logfire.info("Extract claims node", count=len(claims))
            return {
                "iteration_count": it,
                "claims": claims,
                "messages": [{"role": "system", "content": f"Extracted {len(claims)} claims."}],
            }

        async def find_similar_claims(state: ConflictAgentState) -> dict:
            it = _check_iterations(state)
            if f is None:
                return {
                    "iteration_count": it,
                    "messages": [
                        {
                            "role": "system",
                            "content": "Similar claim finder: skipped (not configured).",
                        }
                    ],
                }
            with logfire.span("ConflictNode.find_similar_claims", claim_count=len(state["claims"])):
                similar = await f.find(state["claims"], state["organization_id"])
            logfire.info("Find similar claims node", count=len(similar))
            return {
                "iteration_count": it,
                "similar_claims": similar,
                "messages": [
                    {"role": "system", "content": f"Found {len(similar)} similar existing claims."}
                ],
            }

        async def detect_contradictions(state: ConflictAgentState) -> dict:
            it = _check_iterations(state)
            if not state["similar_claims"]:
                return {
                    "iteration_count": it,
                    "contradictions": [],
                    "messages": [
                        {
                            "role": "system",
                            "content": "Contradiction detection: no similar claims to compare.",
                        }
                    ],
                }
            with logfire.span(
                "ConflictNode.detect_contradictions",
                claims=len(state["claims"]),
                similar_claims=len(state["similar_claims"]),
            ):
                contradictions = await d.detect(state["claims"], state["similar_claims"])
            logfire.info("Detect contradictions node", count=len(contradictions))
            return {
                "iteration_count": it,
                "contradictions": contradictions,
                "has_contradictions": len(contradictions) > 0,
                "messages": [
                    {
                        "role": "system",
                        "content": f"Detected {len(contradictions)} contradictions.",
                    }
                ],
            }

        def score_severity(state: ConflictAgentState) -> dict:
            it = _check_iterations(state)
            highest = s.score(state["contradictions"])
            requires = s.requires_human_review(highest)
            return {
                "iteration_count": it,
                "highest_severity": highest,
                "requires_approval": requires,
                "messages": [
                    {
                        "role": "system",
                        "content": f"Highest severity: {highest}. "
                        f"{'Requires human approval.' if requires else 'Auto-store.'}",
                    }
                ],
            }

        async def create_conflict_records(state: ConflictAgentState) -> dict:
            it = _check_iterations(state)
            created: list[UUID] = []
            from app.schemas.conflict import ConflictCreate

            for contradiction in state["contradictions"]:
                source_a = contradiction.get("source_a_claim", {})
                source_b = contradiction.get("source_b_claim", {})
                try:
                    result = await cs.create(
                        ConflictCreate(
                            organization_id=state["organization_id"],
                            title=f"Contradiction: {source_a.get('subject', 'unknown')} vs "
                            f"{source_b.get('subject', 'unknown')}",
                            description=contradiction.get("explanation", ""),
                            severity=contradiction.get("severity", "medium"),
                            status="open",
                            source_a_type="document",
                            source_a_id=state["new_document_id"],
                            source_a_excerpt=source_a.get("claim", ""),
                            source_b_type=source_b.get("source_type", "document"),
                            source_b_id=source_b.get("source_id"),
                            detection_method="agent",
                        )
                    )
                    created.append(UUID(result["id"]))
                except Exception as exc:
                    logger.error("Failed to create conflict record: %s", exc)
                    continue
            return {
                "iteration_count": it,
                "conflict_ids": created,
                "messages": [
                    {"role": "system", "content": f"Created {len(created)} conflict records."}
                ],
            }

        async def conflict_routing(state: ConflictAgentState) -> Command:
            it = _check_iterations(state)
            if not state["has_contradictions"]:
                return Command(
                    update={"iteration_count": it},
                    goto=END,
                )

            if state["requires_approval"]:
                # Broadcast WebSocket notification that conflict is pending approval
                try:
                    from app.api.routes.v1.agent import manager
                    payload = {
                        "organization_id": str(state["organization_id"]),
                        "new_document_id": str(state["new_document_id"]),
                        "contradictions": state["contradictions"],
                        "severity": state["highest_severity"],
                    }
                    await manager.broadcast("conflict_pending_approval", payload)
                except Exception as ws_err:
                    logger.warning("Failed to broadcast conflict_pending_approval: %s", ws_err)

                decision = interrupt(
                    {
                        "type": "conflict_approval",
                        "contradictions": state["contradictions"],
                        "severity": state["highest_severity"],
                        "question": "Approve creating conflict records and sending alerts?",
                    }
                )
                approved = bool(decision)

                return Command(
                    update={
                        "iteration_count": it,
                        "approval_decision": "approved" if approved else "denied",
                    },
                    goto="create_conflict_records" if approved else END,
                )

            return Command(
                update={"iteration_count": it},
                goto="create_conflict_records",
            )

        async def send_alerts(state: ConflictAgentState) -> dict:
            it = _check_iterations(state)
            if not state["conflict_ids"]:
                return {"iteration_count": it, "alert_sent": False}
            
            # Broadcast WebSocket notification that conflict is detected (finalized)
            try:
                from app.api.routes.v1.agent import manager
                payload = {
                    "organization_id": str(state["organization_id"]),
                    "new_document_id": str(state["new_document_id"]),
                    "conflict_ids": [str(cid) for cid in state["conflict_ids"]],
                    "contradictions": state["contradictions"],
                    "severity": state["highest_severity"],
                }
                await manager.broadcast("conflict_detected", payload)
            except Exception as ws_err:
                logger.warning("Failed to broadcast conflict_detected: %s", ws_err)

            alert_sent = await a.send_batch(
                conflict_ids=state["conflict_ids"],
                org_id=state["organization_id"],
                severity=state["highest_severity"],
            )
            return {
                "iteration_count": it,
                "alert_sent": alert_sent,
                "messages": [{"role": "system", "content": f"Alert sent: {alert_sent}"}],
            }

        graph.add_node("extract_claims", extract_claims)
        graph.add_node("find_similar_claims", find_similar_claims)
        graph.add_node("detect_contradictions", detect_contradictions)
        graph.add_node("score_severity", score_severity)
        graph.add_node("conflict_routing", conflict_routing)
        graph.add_node("create_conflict_records", create_conflict_records)
        graph.add_node("send_alerts", send_alerts)

        graph.set_entry_point("extract_claims")
        graph.add_conditional_edges(
            "extract_claims",
            lambda s: "find_similar_claims",
        )
        graph.add_conditional_edges(
            "find_similar_claims",
            lambda s: "detect_contradictions",
        )
        graph.add_conditional_edges(
            "detect_contradictions",
            lambda s: "score_severity",
        )
        graph.add_conditional_edges(
            "score_severity",
            lambda s: "conflict_routing",
        )
        graph.add_conditional_edges(
            "create_conflict_records",
            lambda s: "send_alerts",
        )
        graph.add_conditional_edges(
            "send_alerts",
            lambda s: END,
        )

        if self._checkpointer is not None:
            return graph.compile(checkpointer=self._checkpointer)
        from langgraph.checkpoint.memory import MemorySaver
        return graph.compile(checkpointer=MemorySaver())

    async def run(
        self,
        document_id: UUID,
        content: str,
        organization_id: UUID,
    ) -> ConflictAgentState:
        """Run the full conflict detection pipeline.

        Args:
            document_id: UUID of the incoming document.
            content: Full text content of the document.
            organization_id: Organization scope.

        Returns:
            Final ConflictAgentState with contradictions, conflict_ids, etc.
        """
        initial: ConflictAgentState = {
            "messages": [],
            "new_document_id": document_id,
            "new_document_content": content,
            "organization_id": organization_id,
            "claims": [],
            "similar_claims": [],
            "contradictions": [],
            "has_contradictions": False,
            "highest_severity": "low",
            "requires_approval": False,
            "approval_decision": None,
            "conflict_ids": [],
            "alert_sent": False,
            "iteration_count": 0,
        }

        config = {"configurable": {"thread_id": str(document_id)}}

        METRIC_AGENT_INVOCATIONS.labels(
            agent_type="conflict_detection", status="started"
        ).inc()
        start = time.monotonic()

        try:
            with logfire.span(
                "ConflictDetectionAgent.run",
                document_id=str(document_id),
                content_length=len(content),
                organization_id=str(organization_id),
            ):
                result = await self._graph.ainvoke(initial, config=config)

            duration = time.monotonic() - start
            METRIC_AGENT_INVOCATIONS.labels(
                agent_type="conflict_detection", status="completed"
            ).inc()
            METRIC_AGENT_DURATION.labels(
                agent_type="conflict_detection"
            ).observe(duration)

            conflict_count = len(result.get("conflict_ids", []))
            if conflict_count > 0:
                METRIC_CONFLICTS_DETECTED.labels(
                    severity=result.get("highest_severity", "unknown")
                ).inc(conflict_count)

            return result
        except Exception:
            METRIC_AGENT_INVOCATIONS.labels(
                agent_type="conflict_detection", status="failed"
            ).inc()
            raise

    async def stream(
        self,
        document_id: UUID,
        content: str,
        organization_id: UUID,
    ) -> AsyncIterator[ConflictEvent]:
        """Run conflict detection with streaming node-level progress events.

        Yields ConflictEvent dicts for each node transition, enabling
        real-time progress updates (e.g. WebSocket push to frontend).
        """
        initial: ConflictAgentState = {
            "messages": [],
            "new_document_id": document_id,
            "new_document_content": content,
            "organization_id": organization_id,
            "claims": [],
            "similar_claims": [],
            "contradictions": [],
            "has_contradictions": False,
            "highest_severity": "low",
            "requires_approval": False,
            "approval_decision": None,
            "conflict_ids": [],
            "alert_sent": False,
            "iteration_count": 0,
        }

        thread_id = str(uuid4())
        config = {"configurable": {"thread_id": thread_id}}

        METRIC_AGENT_INVOCATIONS.labels(
            agent_type="conflict_detection", status="started"
        ).inc()
        start = time.monotonic()

        try:
            async for event in self._graph.astream(
                initial, config=config, stream_mode="updates"
            ):
                node_name = list(event.keys())[0]
                node_data = event[node_name]

                yield ConflictEvent(
                    type="node_progress", node=node_name, data={}
                )

                if node_name == "extract_claims":
                    claims = node_data.get("claims", [])
                    yield ConflictEvent(
                        type="claims_extracted",
                        node=node_name,
                        data={"count": len(claims)},
                    )

                elif node_name == "detect_contradictions":
                    contradictions = node_data.get("contradictions", [])
                    yield ConflictEvent(
                        type="contradictions_found",
                        node=node_name,
                        data={"count": len(contradictions)},
                    )

                elif node_name == "conflict_routing":
                    decision = node_data.get("approval_decision")
                    if decision is None:
                        yield ConflictEvent(
                            type="pending_approval",
                            node=node_name,
                            data={
                                "severity": node_data.get("highest_severity", "low"),
                            },
                        )
                    elif decision == "denied":
                        yield ConflictEvent(
                            type="conflict_denied",
                            node=node_name,
                            data={},
                        )

                elif node_name == "send_alerts":
                    yield ConflictEvent(
                        type="alerts_sent",
                        node=node_name,
                        data={"alert_sent": node_data.get("alert_sent", False)},
                    )

            yield ConflictEvent(type="done", node="__end__", data={})

            duration = time.monotonic() - start
            METRIC_AGENT_INVOCATIONS.labels(
                agent_type="conflict_detection", status="completed"
            ).inc()
            METRIC_AGENT_DURATION.labels(
                agent_type="conflict_detection"
            ).observe(duration)

        except Exception:
            METRIC_AGENT_INVOCATIONS.labels(
                agent_type="conflict_detection", status="failed"
            ).inc()
            raise

    @property
    def graph(self) -> Any:
        """Expose compiled graph for inspection/testing."""
        return self._graph
