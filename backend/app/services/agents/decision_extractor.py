"""DecisionExtractorAgent — extracts structured decisions from unstructured text."""

import logging
from typing import Any, Protocol
from uuid import UUID

import logfire

logger = logging.getLogger(__name__)

DECISION_EXTRACTION_PROMPT = """Extract any decisions from this text. A decision is a commitment to a course of action.

For each decision, identify:
1. What was decided (the action)
2. Why it was decided (rationale, if mentioned)
3. What alternatives were considered
4. Who made the decision (if mentioned)
5. Any constraints or conditions

Return a JSON array of objects with these fields:
- title: short descriptive title of the decision
- description: what was decided
- rationale: why it was decided
- alternatives: array of alternative approaches considered
- decided_by: who made the decision (null if not mentioned)
- constraints: any constraints or conditions (null if none)

Text: {content}
Decisions:"""


class LLMProtocol(Protocol):
    """Protocol for an OpenAI-compatible LLM client."""

    async def invoke(self, prompt: str) -> str: ...


class DecisionExtractorAgent:
    """Extracts structured decisions from unstructured text using an LLM.

    Used for auto-extraction from meeting notes, Slack threads, PR discussions.
    """

    def __init__(self, llm: LLMProtocol) -> None:
        self.llm = llm

    async def extract(
        self,
        content: str,
        source_doc_id: UUID,
        *,
        extraction_confidence: float = 0.85,
    ) -> list[dict[str, Any]]:
        """Extract decisions from unstructured text content.

        Args:
            content: The text to analyze (truncated to 6000 chars).
            source_doc_id: The document ID for provenance tracking.
            extraction_confidence: Confidence score for auto-extracted decisions.

        Returns:
            List of decision dicts with title, description, rationale,
            alternatives, decided_by, and constraints.
        """
        with logfire.span(
            "DecisionExtractorAgent.extract",
            content_length=len(content),
            source_doc_id=str(source_doc_id),
        ):
            truncated = content[:6000]
            response = await self.llm.invoke(DECISION_EXTRACTION_PROMPT.format(content=truncated))
            decisions = self._parse_response(response)
        for decision in decisions:
            decision["source_document_ids"] = [str(source_doc_id)]
            decision["extraction_confidence"] = extraction_confidence

        logger.info("Extracted %d decisions from document %s", len(decisions), source_doc_id)
        return decisions

    def _parse_response(self, response: str) -> list[dict[str, Any]]:
        """Parse LLM response into decision dicts."""
        import json
        import re

        # Try direct JSON parse first
        try:
            data = json.loads(response)
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and "decisions" in data:
                return data["decisions"]
        except json.JSONDecodeError:
            pass

        # Fallback: find JSON array in the response
        match = re.search(r"\[.*?\]", response, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
                if isinstance(data, list):
                    return data
            except json.JSONDecodeError:
                pass

        logger.warning("Failed to parse LLM response as decision JSON: %s", response[:200])
        return []
