"""Critic Agent — verifies claims, detects contradictions, identifies gaps.

The critic agent takes a research draft and its supporting sources, then:
1. Extracts individual factual claims from the draft
2. Verifies each claim against the provided documents and sources
3. Detects contradictions between claims or across sources
4. Identifies knowledge gaps (topics the query asks about but no source covers)
5. Computes an overall confidence score based on the fraction of supported claims
"""

from __future__ import annotations

import json
import logging
from typing import Any

import logfire

from app.services.reasoning.state import (
    Contradiction,
    CriticOutput,
    KnowledgeGap,
    RetrievedDocument,
    Source,
    VerifiedClaim,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

CLAIM_EXTRACTION_PROMPT = """You are a meticulous fact-extraction specialist.
Extract every distinct factual claim from the research draft below.

Rules:
- Each claim must be a single, verifiable fact (not an opinion or recommendation)
- Break compound sentences into individual claims
- Group claims under topic labels (e.g. "pricing", "architecture", "team")
- Include claims about dates, numbers, names, relationships, and causality

Draft:
{draft}

Return ONLY valid JSON — no markdown, no commentary:
{{"claims": [{{"text": "...", "topic": "..."}}]}}"""

VERIFICATION_PROMPT = """You are a rigorous fact-checker. Verify each claim against the provided documents and sources.

For each claim:
1. Check whether the claim is SUPPORTED by any document or source
2. Assign a confidence score (0.0 = unsupported, 1.0 = directly quoted / strongly supported)
3. List which sources (by title or source ID) support it
4. If unsupported, briefly explain what evidence is missing in the "gap" field

Also:
- Detect CONTRADICTIONS: two claims that directly conflict with each other
- Identify KNOWLEDGE GAPS: topics the question asks about but no source covers

--- Claims ---
{claims_json}

--- Documents ---
{documents_text}

--- Sources ---
{sources_text}

Return ONLY valid JSON — no markdown, no commentary:
{{
  "verified_claims": [
    {{
      "claim": "...",
      "supported": true,
      "confidence": 0.95,
      "sources": ["Source Title 1"],
      "gap": null
    }}
  ],
  "contradictions": [
    {{
      "topic": "...",
      "claim_a": "...",
      "source_a": "...",
      "claim_b": "...",
      "source_b": "...",
      "severity": "medium"
    }}
  ],
  "knowledge_gaps": [
    {{
      "topic": "...",
      "question": "What is the...?",
      "severity": "medium"
    }}
  ]
}}

Do not include any text outside the JSON object.
"""


class CriticAgent:
    """Verifies claims in a research draft against provided sources.

    The critic is purely analytic — it works from the data it receives
    and does not access any database or external service.  It is designed
    to slot into the Research → Critic → Synthesis pipeline.
    """

    def __init__(self, llm: Any) -> None:
        self.llm = llm

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def critique(
        self,
        query: str,
        draft: str,
        documents: list[RetrievedDocument],
        sources: list[Source],
    ) -> CriticOutput:
        """Analyse a research draft and produce a structured critique.

        Args:
            query: The original user query the research was generated for.
            draft: The research draft text to critique.
            documents: Retrieved documents used to generate the draft.
            sources: Structured source attributions.

        Returns:
            A CriticOutput with verified claims, contradictions, knowledge
            gaps, overall confidence, and a human-readable summary.
        """
        with logfire.span("critic.critique", query=query[:80], doc_count=len(documents)):
            try:
                # Step 1 — Extract claims from the draft
                raw_claims = await self._extract_claims(draft)
                if not raw_claims:
                    logfire.warn("critic.no_claims_extracted")
                    return self._empty_result(
                        "No claims could be extracted from the draft — it may be empty or non-factual."
                    )

                # Step 2 — Verify claims, detect contradictions, identify gaps
                result = await self._verify_claims_batch(
                    raw_claims, documents, sources
                )
                if not result.get("verified_claims"):
                    return self._empty_result("Verification produced no results.")

                # Step 3 — Calculate overall confidence
                overall = self._calculate_confidence(result["verified_claims"])

                # Step 4 — Build summary
                summary = self._build_summary(
                    result["verified_claims"],
                    result["contradictions"],
                    result["knowledge_gaps"],
                    overall,
                )

                logfire.info(
                    "critic.complete",
                    claim_count=len(result["verified_claims"]),
                    contradiction_count=len(result["contradictions"]),
                    gap_count=len(result["knowledge_gaps"]),
                    overall_confidence=overall,
                )

                # Convert raw dicts to Pydantic model instances
                verified_claims = [
                    VerifiedClaim(**vc) for vc in result["verified_claims"]
                ]
                contradictions = [
                    Contradiction(**c) for c in result["contradictions"]
                ]
                knowledge_gaps = [
                    KnowledgeGap(**g) for g in result["knowledge_gaps"]
                ]

                return CriticOutput(
                    verified_claims=verified_claims,
                    contradictions=contradictions,
                    knowledge_gaps=knowledge_gaps,
                    overall_confidence=overall,
                    summary=summary,
                )

            except Exception:
                logger.exception("Critic agent failed unexpectedly")
                return self._empty_result(
                    "Critic encountered an internal error during analysis."
                )

    # ------------------------------------------------------------------
    # Step 1 — Extract Claims
    # ------------------------------------------------------------------

    async def _extract_claims(self, draft: str) -> list[dict[str, str]]:
        """Extract individual factual claims from the draft.

        Calls the LLM once with a structured extraction prompt and parses
        the JSON response.  Returns an empty list on any failure.
        """
        with logfire.span("critic.extract_claims"):
            if not draft or not draft.strip():
                return []

            prompt = CLAIM_EXTRACTION_PROMPT.format(draft=draft)
            try:
                response = await self.llm.invoke(prompt)
                data = self._parse_json(response)
                claims: list[dict[str, str]] = data.get("claims", [])
                logfire.info("critic.extracted_claims", count=len(claims))
                return claims
            except Exception:
                logger.warning("Failed to extract claims from draft", exc_info=True)
                return []

    # ------------------------------------------------------------------
    # Step 2 — Verify + Detect Contradictions + Identify Gaps
    # ------------------------------------------------------------------

    async def _verify_claims_batch(
        self,
        claims: list[dict[str, str]],
        documents: list[RetrievedDocument],
        sources: list[Source],
    ) -> dict[str, Any]:
        """Verify all claims against sources in a single LLM call.

        The batch approach lets the LLM cross-reference claims against
        one another for contradiction detection and against the full
        source corpus for evidence.

        Returns a dict with keys:
            verified_claims  list[dict]
            contradictions   list[dict]
            knowledge_gaps   list[dict]
        """
        with logfire.span("critic.verify_claims", claim_count=len(claims)):
            if not claims:
                return {"verified_claims": [], "contradictions": [], "knowledge_gaps": []}

            claims_json = json.dumps(claims, indent=2)
            documents_text = self._format_documents(documents)
            sources_text = self._format_sources(sources)

            prompt = VERIFICATION_PROMPT.format(
                claims_json=claims_json,
                documents_text=documents_text,
                sources_text=sources_text,
            )

            try:
                response = await self.llm.invoke(prompt)
                data = self._parse_json(response)

                return {
                    "verified_claims": data.get("verified_claims", []),
                    "contradictions": data.get("contradictions", []),
                    "knowledge_gaps": data.get("knowledge_gaps", []),
                }
            except Exception:
                logger.warning("Failed to verify claims against sources", exc_info=True)
                # Fallback: mark all claims as unverified so the pipeline
                # can still report something useful.
                return {
                    "verified_claims": [
                        {
                            "claim": c["text"],
                            "supported": False,
                            "confidence": 0.0,
                            "sources": [],
                            "gap": "Verification call failed — unable to check sources.",
                        }
                        for c in claims
                    ],
                    "contradictions": [],
                    "knowledge_gaps": [],
                }

    # ------------------------------------------------------------------
    # Step 3 — Calculate Overall Confidence
    # ------------------------------------------------------------------

    @staticmethod
    def _calculate_confidence(
        verified_claims: list[dict[str, Any]],
    ) -> float:
        """Calculate overall confidence as a blend of support ratio and
        average per-claim confidence.

        Formula: 0.6 × (supported / total) + 0.4 × (average confidence)

        Returns a float in [0.0, 1.0] rounded to 3 decimal places.
        """
        if not verified_claims:
            return 0.0

        total = len(verified_claims)
        supported = sum(1 for vc in verified_claims if vc.get("supported", False))
        support_ratio = supported / total

        avg_confidence = sum(
            vc.get("confidence", 0.0) for vc in verified_claims
        ) / total

        return round(support_ratio * 0.6 + avg_confidence * 0.4, 3)

    # ------------------------------------------------------------------
    # Step 4 — Build Summary
    # ------------------------------------------------------------------

    @staticmethod
    def _build_summary(
        verified_claims: list[dict[str, Any]],
        contradictions: list[dict[str, Any]],
        knowledge_gaps: list[dict[str, Any]],
        overall_confidence: float,
    ) -> str:
        """Generate a concise human-readable summary of the critique."""
        total = len(verified_claims)
        supported = sum(1 for vc in verified_claims if vc.get("supported", False))
        unsupported = total - supported

        parts: list[str] = [
            f"Critique complete. "
            f"{supported}/{total} claims supported "
            f"(confidence: {overall_confidence:.2f})."
        ]

        if contradictions:
            parts.append(
                f"Detected {len(contradictions)} contradiction(s)."
            )
        if knowledge_gaps:
            parts.append(
                f"Identified {len(knowledge_gaps)} knowledge gap(s)."
            )
        if unsupported:
            parts.append(
                f"{unsupported} claim(s) lack sufficient supporting evidence."
            )

        return " ".join(parts)

    # ------------------------------------------------------------------
    # Formatting Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _format_documents(documents: list[RetrievedDocument]) -> str:
        """Format retrieved documents for inclusion in LLM prompts."""
        if not documents:
            return "(no documents provided)"

        lines: list[str] = []
        for i, d in enumerate(documents):
            lines.append(
                f"[{i + 1}] Title: {d.title or 'Untitled'} | "
                f"Score: {d.score:.3f} | "
                f"Source: {d.source_type} | "
                f"ID: {d.doc_id}"
            )
            lines.append(f"    Content: {d.content[:500]}")
        return "\n".join(lines)

    @staticmethod
    def _format_sources(sources: list[Source]) -> str:
        """Format structured sources for inclusion in LLM prompts."""
        if not sources:
            return "(no sources provided)"

        lines: list[str] = []
        for i, s in enumerate(sources):
            lines.append(
                f"[{i + 1}] Type: {s.kind} | Title: {s.title} | ID: {s.id}"
            )
            if s.excerpt:
                lines.append(f"    Excerpt: {s.excerpt[:300]}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # JSON Parsing
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_json(response: str) -> dict[str, Any]:
        """Parse JSON from an LLM response with multiple fallbacks.

        Strategies tried in order:
        1. Direct ``json.loads`` on the raw response
        2. Extract from `````json```` code fences
        3. Extract from generic ````` code fences
        4. Extract the outermost ``{`` … ``}`` pair
        5. Return an empty dict as last resort
        """
        text = response.strip()
        if not text:
            return {}

        # Strategy 1: direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Strategy 2: ```json … ``` fence
        if "```json" in text:
            _, _, rest = text.partition("```json")
            json_str, _, _ = rest.partition("```")
            if json_str.strip():
                try:
                    return json.loads(json_str.strip())
                except json.JSONDecodeError:
                    pass

        # Strategy 3: any code fence
        if "```" in text:
            _, _, rest = text.partition("```")
            json_str, _, _ = rest.partition("```")
            if json_str.strip():
                try:
                    return json.loads(json_str.strip())
                except json.JSONDecodeError:
                    pass

        # Strategy 4: outermost braces
        brace_start = text.find("{")
        brace_end = text.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            candidate = text[brace_start : brace_end + 1]
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass

        logger.warning("Failed to parse JSON from LLM response: %.200s", response)
        return {}

    # ------------------------------------------------------------------
    # Safe Default
    # ------------------------------------------------------------------

    @staticmethod
    def _empty_result(reason: str) -> CriticOutput:
        """Return a safe default when the critic cannot produce results."""
        return CriticOutput(overall_confidence=0.0, summary=reason)
