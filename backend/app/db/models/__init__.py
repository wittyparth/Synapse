"""Database models.

Template-provided models plus Synapse-specific additions.
"""

# ruff: noqa: I001, RUF022 - Imports structured for Jinja2 template conditionals
from app.db.models.user import User, UserRole
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.webhook import Webhook, WebhookDelivery
from app.db.models.chat_file import ChatFile
from app.db.models.message_rating import MessageRating
from app.db.models.rag_document import RAGDocument
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.models.conversation_share import ConversationShare

# 🔶 Synapse-specific models
from app.db.models.organization import Organization, OrganizationMember, OrganizationMemberRole
from app.db.models.connector import Connector, ConnectorRun, ConnectorType
from app.db.models.document import UnifiedDocument, DocumentChunk
from app.db.models.entity import GraphEntity, EntityAlias
from app.db.models.relationship import GraphRelationship
from app.db.models.decision import Decision, DecisionOption, DecisionOutcome
from app.db.models.conflict import Conflict, ConflictEvidence, ExtractedClaim
from app.db.models.staleness import StalenessReview
from app.db.models.evaluation import EvaluationRun, EvaluationResult
from app.db.models.analytics import SearchQueryLog, AnalyticsEvent, OnboardingPath

__all__ = [
    # Template
    "User",
    "UserRole",
    "Conversation",
    "Message",
    "ToolCall",
    "Webhook",
    "WebhookDelivery",
    "ChatFile",
    "MessageRating",
    "RAGDocument",
    "SyncLog",
    "SyncSource",
    "ConversationShare",
    # 🔶 Synapse
    "Organization",
    "OrganizationMember",
    "OrganizationMemberRole",
    "Connector",
    "ConnectorRun",
    "ConnectorType",
    "UnifiedDocument",
    "DocumentChunk",
    "GraphEntity",
    "EntityAlias",
    "GraphRelationship",
    "Decision",
    "DecisionOption",
    "DecisionOutcome",
    "Conflict",
    "ConflictEvidence",
    "ExtractedClaim",
    "StalenessReview",
    "EvaluationRun",
    "EvaluationResult",
    "SearchQueryLog",
    "AnalyticsEvent",
    "OnboardingPath",
]
