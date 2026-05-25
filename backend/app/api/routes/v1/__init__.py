"""API v1 router aggregation."""
# ruff: noqa: I001 - Imports structured for Jinja2 template conditionals

from fastapi import APIRouter

from app.api.routes.v1 import health
from app.api.routes.v1 import admin_ratings, auth, users
from app.api.routes.v1 import conversations
from app.api.routes.v1 import admin_conversations
from app.api.routes.v1 import webhooks
from app.api.routes.v1 import connectors
from app.api.routes.v1 import agent
from app.api.routes.v1 import rag
from app.api.routes.v1 import files
from app.api.routes.v1.knowledge import entities as knowledge_entities
from app.api.routes.v1.decisions import endpoints as decision_endpoints
from app.api.routes.v1.conflicts import endpoints as conflict_endpoints
from app.api.routes.v1 import search as search_routes

v1_router = APIRouter()

# Health check routes (no auth required)
v1_router.include_router(health.router, tags=["health"])

# Authentication routes
v1_router.include_router(auth.router, prefix="/auth", tags=["auth"])

# User routes
v1_router.include_router(users.router, prefix="/users", tags=["users"])

# Admin routes
v1_router.include_router(admin_ratings.router, prefix="/admin/ratings", tags=["admin:ratings"])

# Conversation routes (AI chat persistence)
v1_router.include_router(conversations.router, prefix="/conversations", tags=["conversations"])

# Webhook management routes
v1_router.include_router(webhooks.router, prefix="/webhooks", tags=["webhooks"])

# Webhook incoming routes (from package)
from app.api.routes.v1.webhooks import incoming as webhook_incoming

v1_router.include_router(webhook_incoming.router, prefix="/webhooks", tags=["webhooks-incoming"])

# Connector management routes
v1_router.include_router(connectors.router, prefix="/connectors", tags=["connectors"])

# AI Agent routes
v1_router.include_router(agent.router, tags=["agent"])

# RAG routes
v1_router.include_router(rag.router, prefix="/rag", tags=["rag"])

# File upload/download routes
v1_router.include_router(files.router, tags=["files"])

# Knowledge graph routes
v1_router.include_router(
    knowledge_entities.router,
    prefix="/knowledge",
    tags=["knowledge-graph"],
)

# Decision memory routes
v1_router.include_router(
    decision_endpoints.router,
    prefix="/decisions",
    tags=["decisions"],
)

# Conflict detection routes
v1_router.include_router(
    conflict_endpoints.router,
    prefix="/conflicts",
    tags=["conflicts"],
)

# Query reasoning / search routes
v1_router.include_router(
    search_routes.router,
    prefix="/search",
    tags=["search"],
)

# Admin: conversation browser + user listing
v1_router.include_router(
    admin_conversations.router, prefix="/admin/conversations", tags=["admin-conversations"]
)
