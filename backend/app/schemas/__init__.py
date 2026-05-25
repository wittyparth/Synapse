"""Pydantic schemas."""
# ruff: noqa: I001, RUF022 - Imports structured for Jinja2 template conditionals

from app.schemas.token import Token, TokenPayload
from app.schemas.user import UserCreate, UserRead, UserUpdate

from app.schemas.conversation import (
    ConversationCreate,
    ConversationRead,
    ConversationUpdate,
    MessageCreate,
    MessageRead,
    ToolCallRead,
)

from app.schemas.webhook import (
    WebhookCreate,
    WebhookRead,
    WebhookUpdate,
    WebhookDeliveryRead,
    WebhookListResponse,
    WebhookDeliveryListResponse,
    WebhookTestResponse,
)

from app.schemas.sync_source import (
    ConnectorConfigField,
    ConnectorInfo,
    ConnectorList,
    SyncSourceCreate,
    SyncSourceList,
    SyncSourceRead,
    SyncSourceUpdate,
)

from app.schemas.organization import (
    OrganizationCreate,
    OrganizationRead,
    OrganizationUpdate,
    OrganizationMemberCreate,
    OrganizationMemberRead,
    OrganizationMemberUpdate,
    OrganizationMemberRole,
)

from app.schemas.connector import (
    ConnectorCreate,
    ConnectorRead,
    ConnectorUpdate,
    ConnectorRunCreate,
    ConnectorRunRead,
    ConnectorRunUpdate,
    ConnectorType,
    SyncMode,
    SyncStatus,
)

from app.schemas.document import (
    UnifiedDocumentCreate,
    UnifiedDocumentRead,
    UnifiedDocumentUpdate,
    DocumentChunkCreate,
    DocumentChunkRead,
    DocumentChunkUpdate,
)

from app.schemas.entity import (
    GraphEntityCreate,
    GraphEntityRead,
    GraphEntityUpdate,
    EntityAliasCreate,
    EntityAliasRead,
    EntityAliasUpdate,
)

from app.schemas.relationship import (
    GraphRelationshipCreate,
    GraphRelationshipRead,
    GraphRelationshipUpdate,
)

from app.schemas.decision import (
    DecisionCreate,
    DecisionRead,
    DecisionUpdate,
    DecisionOptionCreate,
    DecisionOptionRead,
    DecisionOptionUpdate,
    DecisionOutcomeCreate,
    DecisionOutcomeRead,
    DecisionOutcomeUpdate,
)

from app.schemas.conflict import (
    ConflictCreate,
    ConflictRead,
    ConflictUpdate,
    ConflictEvidenceCreate,
    ConflictEvidenceRead,
    ConflictEvidenceUpdate,
)

from app.schemas.staleness import (
    StalenessReviewCreate,
    StalenessReviewRead,
    StalenessReviewUpdate,
)

from app.schemas.evaluation import (
    EvaluationRunCreate,
    EvaluationRunRead,
    EvaluationRunUpdate,
    EvaluationResultCreate,
    EvaluationResultRead,
    EvaluationResultUpdate,
)

from app.schemas.analytics import (
    SearchQueryLogCreate,
    SearchQueryLogRead,
    SearchQueryLogUpdate,
    AnalyticsEventCreate,
    AnalyticsEventRead,
    AnalyticsEventUpdate,
    OnboardingPathCreate,
    OnboardingPathRead,
    OnboardingPathUpdate,
)

__all__ = [
    # Token
    "Token",
    "TokenPayload",
    # User
    "UserCreate",
    "UserRead",
    "UserUpdate",
    # Conversation
    "ConversationCreate",
    "ConversationRead",
    "ConversationUpdate",
    "MessageCreate",
    "MessageRead",
    "ToolCallRead",
    # Webhook
    "WebhookCreate",
    "WebhookRead",
    "WebhookUpdate",
    "WebhookDeliveryRead",
    "WebhookListResponse",
    "WebhookDeliveryListResponse",
    "WebhookTestResponse",
    # Sync Source
    "SyncSourceCreate",
    "SyncSourceRead",
    "SyncSourceUpdate",
    "SyncSourceList",
    "ConnectorInfo",
    "ConnectorList",
    "ConnectorConfigField",
    # Organization
    "OrganizationCreate",
    "OrganizationRead",
    "OrganizationUpdate",
    "OrganizationMemberCreate",
    "OrganizationMemberRead",
    "OrganizationMemberUpdate",
    "OrganizationMemberRole",
    # Connector
    "ConnectorCreate",
    "ConnectorRead",
    "ConnectorUpdate",
    "ConnectorRunCreate",
    "ConnectorRunRead",
    "ConnectorRunUpdate",
    "ConnectorType",
    "SyncMode",
    "SyncStatus",
    # Document
    "UnifiedDocumentCreate",
    "UnifiedDocumentRead",
    "UnifiedDocumentUpdate",
    "DocumentChunkCreate",
    "DocumentChunkRead",
    "DocumentChunkUpdate",
    # Entity
    "GraphEntityCreate",
    "GraphEntityRead",
    "GraphEntityUpdate",
    "EntityAliasCreate",
    "EntityAliasRead",
    "EntityAliasUpdate",
    # Relationship
    "GraphRelationshipCreate",
    "GraphRelationshipRead",
    "GraphRelationshipUpdate",
    # Decision
    "DecisionCreate",
    "DecisionRead",
    "DecisionUpdate",
    "DecisionOptionCreate",
    "DecisionOptionRead",
    "DecisionOptionUpdate",
    "DecisionOutcomeCreate",
    "DecisionOutcomeRead",
    "DecisionOutcomeUpdate",
    # Conflict
    "ConflictCreate",
    "ConflictRead",
    "ConflictUpdate",
    "ConflictEvidenceCreate",
    "ConflictEvidenceRead",
    "ConflictEvidenceUpdate",
    # Staleness
    "StalenessReviewCreate",
    "StalenessReviewRead",
    "StalenessReviewUpdate",
    # Evaluation
    "EvaluationRunCreate",
    "EvaluationRunRead",
    "EvaluationRunUpdate",
    "EvaluationResultCreate",
    "EvaluationResultRead",
    "EvaluationResultUpdate",
    # Analytics
    "SearchQueryLogCreate",
    "SearchQueryLogRead",
    "SearchQueryLogUpdate",
    "AnalyticsEventCreate",
    "AnalyticsEventRead",
    "AnalyticsEventUpdate",
    "OnboardingPathCreate",
    "OnboardingPathRead",
    "OnboardingPathUpdate",
]
