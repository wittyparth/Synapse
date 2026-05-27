"""API dependencies.

Dependency injection factories for services, repositories, and authentication.
"""
# ruff: noqa: I001 - Imports structured for Jinja2 template conditionals

import logging
from typing import Annotated
from uuid import UUID

logger = logging.getLogger(__name__)

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer

from app.core.config import settings
from app.db.session import get_db_session
from sqlalchemy.ext.asyncio import AsyncSession

DBSession = Annotated[AsyncSession, Depends(get_db_session)]
from fastapi import Request

from app.clients.redis import RedisClient


async def get_redis(request: Request) -> RedisClient:
    """Get Redis client from lifespan state."""
    return request.state.redis  # type: ignore[no-any-return]


Redis = Annotated[RedisClient, Depends(get_redis)]


# === Service Dependencies ===

from app.services.user import UserService
from app.services.webhook import WebhookService
from app.services.conversation import ConversationService


def get_user_service(db: DBSession) -> UserService:
    """Create UserService instance with database session."""
    return UserService(db)


UserSvc = Annotated[UserService, Depends(get_user_service)]


def get_webhook_service(db: DBSession) -> WebhookService:
    """Create WebhookService instance with database session."""
    return WebhookService(db)


WebhookSvc = Annotated[WebhookService, Depends(get_webhook_service)]


def get_conversation_service(db: DBSession) -> ConversationService:
    """Create ConversationService instance with database session."""
    return ConversationService(db)


ConversationSvc = Annotated[ConversationService, Depends(get_conversation_service)]

from app.services.conversation_share import ConversationShareService


def get_conversation_share_service(db: DBSession) -> ConversationShareService:
    """Create ConversationShareService instance with database session."""
    return ConversationShareService(db)


ConversationShareSvc = Annotated[ConversationShareService, Depends(get_conversation_share_service)]

# Message rating service
from app.services.message_rating import MessageRatingService


def get_rating_service(db: DBSession) -> MessageRatingService:
    """Create MessageRatingService instance with database session."""
    return MessageRatingService(db)


MessageRatingSvc = Annotated[MessageRatingService, Depends(get_rating_service)]
from app.services.rag_document import RAGDocumentService
from app.services.rag_sync import RAGSyncService
from app.services.sync_source import SyncSourceService


def get_rag_document_service(db: DBSession) -> RAGDocumentService:
    """Create RAGDocumentService instance with database session."""
    return RAGDocumentService(db)


def get_rag_sync_service(db: DBSession) -> RAGSyncService:
    """Create RAGSyncService instance with database session."""
    return RAGSyncService(db)


def get_sync_source_service(db: DBSession) -> SyncSourceService:
    """Create SyncSourceService instance with database session."""
    return SyncSourceService(db)


RAGDocumentSvc = Annotated[RAGDocumentService, Depends(get_rag_document_service)]
RAGSyncSvc = Annotated[RAGSyncService, Depends(get_rag_sync_service)]
SyncSourceSvc = Annotated[SyncSourceService, Depends(get_sync_source_service)]
from app.services.connector_service import ConnectorService


def get_connector_service(db: DBSession) -> ConnectorService:
    """Create ConnectorService instance with database session."""
    return ConnectorService(db)


ConnectorSvc = Annotated[ConnectorService, Depends(get_connector_service)]
from app.services.file_upload import FileUploadService


def get_file_upload_service(db: DBSession) -> FileUploadService:
    """Create FileUploadService instance with database session."""
    return FileUploadService(db)


FileUploadSvc = Annotated[FileUploadService, Depends(get_file_upload_service)]
# === Authentication Dependencies ===

from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.permissions import ResourceOp, has_min_role
from app.db.models.organization import OrganizationMember, OrganizationMemberRole
from app.db.models.user import User, UserRole

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login")


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    user_service: UserSvc,
) -> User:
    """Get current authenticated user from JWT token.

    Returns the full User object including role information.

    Raises:
        AuthenticationError: If token is invalid or user not found.
    """
    from uuid import UUID

    from app.core.security import verify_token

    payload = verify_token(token)
    if payload is None:
        raise AuthenticationError(message="Invalid or expired token")

    # Ensure this is an access token, not a refresh token
    if payload.get("type") != "access":
        raise AuthenticationError(message="Invalid token type")

    user_id = payload.get("sub")
    if user_id is None:
        raise AuthenticationError(message="Invalid token payload")

    user = await user_service.get_by_id(UUID(user_id))
    if not user.is_active:
        raise AuthenticationError(message="User account is disabled")

    return user


