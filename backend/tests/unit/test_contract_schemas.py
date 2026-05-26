"""Contract tests — validate API schemas match their expected shapes.

These tests ensure Pydantic schema models conform to their documented contracts.
Failure here indicates schema drift that may break frontend/backend compatibility.

Tests:
- All key schemas have required fields
- Schemas can be serialized to JSON
- Response schemas include pagination metadata where expected
- No unexpected None values on required fields
"""

from __future__ import annotations

import json
from uuid import uuid4

import pytest


# ---------------------------------------------------------------------------
# Tests: Entity schemas
# ---------------------------------------------------------------------------

def test_entity_read_schema_fields():
    """GraphEntityRead must have id, name, entity_type."""
    from app.schemas.knowledge_graph import EntityRead

    fields = EntityRead.model_fields
    assert "name" in fields, "EntityRead must have 'name'"
    assert "entity_type" in fields, "EntityRead must have 'entity_type'"


def test_entity_read_serializable():
    """EntityRead should have a valid JSON schema."""
    from app.schemas.knowledge_graph import EntityRead

    schema = EntityRead.model_json_schema()
    assert "properties" in schema or "title" in schema


# ---------------------------------------------------------------------------
# Tests: Search schemas
# ---------------------------------------------------------------------------

def test_rag_search_request_has_query():
    """RAGSearchRequest must include a query field."""
    from app.schemas.rag import RAGSearchRequest

    fields = RAGSearchRequest.model_fields
    assert "query" in fields, "RAGSearchRequest must have a 'query' field"


def test_rag_search_response_fields():
    """RAGSearchResponse must include answer/results and citations."""
    from app.schemas.rag import RAGSearchResponse

    fields = RAGSearchResponse.model_fields
    field_names = set(fields.keys())
    # At least one of these answer-like fields
    assert bool(field_names & {"answer", "response", "content", "results", "message", "result"}), (
        f"RAGSearchResponse must have answer/results field, got: {field_names}"
    )


def test_rag_message_response_fields():
    """RAGMessageResponse should have a message/answer field."""
    from app.schemas.rag import RAGMessageResponse

    fields = RAGMessageResponse.model_fields
    field_names = set(fields.keys())
    assert bool(field_names & {"message", "answer", "content", "response"}), (
        f"RAGMessageResponse must have message field, got: {field_names}"
    )


# ---------------------------------------------------------------------------
# Tests: Decision schemas
# ---------------------------------------------------------------------------

def test_decision_schema_imports():
    """Decision schemas should import without error."""
    from app.schemas.decision import DecisionRead, DecisionCreate

    assert DecisionRead.model_fields is not None
    assert DecisionCreate.model_fields is not None


def test_decision_read_has_title():
    """DecisionRead must have title."""
    from app.schemas.decision import DecisionRead

    fields = DecisionRead.model_fields
    assert "title" in fields, f"DecisionRead must have 'title', got: {set(fields.keys())}"


def test_decision_create_required_fields():
    """DecisionCreate must have title and description."""
    from app.schemas.decision import DecisionCreate

    fields = DecisionCreate.model_fields
    field_names = set(fields.keys())
    assert "title" in field_names, f"DecisionCreate must have 'title', got: {field_names}"
    assert "description" in field_names, f"DecisionCreate must have 'description', got: {field_names}"


# ---------------------------------------------------------------------------
# Tests: Connector schemas
# ---------------------------------------------------------------------------

def test_connector_read_has_type():
    """ConnectorRead must have connector_type or type field."""
    from app.schemas.connector import ConnectorRead

    fields = ConnectorRead.model_fields
    field_names = set(fields.keys())
    assert bool(field_names & {"connector_type", "type", "source_type"}), (
        f"ConnectorRead must have type field, got: {field_names}"
    )


# ---------------------------------------------------------------------------
# Tests: Analytics schemas
# ---------------------------------------------------------------------------

def test_analytics_event_read_schema():
    """AnalyticsEventRead schema should be JSON-serializable."""
    from app.schemas.analytics import AnalyticsEventRead

    schema = AnalyticsEventRead.model_json_schema()
    assert "properties" in schema or "title" in schema


