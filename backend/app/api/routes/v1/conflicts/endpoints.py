"""Conflict detection API endpoints.

GET    /conflicts                       List conflicts (filter by status, severity)
GET    /conflicts/{id}                  Get conflict with evidence
PATCH  /conflicts/{id}                  Update status, add resolution note
POST   /conflicts/{id}/resolve          Resolve with type + note
GET    /conflicts/dashboard             Dashboard stats
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession, OrgID
from app.core.exceptions import AuthorizationError
from app.core.permissions import require_permission
from app.schemas.conflict import ConflictUpdate
from app.services.conflict import ConflictService

router = APIRouter()




@router.get("/dashboard")
async def conflict_dashboard(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    """Get conflict dashboard statistics."""
    await require_permission(db, user.id, organization_id, "conflict", "read")
    service = ConflictService(db)
    return await service.dashboard(organization_id)


@router.get("")
async def list_conflicts(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    status: str | None = Query(None),
    severity: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> Any:
    """List conflicts with optional filters."""
    await require_permission(db, user.id, organization_id, "conflict", "read")
    service = ConflictService(db)
    return await service.list(
        organization_id,
        status=status,
        severity=severity,
        skip=skip,
        limit=limit,
    )


@router.get("/{conflict_id}")
async def get_conflict(
    db: DBSession,
    user: CurrentUser,
    conflict_id: UUID,
    organization_id: OrgID = None,
) -> Any:
    """Get a conflict with its evidence."""
    await require_permission(db, user.id, organization_id, "conflict", "read")
    service = ConflictService(db)
    return await service.get(conflict_id)


@router.patch("/{conflict_id}")
async def update_conflict(
    db: DBSession,
    user: CurrentUser,
    conflict_id: UUID,
    data: ConflictUpdate,
    organization_id: OrgID = None,
) -> Any:
    """Update a conflict's status or metadata."""
    await require_permission(db, user.id, organization_id, "conflict", "read")
    service = ConflictService(db)
    return await service.update(conflict_id, data)


@router.post("/{conflict_id}/resolve")
async def resolve_conflict(
    db: DBSession,
    user: CurrentUser,
    conflict_id: UUID,
    resolution_type: str,
    resolution_note: str | None = None,
    organization_id: OrgID = None,
) -> Any:
    """Resolve a conflict with type and optional note."""
    await require_permission(db, user.id, organization_id, "conflict", "resolve")
    service = ConflictService(db)
    return await service.resolve(
        conflict_id,
        user.id,
        resolution_type=resolution_type,
        resolution_note=resolution_note,
    )


@router.post("/{conflict_id}/approve")
async def approve_conflict(
    db: DBSession,
    user: CurrentUser,
    conflict_id: UUID,
    organization_id: OrgID = None,
) -> Any:
    """Approve a conflict that requires human-in-the-loop validation."""
    await require_permission(db, user.id, organization_id, "conflict", "resolve")
    
    # 1. Fetch conflict record to verify it exists and get doc ID
    from app.db.models.conflict import Conflict
    stmt = select(Conflict).where(Conflict.id == conflict_id)
    res = await db.execute(stmt)
    conflict = res.scalar_one_or_none()
    if not conflict:
        from app.core.exceptions import NotFoundError
        raise NotFoundError(f"Conflict {conflict_id} not found")
        
    # 2. Re-instantiate ConflictDetectionAgent with checkpointer and resume it
    from app.services.agents.conflict_detection import ConflictDetectionAgent
    from app.services.conflict import ConflictService
    from app.services.llm import get_chat_model_for_assistant
    from app.rag.embeddings import EmbeddingService
    from qdrant_client import AsyncQdrantClient
    from app.core.config import settings
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    
    conn_string = settings.DATABASE_URL_SYNC
    async with AsyncPostgresSaver.from_conn_string(conn_string) as checkpointer:
        model = get_chat_model_for_assistant()
        conflict_svc = ConflictService(db)
        embedder = EmbeddingService(settings=settings.rag)
        qdrant_client = AsyncQdrantClient(
            host=settings.QDRANT_HOST,
            port=settings.QDRANT_PORT,
            api_key=settings.QDRANT_API_KEY or None,
        )
        
        agent = ConflictDetectionAgent(
            llm=model,
            conflict_service=conflict_svc,
            embedder=embedder,
            qdrant_client=qdrant_client,
            checkpointer=checkpointer,
        )
        
        # Resume the graph using the document ID (source_a_id) as the thread_id
        config = {"configurable": {"thread_id": str(conflict.source_a_id)}}
        from langgraph.types import Command
        await agent.graph.ainvoke(Command(resume=True), config=config)
        
    return {"status": "success", "message": f"Conflict {conflict_id} approved."}


@router.post("/{conflict_id}/dismiss")
async def dismiss_conflict(
    db: DBSession,
    user: CurrentUser,
    conflict_id: UUID,
    organization_id: OrgID = None,
) -> Any:
    """Dismiss a conflict (marking it as dismissed/ignored)."""
    await require_permission(db, user.id, organization_id, "conflict", "resolve")
    
    # 1. Fetch conflict record
    from app.db.models.conflict import Conflict
    stmt = select(Conflict).where(Conflict.id == conflict_id)
    res = await db.execute(stmt)
    conflict = res.scalar_one_or_none()
    if not conflict:
        from app.core.exceptions import NotFoundError
        raise NotFoundError(f"Conflict {conflict_id} not found")
        
    # 2. Re-instantiate ConflictDetectionAgent with checkpointer and resume it with False
    from app.services.agents.conflict_detection import ConflictDetectionAgent
    from app.services.conflict import ConflictService
    from app.services.llm import get_chat_model_for_assistant
    from app.rag.embeddings import EmbeddingService
    from qdrant_client import AsyncQdrantClient
    from app.core.config import settings
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    
    conn_string = settings.DATABASE_URL_SYNC
    async with AsyncPostgresSaver.from_conn_string(conn_string) as checkpointer:
        model = get_chat_model_for_assistant()
        conflict_svc = ConflictService(db)
        embedder = EmbeddingService(settings=settings.rag)
        qdrant_client = AsyncQdrantClient(
            host=settings.QDRANT_HOST,
            port=settings.QDRANT_PORT,
            api_key=settings.QDRANT_API_KEY or None,
        )
        
        agent = ConflictDetectionAgent(
            llm=model,
            conflict_service=conflict_svc,
            embedder=embedder,
            qdrant_client=qdrant_client,
            checkpointer=checkpointer,
        )
        
        config = {"configurable": {"thread_id": str(conflict.source_a_id)}}
        from langgraph.types import Command
        await agent.graph.ainvoke(Command(resume=False), config=config)
        
    return {"status": "success", "message": f"Conflict {conflict_id} dismissed."}


@router.get("/{conflict_id}/pending-approval")
async def check_pending_approval(
    db: DBSession,
    user: CurrentUser,
    conflict_id: UUID,
    organization_id: OrgID = None,
) -> Any:
    """Check if the conflict currently awaits Human-in-the-Loop approval."""
    await require_permission(db, user.id, organization_id, "conflict", "read")
    
    from app.db.models.conflict import Conflict
    stmt = select(Conflict).where(Conflict.id == conflict_id)
    res = await db.execute(stmt)
    conflict = res.scalar_one_or_none()
    if not conflict:
        from app.core.exceptions import NotFoundError
        raise NotFoundError(f"Conflict {conflict_id} not found")
        
    return {
        "conflict_id": str(conflict_id),
        "status": conflict.status,
        "is_pending": conflict.status == "pending_approval"
    }
