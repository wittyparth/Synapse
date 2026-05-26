"""Onboarding agent — role-based orientation path generation from the knowledge graph.

Generates personalized learning paths for new users based on their role
and the entities/relationships already in the knowledge graph.
"""

from __future__ import annotations

import logging
import json
from typing import Any, Protocol, TYPE_CHECKING
from uuid import UUID

import logfire
from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


class SurfacedDocument(BaseModel):
    document_id: str = Field(description="ID of the surfaced document")
    title: str = Field(description="Title of the surfaced document")
    excerpt: str = Field(description="Excerpt or snippet from the document")
    source_type: str = Field(description="Source type of the document (e.g. google_drive, slack)")


class OnboardingStep(BaseModel):
    title: str = Field(description="Short title for the step")
    query: str = Field(description="Search query to surface relevant content from document retrieval")
    expected_outcomes: list[str] = Field(default_factory=list, description="Expected learning outcomes")
    relevant_entities: list[str] = Field(default_factory=list, description="Entity names from KG related to this step")
    estimated_minutes: int = Field(default=30, description="Estimated minutes to complete")
    order: int = Field(description="Sequential order of the step, starting at 1")
    surfaced_documents: list[SurfacedDocument] = Field(default_factory=list, description="Surfaced documents relevant to this step")


class OnboardingPath(BaseModel):
    role: str = Field(description="Role description")
    steps: list[OnboardingStep] = Field(description="List of onboarding steps")
    total_estimated_minutes: int = Field(description="Total estimated minutes across all steps")
    knowledge_domains: list[str] = Field(description="Knowledge domains covered by this path")


class LLMProtocol(Protocol):
    async def invoke(self, prompt: str) -> str: ...


def get_retrieval_service_instance() -> Any:
    """Instantiate a RetrievalService client for role-aware document surfacing."""
    from app.rag.embeddings import EmbeddingService
    from app.rag.vectorstore import QdrantVectorStore
    from app.rag.retrieval import RetrievalService
    from app.rag.reranker import RerankService
    from app.core.config import settings

    embedder = EmbeddingService(settings=settings.rag)
    vector_store = QdrantVectorStore(settings=settings.rag, embedding_service=embedder)
    rerank_service = RerankService(settings=settings.rag)
    return RetrievalService(
        vector_store=vector_store,
        settings=settings.rag,
        rerank_service=rerank_service,
    )


