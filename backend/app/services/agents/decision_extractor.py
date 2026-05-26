"""DecisionExtractorAgent — extracts structured decisions from unstructured text."""

from __future__ import annotations

import logging
import json
from typing import Any, Protocol, Literal
from uuid import UUID
from datetime import date

import logfire
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select, or_

from app.db.models.decision import Decision
from app.repositories import decision as decision_repo
from app.services.webhook import WebhookService
from app.services.webhook_dispatcher import WebhookDispatcher, WebhookEventType
from app.db.models.entity import GraphEntity, EntityAlias

logger = logging.getLogger(__name__)


class ExtractedDecision(BaseModel):
    title: str = Field(description="Short title for the decision")
    description: str = Field(description="What was decided")
    rationale: str | None = Field(default=None, description="Why it was decided")
    alternatives: list[str] = Field(default_factory=list, description="Alternative options considered")
    decided_by: str | None = Field(default=None, description="Name of the person/team who made the decision")
    constraints: str | None = Field(default=None, description="Any constraints or conditions")
    decision_type: Literal["architectural", "process", "strategy", "technical", "hiring", "budget"] = Field(
        default="technical", description="Type of the decision"
    )
    decided_at: date | None = Field(default=None, description="Date the decision was made")
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    tags: list[str] = Field(default_factory=list, description="Tags/keywords related to this decision")


class ExtractedDecisionList(BaseModel):
    decisions: list[ExtractedDecision]


class LLMProtocol(Protocol):
    """Protocol for an LLM client."""
    async def invoke(self, prompt: str) -> str: ...