class RoleChecker:
    """Dependency class for role-based access control.

    Usage:
        # Require admin role
        @router.get("/admin-only")
        async def admin_endpoint(
            user: Annotated[User, Depends(RoleChecker(UserRole.ADMIN))]
        ):
            ...

        # Require any authenticated user
        @router.get("/users")
        async def users_endpoint(
            user: Annotated[User, Depends(get_current_user)]
        ):
            ...
    """

    def __init__(self, required_role: UserRole) -> None:
        self.required_role = required_role

    async def __call__(
        self,
        user: Annotated[User, Depends(get_current_user)],
    ) -> User:
        """Check if user has the required role.

        Raises:
            AuthorizationError: If user doesn't have the required role.
        """
        if not user.has_role(self.required_role):
            raise AuthorizationError(
                message=f"Role '{self.required_role.value}' required for this action"
            )
        return user


async def get_current_active_superuser(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Get current user and verify they are a superuser.

    Raises:
        AuthorizationError: If user is not a superuser.
    """
    if not current_user.has_role(UserRole.ADMIN):
        raise AuthorizationError(message="Admin privileges required")
    return current_user


from uuid import UUID, uuid4

from fastapi import Query
from sqlalchemy import select


async def resolve_org_id(
    db: DBSession,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    organization_id: UUID | None = Query(None),
) -> UUID:
    """Resolve the effective organization ID for the current request.

    Priority:
    1. Explicit ``organization_id`` query parameter
    2. ``X-Organization-Id`` request header
    3. User's first organization membership (from ``organization_members``)
    4. Auto-create a personal organization for the user
    """
    if organization_id is not None:
        return organization_id

    # Try X-Organization-Id header
    org_id_header = request.headers.get("X-Organization-Id")
    if org_id_header:
        try:
            return UUID(org_id_header)
        except (ValueError, TypeError):
            pass

    # Query user's primary (first) organization via membership table
    from app.db.models.organization import Organization, OrganizationMember

    result = await db.execute(
        select(OrganizationMember.organization_id)
        .where(OrganizationMember.user_id == user.id)
        .limit(1)
    )
    row = result.scalar_one_or_none()
    if row is not None:
        return row

    # Auto-create a personal organization for the user
    import json

    org_id = uuid4()
    org = Organization(
        id=org_id,
        name=f"{user.full_name or user.email}&#39;s Org",
        slug=f"personal-{user.id.hex[:8]}",
        is_personal=True,
        created_by_user_id=user.id,
        settings=json.dumps({}),
    )
    db.add(org)

    membership = OrganizationMember(
        id=uuid4(),
        organization_id=org_id,
        user_id=user.id,
        role="owner",
    )
    db.add(membership)
    await db.flush()

    return org_id


# Type aliases for dependency injection
CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentSuperuser = Annotated[User, Depends(get_current_active_superuser)]
CurrentAdmin = Annotated[User, Depends(RoleChecker(UserRole.ADMIN))]
OrgID = Annotated[UUID, Depends(resolve_org_id)]


# === Resource-level Org Role Checker ===


class require_org_role:
    """Dependency factory: verify the user has at least *min_role* in the current org.

    Usage::

        @router.post("/connectors")
        async def create_connector(
            ...,
            _: Annotated[None, Depends(require_org_role(OrganizationMemberRole.MEMBER))],
        ):
            ...

    Combines with ``OrgID`` — the org is resolved from query/header/membership.
    """

    def __init__(
        self,
        min_role: OrganizationMemberRole | None = None,
        *,
        op: ResourceOp | None = None,
    ) -> None:
        if min_role is None and op is None:
            min_role = OrganizationMemberRole.MEMBER
        if min_role is None and op is not None:
            from app.core.permissions import OP_REQUIRED_ROLE

            min_role = OP_REQUIRED_ROLE.get(op, OrganizationMemberRole.MEMBER)
        self.min_role = min_role or OrganizationMemberRole.MEMBER

    async def __call__(
        self,
        db: DBSession,
        user: CurrentUser,
        organization_id: OrgID = None,
    ) -> None:
        """Look up the user's org role and compare against *min_role*."""
        result = await db.execute(
            select(OrganizationMember).where(
                OrganizationMember.user_id == user.id,
                OrganizationMember.organization_id == organization_id,
            )
        )
        member = result.scalar_one_or_none()
        if member is None:
            raise AuthorizationError(message="User does not belong to this organization")
        if not has_min_role(member.role, self.min_role):
            raise AuthorizationError(
                message=f"Org role '{self.min_role.value}' or higher required for this action",
            )


# WebSocket authentication dependency
from fastapi import WebSocket, Cookie


_WS_TOKEN_PROTOCOL_PREFIX = "access_token."


def _extract_ws_auth(websocket: WebSocket) -> tuple[str | None, str | None]:
    """Parse Sec-WebSocket-Protocol header for an auth token + app subprotocol.

    Clients pass the token as a subprotocol of the form
    ``access_token.<JWT>`` alongside an optional application subprotocol
    (e.g. ``chat``). Returns (token, app_subprotocol) — either may be None.
    """
    raw = websocket.headers.get("sec-websocket-protocol") or ""
    token: str | None = None
    app_subprotocol: str | None = None
    for proto in (p.strip() for p in raw.split(",") if p.strip()):
        if proto.startswith(_WS_TOKEN_PROTOCOL_PREFIX):
            token = proto[len(_WS_TOKEN_PROTOCOL_PREFIX) :]
        elif app_subprotocol is None:
            app_subprotocol = proto
    return token, app_subprotocol


async def get_current_user_ws(
    websocket: WebSocket,
    access_token: str | None = Cookie(None),
) -> User:
    """Authenticate a WebSocket connection.

    Token sources, checked in order:
    1. ``Sec-WebSocket-Protocol`` header, in the form ``access_token.<JWT>``.
       The chosen application subprotocol (e.g. ``chat``) is echoed back on
       ``accept()`` via ``websocket.state.accept_subprotocol``.
    2. Same-origin ``access_token`` cookie (fallback for same-origin clients).

    Tokens in query strings are NOT accepted — they leak into logs and
    Referer headers.

    Raises:
        AuthenticationError: If token is invalid or user not found.
    """
    from uuid import UUID

    from app.core.security import verify_token

    subprotocol_token, app_subprotocol = _extract_ws_auth(websocket)
    websocket.state.accept_subprotocol = app_subprotocol

    auth_token = subprotocol_token or access_token

    if not auth_token:
        await websocket.close(code=4001, reason="Missing authentication token")
        raise AuthenticationError(message="Missing authentication token")

    payload = verify_token(auth_token)
    if payload is None:
        await websocket.close(code=4001, reason="Invalid or expired token")
        raise AuthenticationError(message="Invalid or expired token")

    if payload.get("type") != "access":
        await websocket.close(code=4001, reason="Invalid token type")
        raise AuthenticationError(message="Invalid token type")

    user_id = payload.get("sub")
    if user_id is None:
        await websocket.close(code=4001, reason="Invalid token payload")
        raise AuthenticationError(message="Invalid token payload")

    from app.db.session import get_db_context

    async with get_db_context() as db:
        user_service = UserService(db)
        user = await user_service.get_by_id(UUID(user_id))

        if not user.is_active:
            await websocket.close(code=4001, reason="User account is disabled")
            raise AuthenticationError(message="User account is disabled")

        # Eagerly load all columns, then detach from session to avoid
        # "instance not bound to a Session" errors after the context manager exits
        await db.refresh(user)
        db.expunge(user)
        return user


import secrets

from fastapi.security import APIKeyHeader


api_key_header = APIKeyHeader(name=settings.API_KEY_HEADER, auto_error=False)


async def verify_api_key(
    api_key: Annotated[str | None, Depends(api_key_header)],
) -> str:
    """Verify API key from header.

    Uses constant-time comparison to prevent timing attacks.

    Raises:
        AuthenticationError: If API key is missing.
        AuthorizationError: If API key is invalid.
    """
    if api_key is None:
        raise AuthenticationError(message="API Key header missing")
    if not secrets.compare_digest(api_key, settings.API_KEY):
        raise AuthorizationError(message="Invalid API Key")
    return api_key


ValidAPIKey = Annotated[str, Depends(verify_api_key)]

# === RAG Service Dependencies ===

from app.rag.cache import RAGCache
from app.rag.embeddings import EmbeddingService
from app.rag.ingestion import IngestionService
from app.rag.documents import DocumentProcessor
from fastapi import Request
from app.core.config import settings
from app.rag.retrieval import RetrievalService
from app.rag.vectorstore import QdrantVectorStore
from app.services.query_reasoning import (
    # AnswerSynthesizer — imported directly in search.py
    # GraphEnhancedRetriever — DI removed until Plan 06 (see below)
    HybridSearchService,
    MultiHopRetriever,
    RerankerProtocol,
)
# from app.services.knowledge_graph.extractor import EntityExtractor  # unused


def get_rag_cache(redis: Redis) -> RAGCache:
    """Create RAGCache instance wired to Redis."""
    return RAGCache(redis=redis)


RAGCacheDeps = Annotated[RAGCache, Depends(get_rag_cache)]


def get_embedding_service(request: Request, cache: RAGCacheDeps) -> EmbeddingService:
    """Get embedding service from lifespan state or create new if not available."""
    if request and hasattr(request.state, "embedding_service"):
        return request.state.embedding_service  # type: ignore[no-any-return]
    return EmbeddingService(settings=settings.rag, cache=cache)


# Type Alias for the Embedder
EmbeddingSvc = Annotated[EmbeddingService, Depends(get_embedding_service)]

from app.rag.vectorstore import BaseVectorStore


def get_vectorstore(request: Request, embedder: EmbeddingSvc) -> BaseVectorStore:
    """Get vector store client from lifespan state or create new."""
    if request and hasattr(request.state, "vector_store"):
        return request.state.vector_store  # type: ignore[no-any-return]
    return QdrantVectorStore(settings=settings.rag, embedding_service=embedder)


VectorStoreSvc = Annotated[BaseVectorStore, Depends(get_vectorstore)]


def get_retrieval_service(request: Request, vector_store: VectorStoreSvc, cache: RAGCacheDeps) -> RetrievalService:
    """Create RetrievalService instance — uses cached RerankService from lifespan state."""
    if request and hasattr(request.state, "rerank_service"):
        rerank_service = request.state.rerank_service  # type: ignore[no-any-return]
    else:
        from app.rag.reranker import RerankService

        rerank_service = RerankService(settings=settings.rag)
    return RetrievalService(
        vector_store=vector_store,
        settings=settings.rag,
        rerank_service=rerank_service,
        cache=cache,
    )


RetrievalSvc = Annotated[RetrievalService, Depends(get_retrieval_service)]


def get_document_processor() -> DocumentProcessor:
    """Create DocumentProcessor instance."""
    return DocumentProcessor(settings=settings.rag)


DocumentProcessorSvc = Annotated[DocumentProcessor, Depends(get_document_processor)]


def get_ingestion_service(
    processor: DocumentProcessorSvc,
    vector_store: VectorStoreSvc,
    request: Request,
) -> IngestionService:
    """Create IngestionService instance."""

    # Wire webhook dispatch + Redis pub/sub for RAG events
    async def on_rag_event(event: str, data: dict):
        from app.services.webhook import WebhookService

        db = request.state.db if hasattr(request.state, "db") else None
        if db:
            webhook_service = WebhookService(db)
            await webhook_service.dispatch_event(event, data)

        # Publish to Redis pub/sub for SSE consumption
        import json

        import redis.asyncio as aioredis  # type: ignore[no-untyped-call]

        try:
            r = aioredis.from_url(
                f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/{settings.REDIS_DB}"
            )
            await r.publish(
                "rag_status",
                json.dumps({"event": event, "data": data}),
            )
            await r.aclose()
        except Exception:
            logger.exception("Failed to publish RAG event to Redis")

    return IngestionService(processor=processor, vector_store=vector_store, on_event=on_rag_event)


IngestionSvc = Annotated[IngestionService, Depends(get_ingestion_service)]

# === LLM Service Dependencies ===

from app.services.llm import LLMClient, get_default_llm


def get_llm_client() -> LLMClient:
    """Get the default LLM client configured by settings."""
    return get_default_llm()


LLMClientDeps = Annotated[LLMClient, Depends(get_llm_client)]

# === Advanced Retrieval Dependencies ===


def get_hybrid_search_service(
    retrieval: RetrievalSvc,
    llm: LLMClientDeps,
    redis: Redis,
) -> HybridSearchService:
    """Create a HybridSearchService wired to the retrieval service and reranker."""
    from typing import cast

    from app.rag.reranker import RerankService

    reranker = retrieval.rerank_service if retrieval.rerank_service else RerankService(settings=settings.rag)
    return HybridSearchService(
        retrieval_service=retrieval,
        reranker=cast("RerankerProtocol", reranker),
        llm=llm,
        redis=redis,
        settings=settings.rag,
    )


HybridSearchSvc = Annotated["HybridSearchService", Depends(get_hybrid_search_service)]


def get_multi_hop_retriever(
    hybrid_search: HybridSearchSvc,
    llm: LLMClientDeps,
) -> MultiHopRetriever:
    """Create a MultiHopRetriever for complex query decomposition."""
    return MultiHopRetriever(hybrid_search=hybrid_search, llm=llm)


MultiHopRetrieverSvc = Annotated["MultiHopRetriever", Depends(get_multi_hop_retriever)]


# GraphEnhancedRetriever DI removed until KG Querier (Plan 06) is implemented.
# The class itself (app.services.query_reasoning.GraphEnhancedRetriever) accepts
# graph_querier=None only when the querier is not yet available and handles it
# gracefully via hasattr checks. Do NOT inject here until a real GraphQuerier exists.