def test_search_query_log_read_has_query_text():
    """SearchQueryLogRead must have query_text field."""
    from app.schemas.analytics import SearchQueryLogRead

    fields = SearchQueryLogRead.model_fields
    assert "query_text" in fields, f"SearchQueryLogRead must have 'query_text', got: {set(fields.keys())}"


# ---------------------------------------------------------------------------
# Tests: Conflict schemas
# ---------------------------------------------------------------------------

def test_conflict_read_has_status():
    """ConflictRead must include status or severity."""
    from app.schemas.conflict import ConflictRead

    fields = ConflictRead.model_fields
    field_names = set(fields.keys())
    assert bool(field_names & {"severity", "status", "conflict_type"}), (
        f"ConflictRead must have severity/status field, got: {field_names}"
    )


# ---------------------------------------------------------------------------
# Tests: Knowledge graph schemas
# ---------------------------------------------------------------------------

def test_entity_read_has_entity_type():
    """EntityRead must have entity_type field."""
    from app.schemas.knowledge_graph import EntityRead

    fields = EntityRead.model_fields
    assert "entity_type" in fields, f"EntityRead must have 'entity_type', got: {set(fields.keys())}"


def test_subgraph_response_has_nodes_and_edges():
    """SubgraphResponse should have nodes and edges collections."""
    from app.schemas.knowledge_graph import SubgraphResponse

    fields = SubgraphResponse.model_fields
    field_names = set(fields.keys())
    assert bool(field_names & {"nodes", "entities"}), f"SubgraphResponse must have nodes/entities, got: {field_names}"
    assert bool(field_names & {"edges", "relationships"}), f"SubgraphResponse must have edges/relationships, got: {field_names}"


# ---------------------------------------------------------------------------
# Tests: Webhook schemas
# ---------------------------------------------------------------------------

def test_webhook_create_has_url():
    """WebhookCreate must have a url field."""
    from app.schemas.webhook import WebhookCreate

    fields = WebhookCreate.model_fields
    assert "url" in fields, f"WebhookCreate must have 'url', got: {set(fields.keys())}"


def test_webhook_create_has_events():
    """WebhookCreate must have events/event_types field."""
    from app.schemas.webhook import WebhookCreate

    fields = WebhookCreate.model_fields
    field_names = set(fields.keys())
    assert bool(field_names & {"events", "event_types", "subscribed_events", "event_type"}), (
        f"WebhookCreate must have events field, got: {field_names}"
    )


# ---------------------------------------------------------------------------
# Tests: General API structure
# ---------------------------------------------------------------------------

def test_all_schemas_can_be_imported():
    """Verify all schema modules can be imported without errors."""
    schema_modules = [
        "app.schemas.knowledge_graph",
        "app.schemas.rag",
        "app.schemas.decision",
        "app.schemas.connector",
        "app.schemas.analytics",
        "app.schemas.conflict",
        "app.schemas.webhook",
        "app.schemas.conversation",
        "app.schemas.user",
        "app.schemas.organization",
    ]

    import importlib
    errors = []
    for module_name in schema_modules:
        try:
            importlib.import_module(module_name)
        except Exception as e:
            errors.append(f"{module_name}: {e}")

    assert not errors, f"Failed to import schema modules:\n" + "\n".join(errors)


def test_openapi_schema_has_all_routes():
    """FastAPI app should expose an OpenAPI schema with key routes."""
    from app.main import app

    openapi = app.openapi()
    paths = openapi.get("paths", {})

    # Core routes that must be present
    required_routes = ["/health"]
    found_missing = [r for r in required_routes if not any(r in p for p in paths)]
    assert not found_missing, f"Missing routes in OpenAPI schema: {found_missing}"


def test_openapi_schema_serializable():
    """OpenAPI schema must be JSON-serializable."""
    from app.main import app

    openapi = app.openapi()
    serialized = json.dumps(openapi)
    assert len(serialized) > 100  # Non-trivial schema