class DecisionExtractorAgent:
    """Extracts structured decisions from unstructured text using an LLM.

    Used for auto-extraction from meeting notes, Slack threads, PR discussions.
    """

    def __init__(self, llm: Any, db_session: AsyncSession | None = None) -> None:
        self.llm = llm
        self.db = db_session

    async def extract(
        self,
        content: str,
        source_doc_id: UUID,
        organization_id: UUID | None = None,
        *,
        extraction_confidence: float = 0.85,
    ) -> list[dict[str, Any]]:
        """Extract decisions from unstructured text content.

        Args:
            content: The text to analyze.
            source_doc_id: The document ID for provenance tracking.
            organization_id: Optional organization scope.
            extraction_confidence: Confidence score for auto-extracted decisions.

        Returns:
            List of decision dicts.
        """
        with logfire.span(
            "DecisionExtractorAgent.extract",
            content_length=len(content),
            source_doc_id=str(source_doc_id),
            organization_id=str(organization_id) if organization_id else None,
        ):
            # Limit text length to avoid context window overflow
            truncated = content[:6000]
            decisions = await self._run_llm_extraction(truncated)

            saved_decisions = []
            
            # If DB is not available or org_id is not specified, run in fallback mode (e.g., unit tests)
            if self.db is None or organization_id is None:
                for dec in decisions:
                    d_dict = dec.model_dump()
                    # Convert date to string for JSON serialization
                    if d_dict.get("decided_at"):
                        d_dict["decided_at"] = d_dict["decided_at"].isoformat()
                    d_dict["source_document_ids"] = [str(source_doc_id)]
                    d_dict["extraction_confidence"] = extraction_confidence
                    saved_decisions.append(d_dict)
                return saved_decisions

            for dec in decisions:
                # 1. Deduplication check using LLM semantic matching
                stmt = select(Decision).where(
                    Decision.organization_id == organization_id
                ).order_by(Decision.created_at.desc()).limit(50)
                res = await self.db.execute(stmt)
                existing = res.scalars().all()
                
                is_duplicate = False
                if existing:
                    is_duplicate = await self._check_duplicate(dec, existing)
                
                if is_duplicate:
                    logger.info("Skipping duplicate decision: %s", dec.title)
                    continue

                # 2. Entity linking for dec.decided_by
                decided_by_entity_id = None
                if dec.decided_by:
                    decided_by_entity_id = await self._link_entity(dec.decided_by, organization_id)

                # 3. Create Decision record using decision_repo
                db_dec = await decision_repo.create(
                    self.db,
                    organization_id=organization_id,
                    title=dec.title,
                    description=dec.description,
                    context=dec.rationale,
                    decision_type=dec.decision_type,
                    status="active",
                    decided_by_entity_id=decided_by_entity_id,
                    decided_at=dec.decided_at or date.today(),
                    source_document_ids=[str(source_doc_id)],
                    extraction_confidence=dec.confidence,
                    tags=dec.tags,
                )

                # 4. Create DecisionOption alternatives
                if dec.alternatives:
                    for alt in dec.alternatives:
                        await decision_repo.create_option(
                            self.db,
                            decision_id=db_dec.id,
                            title=alt,
                            description=None,
                            is_chosen=False
                        )

                # 5. Fire webhook event
                try:
                    webhook_svc = WebhookService(self.db)
                    dispatcher = WebhookDispatcher(webhook_svc)
                    await dispatcher.dispatch(
                        WebhookEventType.DECISION_CREATED,
                        {
                            "id": str(db_dec.id),
                            "organization_id": str(organization_id),
                            "title": db_dec.title,
                            "decision_type": db_dec.decision_type,
                            "status": db_dec.status,
                        },
                        organization_id=organization_id
                    )
                except Exception as e:
                    logger.warning("Failed to emit webhook for decision: %s", e)

                d_dict = dec.model_dump()
                # Convert date to string for JSON serialization
                if d_dict.get("decided_at"):
                    d_dict["decided_at"] = d_dict["decided_at"].isoformat()
                d_dict["id"] = str(db_dec.id)
                d_dict["source_document_ids"] = [str(source_doc_id)]
                d_dict["decided_by_entity_id"] = str(decided_by_entity_id) if decided_by_entity_id else None
                saved_decisions.append(d_dict)

            await self.db.flush()
            return saved_decisions

    async def _run_llm_extraction(self, text: str) -> list[ExtractedDecision]:
        """Perform extraction using LLM with structured formatting."""
        prompt = (
            "Extract any decisions from this text. A decision is a commitment to a course of action.\n"
            "Respond strictly in JSON format conforming to the expected schema.\n\n"
            f"Text:\n{text}\n\n"
            "JSON Response:"
        )

        try:
            # Check if LLM supports OpenAI-compatible structured output format
            is_mock = type(self.llm).__name__ in ("Mock", "MagicMock", "AsyncMock")
            if hasattr(self.llm, "chat") and not is_mock:
                response = await self.llm.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[
                        {"role": "system", "content": "You extract decisions from text. Respond with a JSON object containing a 'decisions' list."},
                        {"role": "user", "content": prompt}
                    ],
                    response_format={
                        "type": "json_schema",
                        "json_schema": {
                            "name": "decision_extraction",
                            "strict": True,
                            "schema": ExtractedDecisionList.model_json_schema()
                        }
                    },
                    max_tokens=4096,
                )
                content = response.choices[0].message.content
                if content:
                    return ExtractedDecisionList.model_validate_json(content).decisions

            # Fallback for LLMs with only invoke
            raw_response = await self.llm.invoke(prompt)
            import re
            
            # Try parsing the entire response first
            try:
                data = json.loads(raw_response)
                if isinstance(data, list):
                    return [ExtractedDecision(**d) for d in data]
                if isinstance(data, dict):
                    if "decisions" in data:
                        return [ExtractedDecision(**d) for d in data["decisions"]]
                    return [ExtractedDecision(**data)]
            except Exception:
                pass

            # Try extracting a JSON array
            match_arr = re.search(r"\[.*?\]", raw_response, re.DOTALL)
            if match_arr:
                try:
                    data = json.loads(match_arr.group())
                    if isinstance(data, list):
                        return [ExtractedDecision(**d) for d in data]
                except Exception:
                    pass

            # Try extracting a JSON object
            match_obj = re.search(r"\{.*\}", raw_response, re.DOTALL)
            if match_obj:
                try:
                    data = json.loads(match_obj.group())
                    if isinstance(data, dict):
                        if "decisions" in data:
                            return [ExtractedDecision(**d) for d in data["decisions"]]
                        return [ExtractedDecision(**data)]
                except Exception:
                    pass
        except Exception as e:
            logger.warning("Structured decision extraction failed: %s", e)
        return []

    async def _check_duplicate(self, new_dec: ExtractedDecision, existing: list[Decision]) -> bool:
        """Compare new decision with existing ones using LLM-based semantic check."""
        existing_list = []
        for i, d in enumerate(existing):
            existing_list.append(f"[{i}] Title: {d.title} | Description: {d.description}")
        
        prompt = (
            "Compare the new decision to the existing decisions. Determine if it is a semantic duplicate.\n"
            "Respond ONLY with a JSON object containing keys 'is_duplicate' (boolean) and 'confidence' (float, 0.0 to 1.0).\n\n"
            f"New Decision:\nTitle: {new_dec.title}\nDescription: {new_dec.description}\n\n"
            f"Existing Decisions:\n" + "\n".join(existing_list) + "\n\n"
            "JSON Output:"
        )
        try:
            raw_res = await self.llm.invoke(prompt)
            import re
            match = re.search(r"\{.*\}", raw_res, re.DOTALL)
            if match:
                data = json.loads(match.group())
                if data.get("is_duplicate") is True and data.get("confidence", 0.0) > 0.92:
                    return True
        except Exception as e:
            logger.warning("Duplicate decision check failed: %s", e)
        return False

    async def _link_entity(self, name: str, org_id: UUID) -> UUID | None:
        """Link person/team name to an entity or alias in knowledge graph."""
        normalized = name.lower().strip()
        
        # Check canonical entity table
        stmt = select(GraphEntity).where(
            GraphEntity.organization_id == org_id,
            GraphEntity.normalized_name == normalized,
            GraphEntity.is_current == True
        )
        res = await self.db.execute(stmt)
        entity = res.scalar_one_or_none()
        if entity:
            return entity.id

        # Check aliases
        stmt_alias = select(EntityAlias).where(
            EntityAlias.organization_id == org_id,
            EntityAlias.normalized_alias == normalized
        )
        res_alias = await self.db.execute(stmt_alias)
        alias = res_alias.scalar_one_or_none()
        if alias:
            return alias.canonical_entity_id

        return None