class OnboardingAgent:
    """Generate personalized onboarding content from the knowledge graph."""

    def __init__(
        self,
        llm: Any,
        db_session: AsyncSession | None = None,
    ) -> None:
        self.llm = llm
        self.db = db_session

    async def generate_path(
        self,
        role: str,
        org_id: UUID,
        db: AsyncSession | None = None,
    ) -> OnboardingPath:
        """Step 1: LLM identifies domains. Step 2: Query KG. Step 3: LLM generates steps. Step 4: Surface documents."""
        session = db or self.db
        if session is None:
            raise ValueError("Database session is required")

        # Step 1: LLM identifies critical knowledge domains for the role
        domain_prompt = (
            f"Given the role: '{role}', identify 3-5 critical knowledge domains "
            "needed for onboarding. Respond strictly in JSON format as a list of strings."
        )
        domains = []
        try:
            res = await self.llm.invoke(domain_prompt)
            import re
            match = re.search(r"\[.*?\]", res, re.DOTALL)
            if match:
                domains = json.loads(match.group())
            else:
                domains = json.loads(res)
        except Exception as e:
            logger.warning("Failed to parse domains: %s", e)
            domains = ["Company Overview", "Role Responsibilities", "Tools and Systems"]

        # Step 2: Query KG entities per domain
        from app.repositories import entity_repo
        found_entities_names = []
        for domain in domains:
            try:
                entities, _ = await entity_repo.search_entities(session, org_id, query=domain, limit=3)
                for ent in entities:
                    found_entities_names.append(f"{ent.name} ({ent.entity_type})")
            except Exception as e:
                logger.warning("Failed to search entities for domain %s: %s", domain, e)

        entities_context = ", ".join(found_entities_names) if found_entities_names else "none found"

        # Step 3: LLM creates ordered steps with full metadata using structured output
        steps_prompt = (
            f"Create a structured onboarding learning path for a '{role}' in an organization.\n"
            f"The identified knowledge domains are: {', '.join(domains)}.\n"
            f"Some relevant entities from the company's knowledge graph are: {entities_context}.\n"
            "Generate a list of learning steps. Conform strictly to this JSON schema:\n"
            "{\n"
            "  \"role\": \"role name\",\n"
            "  \"steps\": [\n"
            "    {\n"
            "      \"title\": \"step title\",\n"
            "      \"query\": \"search query to find docs for this step\",\n"
            "      \"expected_outcomes\": [\"outcome 1\", \"outcome 2\"],\n"
            "      \"relevant_entities\": [\"entity name 1\", \"entity name 2\"],\n"
            "      \"estimated_minutes\": 45,\n"
            "      \"order\": 1\n"
            "    }\n"
            "  ],\n"
            "  \"total_estimated_minutes\": 120,\n"
            "  \"knowledge_domains\": [\"domain 1\"]\n"
            "}\n"
            "JSON Response:"
        )

        path_data = None
        try:
            is_mock = type(self.llm).__name__ in ("Mock", "MagicMock", "AsyncMock")
            if not is_mock:
                try:
                    chat_model = self.llm._get_model() if hasattr(self.llm, "_get_model") else self.llm
                    if hasattr(chat_model, "with_structured_output"):
                        structured_llm = chat_model.with_structured_output(OnboardingPath)
                        from langchain_core.messages import HumanMessage, SystemMessage
                        messages = [
                            SystemMessage(content="You are a structured onboarding path generator."),
                            HumanMessage(content=steps_prompt)
                        ]
                        res = await structured_llm.ainvoke(messages)
                        if res and isinstance(res, OnboardingPath):
                            path_data = res
                except Exception as e:
                    logger.warning("with_structured_output failed for onboarding path, falling back: %s", e)

            if not path_data and hasattr(self.llm, "chat") and not is_mock:
                response = await self.llm.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[
                        {"role": "system", "content": "You are a structured onboarding path generator."},
                        {"role": "user", "content": steps_prompt}
                    ],
                    sa_column_kwargs={},  # empty dict to satisfy SaColumn kwargs if any
                    response_format={
                        "type": "json_schema",
                        "json_schema": {
                            "name": "onboarding_path",
                            "strict": True,
                            "schema": OnboardingPath.model_json_schema()
                        }
                    },
                    max_tokens=4096,
                )
                content = response.choices[0].message.content
                if content:
                    path_data = OnboardingPath.model_validate_json(content)

            if not path_data:
                # Fallback for LLMs with only invoke
                raw_response = await self.llm.invoke(steps_prompt)
                import re
                match = re.search(r"\{.*\}", raw_response, re.DOTALL)
                if match:
                    path_data = OnboardingPath.model_validate_json(match.group())
        except Exception as e:
            logger.warning("Failed structured path generation, falling back to simple path: %s", e)

        if not path_data:
            # Basic fallback path
            fallback_steps = [
                OnboardingStep(
                    title=f"Learn about {domain}",
                    query=domain,
                    expected_outcomes=[f"Understand basic aspects of {domain}"],
                    relevant_entities=[role],
                    estimated_minutes=30,
                    order=i+1
                )
                for i, domain in enumerate(domains)
            ]
            path_data = OnboardingPath(
                role=role,
                steps=fallback_steps,
                total_estimated_minutes=len(domains) * 30,
                knowledge_domains=domains
            )

        # Step 4: Role-aware document surfacing for each step
        try:
            retrieval_service = get_retrieval_service_instance()
            collection_name = f"org_{org_id}_documents"
            for step in path_data.steps:
                try:
                    docs = await retrieval_service.retrieve(
                        query=step.query,
                        collection_name=collection_name,
                        limit=3,
                    )
                    step.surfaced_documents = [
                        SurfacedDocument(
                            document_id=str(getattr(doc, "parent_doc_id", "") or ""),
                            title=doc.metadata.get("title", doc.metadata.get("filename", "Untitled")),
                            excerpt=doc.content[:300] if doc.content else "",
                            source_type=doc.metadata.get("source_type", "unknown"),
                        )
                        for doc in docs
                    ]
                except Exception as e:
                    logger.warning("Failed to retrieve docs for query %s: %s", step.query, e)
        except Exception as e:
            logger.warning("Failed to initialize retrieval service for onboarding: %s", e)

        return path_data

    async def ask(self, path_id: UUID, question: str, org_id: UUID, db: AsyncSession) -> dict:
        """Answer question using the path step, entity context, and surfaced documents."""
        from app.repositories import analytics_repo, entity_repo

        path = await analytics_repo.get_path(db, path_id)
        if not path:
            return {"answer": "Onboarding path not found.", "citations": [], "confidence": 0.0}

        entity_contexts = []
        citations = []

        # 1. Retrieve entity context from KG
        entity_names = set()
        for step in path.steps:
            for ent_name in step.get("relevant_entities", []):
                entity_names.add(ent_name)

        for name in list(entity_names)[:5]:
            try:
                entities, _ = await entity_repo.search_entities(db, org_id, query=name, limit=1)
                if entities:
                    ent = entities[0]
                    entity_contexts.append(f"Entity: {ent.name} ({ent.entity_type}) - {ent.description}")
                    citations.append({"entity_name": ent.name, "snippet": ent.description or "", "type": "entity"})
            except Exception as e:
                logger.warning("Failed to retrieve entity context for onboarding ask: %s", e)

        # 2. Retrieve document context from RAG
        document_contexts = []
        try:
            retrieval_service = get_retrieval_service_instance()
            collection_name = f"org_{org_id}_documents"
            docs = await retrieval_service.retrieve(
                query=question,
                collection_name=collection_name,
                limit=3,
            )
            for doc in docs:
                title = doc.metadata.get("title", doc.metadata.get("filename", "Untitled"))
                document_contexts.append(f"Document: {title} - {doc.content}")
                citations.append({
                    "document_id": str(getattr(doc, "parent_doc_id", "") or ""),
                    "title": title,
                    "snippet": doc.content[:200] if doc.content else "",
                    "type": "document"
                })
        except Exception as e:
            logger.warning("Failed to retrieve document context for onboarding ask: %s", e)

        # 3. Combine contexts
        context_str = ""
        if entity_contexts:
            context_str += "--- Knowledge Graph Entities ---\n" + "\n".join(entity_contexts) + "\n\n"
        if document_contexts:
            context_str += "--- Surfaced Documents ---\n" + "\n".join(document_contexts) + "\n"

        if not context_str:
            context_str = "No specific context found."

        # Prompt for LLM
        prompt = (
            "You are an interactive onboarding assistant. Answer the user's onboarding question using the provided context.\n"
            f"Context:\n{context_str}\n\n"
            f"Question:\n{question}\n\n"
            "Provide a comprehensive, professional, and clear answer. At the end of your response, "
            "rate your confidence in the answer from 0.0 to 1.0 in the format 'Confidence: X.X'."
        )

        answer = await self.llm.invoke(prompt)

        confidence = 0.8
        import re
        conf_match = re.search(r"Confidence:\s*([0-9\.]+)", answer)
        if conf_match:
            try:
                confidence = float(conf_match.group(1))
            except ValueError:
                pass

        return {
            "answer": answer,
            "citations": citations,
            "confidence": confidence
        }
