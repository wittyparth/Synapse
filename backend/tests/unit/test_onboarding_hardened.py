"""Tests for the hardened OnboardingService and OnboardingAgent."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, AsyncMock, patch
from uuid import uuid4

import pytest

from app.db.models.analytics import OnboardingPath as DBOnboardingPath
from app.db.models.entity import GraphEntity
from app.rag.models import SearchResult
from app.services.agents.onboarding import OnboardingAgent, OnboardingPath, OnboardingStep, SurfacedDocument
from app.services.onboarding_service import OnboardingService


class AsyncContextManagerMock:
    def __init__(self, value: object) -> None:
        self.value = value

    async def __aenter__(self) -> object:
        return self.value

    async def __aexit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        pass


@pytest.mark.asyncio
async def test_generate_path_synthesis_and_surfacing() -> None:
    """Test that path generation identifies domains, queries KG, generates steps, and surfaces documents."""
    org_id = uuid4()
    role = "Data Scientist"

    # Mock LLM calls
    mock_llm = AsyncMock()
    # First invoke for domains
    mock_llm.invoke.side_effect = [
        json.dumps(["Machine Learning", "Data Pipelines"]),
        # Second invoke fallback for steps schema
        json.dumps({
            "role": "Data Scientist",
            "steps": [
                {
                    "title": "Setup local workspace",
                    "query": "workspace configuration",
                    "expected_outcomes": ["Workspace active"],
                    "relevant_entities": ["Jupyter", "Docker"],
                    "estimated_minutes": 45,
                    "order": 1,
                    "surfaced_documents": []
                }
            ],
            "total_estimated_minutes": 45,
            "knowledge_domains": ["Machine Learning"]
        })
    ]

    # Mock entity search
    mock_entity = MagicMock(spec=GraphEntity)
    mock_entity.name = "Jupyter"
    mock_entity.entity_type = "tool"
    
    # Mock document retrieval
    mock_doc = MagicMock(spec=SearchResult)
    mock_doc.parent_doc_id = uuid4()
    mock_doc.content = "Setup your local workspace using Jupyter and Docker container."
    mock_doc.metadata = {"title": "Workspace Setup Guide", "source_type": "google_drive"}

    mock_retrieval = AsyncMock()
    mock_retrieval.retrieve.return_value = [mock_doc]

    mock_db = AsyncMock()

    agent = OnboardingAgent(llm=mock_llm, db_session=mock_db)

    with patch("app.repositories.entity_repo.search_entities", return_value=([mock_entity], 1)), \
         patch("app.services.agents.onboarding.get_retrieval_service_instance", return_value=mock_retrieval):

        path = await agent.generate_path(role, org_id)

        assert isinstance(path, OnboardingPath)
        assert path.role == "Data Scientist"
        assert len(path.steps) == 1
        
        step = path.steps[0]
        assert step.title == "Setup local workspace"
        assert step.query == "workspace configuration"
        
        # Verify document surfacing worked and populated surfaced_documents
        assert len(step.surfaced_documents) == 1
        doc = step.surfaced_documents[0]
        assert doc.document_id == str(mock_doc.parent_doc_id)
        assert doc.title == "Workspace Setup Guide"
        assert doc.source_type == "google_drive"
        assert "Setup your local workspace" in doc.excerpt


@pytest.mark.asyncio
async def test_interactive_qa_agent_hybrid_context() -> None:
    """Test interactive Q&A agent retrieves both KG entities and RAG documents for context."""
    path_id = uuid4()
    org_id = uuid4()
    question = "How do I configure Jupyter?"

    # Mock DB onboarding path
    mock_db_path = DBOnboardingPath(
        id=path_id,
        organization_id=org_id,
        role="Data Scientist",
        steps=[
            {
                "title": "Setup local workspace",
                "query": "workspace configuration",
                "relevant_entities": ["Jupyter"],
                "surfaced_documents": []
            }
        ]
    )

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_db.execute.return_value = mock_result

    # Mock KG Entity lookup
    mock_entity = MagicMock(spec=GraphEntity)
    mock_entity.name = "Jupyter"
    mock_entity.entity_type = "tool"
    mock_entity.description = "Interactive development environment."

    # Mock RAG Document lookup
    mock_doc = MagicMock(spec=SearchResult)
    mock_doc.parent_doc_id = uuid4()
    mock_doc.content = "Configure Jupyter by writing custom jupyter_config.py."
    mock_doc.metadata = {"title": "Jupyter Configuration Details", "source_type": "google_drive"}

    mock_retrieval = AsyncMock()
    mock_retrieval.retrieve.return_value = [mock_doc]

    mock_llm = AsyncMock()
    mock_llm.invoke.return_value = "Here is how to configure Jupyter. Confidence: 0.95"

    agent = OnboardingAgent(llm=mock_llm, db_session=mock_db)

    with patch("app.repositories.analytics_repo.get_path", return_value=mock_db_path), \
         patch("app.repositories.entity_repo.search_entities", return_value=([mock_entity], 1)), \
         patch("app.services.agents.onboarding.get_retrieval_service_instance", return_value=mock_retrieval):

        ans = await agent.ask(path_id, question, org_id, mock_db)

        # Verify Q&A details
        assert "configure Jupyter" in ans["answer"]
        assert ans["confidence"] == 0.95
        
        # Verify hybrid citations (should contain both entity and document citations)
        citations = ans["citations"]
        assert len(citations) == 2
        
        entity_cit = [c for c in citations if c.get("type") == "entity"][0]
        assert entity_cit["entity_name"] == "Jupyter"
        assert entity_cit["snippet"] == "Interactive development environment."
        
        doc_cit = [c for c in citations if c.get("type") == "document"][0]
        assert doc_cit["title"] == "Jupyter Configuration Details"
        assert doc_cit["document_id"] == str(mock_doc.parent_doc_id)
        assert "Configure Jupyter by writing" in doc_cit["snippet"]


@pytest.mark.asyncio
async def test_get_progress_percentage() -> None:
    """Test progress percentage computation in OnboardingService."""
    path_id = uuid4()
    mock_db_path = DBOnboardingPath(
        id=path_id,
        organization_id=uuid4(),
        role="Data Scientist",
        steps=[{"order": 1}, {"order": 2}, {"order": 3}, {"order": 4}],
        completed_steps=2
    )

    mock_db = AsyncMock()
    service = OnboardingService(db=mock_db)

    with patch("app.repositories.analytics_repo.get_path", return_value=mock_db_path):
        progress = await service.get_progress(path_id)
        assert progress["total_steps"] == 4
        assert progress["completed_steps"] == 2
        assert progress["progress_percentage"] == 50.0
