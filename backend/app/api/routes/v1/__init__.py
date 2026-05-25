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
from app.api.routes.v1 import staleness as staleness_routes
from app.api.routes.v1 import analytics as analytics_routes
from app.api.routes.v1 import onboarding as onboarding_routes

v1_router = APIRouter()

# Health check routes (no auth required)
v1_router.include_router(health.router, tags=["health"])

# Authentication routes
v1_router.include_router(auth.router, prefix="/auth", tags=["auth"])

# User routes
v1_router.include_router(users.router, prefix="/users", tags=["users"])

# Staleness detection routes
v1_router.include_router(
    staleness_routes.router,
    prefix="/staleness",
    tags=["staleness"],
)

# Analytics and dashboards
v1_router.include_router(
    analytics_routes.router,
    prefix="/analytics",
    tags=["analytics"],
)

# Onboarding paths
v1_router.include_router(
    onboarding_routes.router,
    prefix="/onboarding",
    tags=["onboarding"],
)

# Admin routes
v1_router.include_router(
    admin_ratings.router,
    prefix="/admin",
    tags=["admin"],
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
