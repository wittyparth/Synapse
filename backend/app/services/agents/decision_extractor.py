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


class ExtractedDecisionOption(BaseModel):
    title: str = Field(description="Title of the option considered")
    description: str | None = Field(default=None, description="Brief description or explanation of the option")
    pros: list[str] = Field(default_factory=list, description="Pros or advantages of this option")
    cons: list[str] = Field(default_factory=list, description="Cons or disadvantages of this option")
    is_chosen: bool = Field(default=False, description="True if this option was chosen, False otherwise")


class ExtractedDecision(BaseModel):
    title: str = Field(description="Short title for the decision")
    description: str = Field(description="What was decided")
    rationale: str | None = Field(default=None, description="Why it was decided")
    alternatives: list[str] = Field(default_factory=list, description="List of simple names for alternative options considered (legacy/fallback)")
    options: list[ExtractedDecisionOption] = Field(default_factory=list, description="Structured options/alternatives considered with pros, cons, and selection status")
    decided_by: str | None = Field(default=None, description="Name of the person/team who made the decision")
    related_entities: list[str] = Field(default_factory=list, description="Names of other entities (technologies, systems, teams, people) mentioned in the decision")
    constraints: str | None = Field(default=None, description="Any constraints or conditions")
    decision_type: Literal["architectural", "process", "strategy", "technical", "hiring", "budget"] = Field(
        default="technical", description="Type of the decision"
    )
    decided_at: date | None = Field(default=None, description="Date the decision was made")
    effective_at: date | None = Field(default=None, description="Date the decision becomes effective or is planned to be implemented")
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
                    if d_dict.get("effective_at"):
                        d_dict["effective_at"] = d_dict["effective_at"].isoformat()
                    d_dict["source_document_ids"] = [str(source_doc_id)]
                    d_dict["extraction_confidence"] = dec.confidence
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

                # 2b. Auto-link to related entities in KG
                linked_entity_ids = []
                if dec.related_entities:
                    for ent_name in dec.related_entities:
                        ent_id = await self._link_entity(ent_name, organization_id)
                        if ent_id:
                            linked_entity_ids.append(str(ent_id))

                # 2c. Adjust confidence scoring based on linking & completeness
                has_decided_by_entity = decided_by_entity_id is not None
                num_linked = len(linked_entity_ids)
                has_rationale = bool(dec.rationale)
                has_options = bool(dec.options) or bool(dec.alternatives)
                
                adjusted_confidence = dec.confidence
                if has_decided_by_entity:
                    adjusted_confidence += 0.05
                if num_linked > 0:
                    adjusted_confidence += min(0.05, num_linked * 0.02)
                if has_rationale:
                    adjusted_confidence += 0.02
                if has_options:
                    adjusted_confidence += 0.03
                adjusted_confidence = min(1.0, max(0.0, adjusted_confidence))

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
                    effective_at=dec.effective_at,
                    source_document_ids=[str(source_doc_id)],
                    extraction_confidence=adjusted_confidence,
                    tags=dec.tags,
                    related_entity_ids=linked_entity_ids,
                )

                # 4. Create DecisionOption alternatives (both structured and legacy fallback)
                if dec.options:
                    for opt in dec.options:
                        await decision_repo.create_option(
                            self.db,
                            decision_id=db_dec.id,
                            title=opt.title,
                            description=opt.description,
                            pros=opt.pros,
                            cons=opt.cons,
                            is_chosen=opt.is_chosen
                        )
                elif dec.alternatives:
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
                if d_dict.get("effective_at"):
                    d_dict["effective_at"] = d_dict["effective_at"].isoformat()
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
            "Respond strictly in JSON format conforming to the expected schema.\n"
            "All dates (decided_at, effective_at) MUST be formatted as YYYY-MM-DD.\n"
            "Ensure that for each option, you set 'is_chosen' to true for the selected option/decision outcome.\n\n"
            f"Text:\n{text}\n\n"
            "JSON Response:"
        )

        try:
            # Check if LLM supports LangChain structured output format
            is_mock = type(self.llm).__name__ in ("Mock", "MagicMock", "AsyncMock")
            if not is_mock:
                try:
                    chat_model = self.llm._get_model() if hasattr(self.llm, "_get_model") else self.llm
                    if hasattr(chat_model, "with_structured_output"):
                        structured_llm = chat_model.with_structured_output(ExtractedDecisionList)
                        from langchain_core.messages import HumanMessage, SystemMessage
                        messages = [
                            SystemMessage(content="You extract decisions from text. Respond with a JSON object containing a 'decisions' list conforming to the specified schema. All dates must be in YYYY-MM-DD format."),
                            HumanMessage(content=prompt)
                        ]
                        res = await structured_llm.ainvoke(messages)
                        if res and isinstance(res, ExtractedDecisionList):
                            return res.decisions
                except Exception as e:
                    logger.warning("with_structured_output failed, falling back to manual parsing: %s", e)

            # Check if LLM supports OpenAI-compatible structured output format directly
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
