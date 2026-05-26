"""Resource-level RBAC — full permission matrix for Synapse.

Hierarchy (higher includes all lower permissions):
  viewer → member → admin → owner

Resources
---------
  connector          Data source connectors (OAuth, webhooks, etc.)
  knowledge_graph    Graph entities, relationships, aliases
  decision           Decision memory records and options/outcomes
  conflict           Entity conflict queue (HITL)
  staleness_review   Knowledge staleness review tasks
  analytics          Usage and quality analytics
  onboarding         Guided onboarding paths
  eval               Evaluation / quality metrics
  organization       Org settings and membership management

Actions
-------
  create        Create a new resource
  read          Read / list resources
  update        Modify an existing resource
  delete        Hard-delete a resource
  trigger_sync  Kick off a connector sync run
  merge         Merge duplicate graph entities
  resolve       Resolve a knowledge conflict
  archive       Soft-archive a resource
  generate      Generate AI-produced content (onboarding path, summary)
  approve       Approve a HITL workflow item

Permission rules
----------------
  viewer  : read analytics, decisions, conflicts, staleness_review, knowledge_graph
  member  : + create/update decisions, generate onboarding paths, run searches
  admin   : + create/delete connectors, trigger_sync, resolve conflicts, merge entities,
              approve HITL review items
  owner   : all actions including archive and delete org data

Migration guide (from _validate_org_access)
-------------------------------------------
Routes currently use a local ``_validate_org_access`` helper that only checks
org membership (any role).  To migrate each endpoint:

  OLD:
      await _validate_org_access(db, user, organization_id)

  NEW (with resource + action granularity):
      from app.core.permissions import require_permission
      await require_permission(db, user.id, organization_id,
                               resource="connector", action="create")

The ``require_permission`` function queries the ``organization_members`` table,
gets the user's role, then calls ``has_permission(role, resource, action)``
which checks the PERMISSION_MATRIX.  A missing membership or insufficient role
raises ``app.core.exceptions.AuthorizationError`` (HTTP 403).

Example per-route migration:
  POST /connectors         → require_permission(..., "connector",  "create")
  GET  /connectors         → require_permission(..., "connector",  "read")
  POST /connectors/{}/sync → require_permission(..., "connector",  "trigger_sync")
  DEL  /connectors/{}      → require_permission(..., "connector",  "delete")
  GET  /analytics          → require_permission(..., "analytics",  "read")
  POST /decisions          → require_permission(..., "decision",   "create")
  GET  /conflicts          → require_permission(..., "conflict",   "read")
  POST /conflicts/{}/resolve → require_permission(..., "conflict", "resolve")
  POST /knowledge/merge    → require_permission(..., "knowledge_graph", "merge")
"""

from __future__ import annotations

import logging
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.organization import OrganizationMember, OrganizationMemberRole

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums for resources and actions
# ---------------------------------------------------------------------------


class Resource(StrEnum):
    """All named resources that carry RBAC permissions."""

    CONNECTOR = "connector"
    KNOWLEDGE_GRAPH = "knowledge_graph"
    DECISION = "decision"
    CONFLICT = "conflict"
    STALENESS_REVIEW = "staleness_review"
    ANALYTICS = "analytics"
    ONBOARDING = "onboarding"
    EVAL = "eval"
    ORGANIZATION = "organization"


class Action(StrEnum):
    """All named actions that can be performed on resources."""

    CREATE = "create"
    READ = "read"
    UPDATE = "update"
    DELETE = "delete"
    TRIGGER_SYNC = "trigger_sync"
    MERGE = "merge"
    RESOLVE = "resolve"
    ARCHIVE = "archive"
    GENERATE = "generate"
    APPROVE = "approve"


# ---------------------------------------------------------------------------
# Role rank — for "minimum required role" comparisons
# ---------------------------------------------------------------------------

_ROLE_RANK: dict[str, int] = {
    OrganizationMemberRole.VIEWER: 0,
    OrganizationMemberRole.MEMBER: 1,
    OrganizationMemberRole.ADMIN: 2,
    OrganizationMemberRole.OWNER: 3,
}

# Keep the old ResourceOp / OP_REQUIRED_ROLE for backward compatibility with
# existing deps.py code that imports them.
from enum import StrEnum as _StrEnum  # noqa: E402 — intentional re-import alias


class ResourceOp(_StrEnum):
    """Deprecated: simple 4-op enum kept for backward compatibility."""

    CREATE = "create"
    READ = "read"
    UPDATE = "update"
    DELETE = "delete"


OP_REQUIRED_ROLE: dict[ResourceOp, OrganizationMemberRole] = {
    ResourceOp.READ: OrganizationMemberRole.VIEWER,
    ResourceOp.CREATE: OrganizationMemberRole.MEMBER,
    ResourceOp.UPDATE: OrganizationMemberRole.MEMBER,
    ResourceOp.DELETE: OrganizationMemberRole.ADMIN,
}


def has_min_role(
    user_role: OrganizationMemberRole | str,
    required_role: OrganizationMemberRole,
) -> bool:
    """Return True if *user_role* is at or above *required_role* in the hierarchy.

    Kept for backward compatibility with deps.py ``require_org_role``.
    """
    if isinstance(user_role, str):
        try:
            user_role = OrganizationMemberRole(user_role)
        except ValueError:
            return False
    user_rank = _ROLE_RANK.get(user_role, -1)
    required_rank = _ROLE_RANK.get(required_role, -1)
    return user_rank >= required_rank


# ---------------------------------------------------------------------------
# Full RBAC permission matrix
# ---------------------------------------------------------------------------
#
# Key:   (Resource, Action)
# Value: minimum OrganizationMemberRole required (inclusive hierarchy applies)
#
# If a (resource, action) pair is *absent* from the matrix, the action is
# implicitly denied for all roles (principle of least privilege).

PERMISSION_MATRIX: dict[tuple[str, str], OrganizationMemberRole] = {
    # ── analytics ───────────────────────────────────────────────────────────
    (Resource.ANALYTICS, Action.READ): OrganizationMemberRole.VIEWER,
    (Resource.ANALYTICS, Action.GENERATE): OrganizationMemberRole.MEMBER,
    # ── knowledge_graph ─────────────────────────────────────────────────────
    (Resource.KNOWLEDGE_GRAPH, Action.READ): OrganizationMemberRole.VIEWER,
    (Resource.KNOWLEDGE_GRAPH, Action.CREATE): OrganizationMemberRole.MEMBER,
    (Resource.KNOWLEDGE_GRAPH, Action.UPDATE): OrganizationMemberRole.MEMBER,
    (Resource.KNOWLEDGE_GRAPH, Action.DELETE): OrganizationMemberRole.ADMIN,
    (Resource.KNOWLEDGE_GRAPH, Action.MERGE): OrganizationMemberRole.ADMIN,
    (Resource.KNOWLEDGE_GRAPH, Action.ARCHIVE): OrganizationMemberRole.OWNER,
    # ── decision ────────────────────────────────────────────────────────────
    (Resource.DECISION, Action.READ): OrganizationMemberRole.VIEWER,
    (Resource.DECISION, Action.CREATE): OrganizationMemberRole.MEMBER,
    (Resource.DECISION, Action.UPDATE): OrganizationMemberRole.MEMBER,
    (Resource.DECISION, Action.DELETE): OrganizationMemberRole.ADMIN,
    (Resource.DECISION, Action.ARCHIVE): OrganizationMemberRole.OWNER,
    # ── conflict ────────────────────────────────────────────────────────────
    (Resource.CONFLICT, Action.READ): OrganizationMemberRole.VIEWER,
    (Resource.CONFLICT, Action.RESOLVE): OrganizationMemberRole.ADMIN,
    (Resource.CONFLICT, Action.APPROVE): OrganizationMemberRole.ADMIN,
    (Resource.CONFLICT, Action.DELETE): OrganizationMemberRole.OWNER,
    # ── staleness_review ────────────────────────────────────────────────────
    (Resource.STALENESS_REVIEW, Action.READ): OrganizationMemberRole.VIEWER,
    (Resource.STALENESS_REVIEW, Action.UPDATE): OrganizationMemberRole.MEMBER,
    (Resource.STALENESS_REVIEW, Action.RESOLVE): OrganizationMemberRole.ADMIN,
    (Resource.STALENESS_REVIEW, Action.APPROVE): OrganizationMemberRole.ADMIN,
    # ── onboarding ──────────────────────────────────────────────────────────
    (Resource.ONBOARDING, Action.READ): OrganizationMemberRole.MEMBER,
    (Resource.ONBOARDING, Action.GENERATE): OrganizationMemberRole.MEMBER,
    (Resource.ONBOARDING, Action.UPDATE): OrganizationMemberRole.ADMIN,
    (Resource.ONBOARDING, Action.DELETE): OrganizationMemberRole.ADMIN,
    # ── eval ────────────────────────────────────────────────────────────────
    (Resource.EVAL, Action.READ): OrganizationMemberRole.MEMBER,
    (Resource.EVAL, Action.CREATE): OrganizationMemberRole.ADMIN,
    (Resource.EVAL, Action.UPDATE): OrganizationMemberRole.ADMIN,
    (Resource.EVAL, Action.DELETE): OrganizationMemberRole.OWNER,
    # ── connector ───────────────────────────────────────────────────────────
    (Resource.CONNECTOR, Action.READ): OrganizationMemberRole.MEMBER,
    (Resource.CONNECTOR, Action.CREATE): OrganizationMemberRole.ADMIN,
    (Resource.CONNECTOR, Action.UPDATE): OrganizationMemberRole.ADMIN,
    (Resource.CONNECTOR, Action.DELETE): OrganizationMemberRole.ADMIN,
    (Resource.CONNECTOR, Action.TRIGGER_SYNC): OrganizationMemberRole.ADMIN,
    (Resource.CONNECTOR, Action.ARCHIVE): OrganizationMemberRole.OWNER,
    # ── organization ────────────────────────────────────────────────────────
    (Resource.ORGANIZATION, Action.READ): OrganizationMemberRole.MEMBER,
    (Resource.ORGANIZATION, Action.UPDATE): OrganizationMemberRole.ADMIN,
    (Resource.ORGANIZATION, Action.DELETE): OrganizationMemberRole.OWNER,
    (Resource.ORGANIZATION, Action.ARCHIVE): OrganizationMemberRole.OWNER,
}


# ---------------------------------------------------------------------------
# has_permission — pure function, no I/O
# ---------------------------------------------------------------------------


def has_permission(user_role: str, resource: str, action: str) -> bool:
    """Return True if *user_role* is permitted to perform *action* on *resource*.

    Uses the PERMISSION_MATRIX with the role hierarchy (owner > admin > member
    > viewer).  Any (resource, action) pair absent from the matrix is denied.

    Args:
        user_role: The user's role string (e.g. ``"admin"``).
        resource:  Resource name (e.g. ``"connector"``).
        action:    Action name (e.g. ``"create"``).

    Returns:
        ``True`` if permitted, ``False`` otherwise.
    """
    min_role = PERMISSION_MATRIX.get((resource, action))
    if min_role is None:
        # Action on this resource is not defined — deny by default
        logger.debug(
            "Permission denied: (resource=%r, action=%r) not in PERMISSION_MATRIX",
            resource,
            action,
        )
        return False

    try:
        role_enum = OrganizationMemberRole(user_role)
    except ValueError:
        logger.warning("Unknown org role %r — denying permission", user_role)
        return False

    user_rank = _ROLE_RANK.get(role_enum, -1)
    required_rank = _ROLE_RANK.get(min_role, 999)
    return user_rank >= required_rank


# ---------------------------------------------------------------------------
# get_user_org_role — async DB lookup
# ---------------------------------------------------------------------------


async def get_user_org_role(
    db: AsyncSession,
    user_id: UUID,
    org_id: UUID,
) -> str | None:
    """Return the user's role string in *org_id*, or ``None`` if not a member.

    Args:
        db:      Async SQLAlchemy session.
        user_id: ID of the user to look up.
        org_id:  ID of the organization.

    Returns:
        Role string (e.g. ``"admin"``) or ``None`` if the user has no membership.
    """
    result = await db.execute(
        select(OrganizationMember.role).where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.organization_id == org_id,
        )
    )
    row = result.scalar_one_or_none()
    return row  # str | None


# ---------------------------------------------------------------------------
# require_permission — async guard, raises HTTP 403
# ---------------------------------------------------------------------------


async def require_permission(
    db: AsyncSession,
    user_id: UUID,
    org_id: UUID,
    resource: str,
    action: str,
) -> None:
    """Assert that *user_id* may perform *action* on *resource* in *org_id*.

    Queries the ``organization_members`` table to resolve the user's current
    role, then delegates to :func:`has_permission`.

    Args:
        db:       Async SQLAlchemy session.
        user_id:  Authenticated user's UUID.
        org_id:   Target organization UUID.
        resource: Resource name from the PERMISSION_MATRIX keys.
        action:   Action name from the PERMISSION_MATRIX keys.

    Raises:
        app.core.exceptions.AuthorizationError: HTTP 403 if the user has no
            membership or insufficient role.
    """
    from app.core.exceptions import AuthorizationError

    role = await get_user_org_role(db, user_id, org_id)
    if role is None:
        logger.info(
            "Permission denied: user %s is not a member of org %s", user_id, org_id
        )
        raise AuthorizationError(
            message="User does not belong to this organization",
        )

    if not has_permission(role, resource, action):
        logger.info(
            "Permission denied: user %s role=%r cannot %s on %s in org %s",
            user_id,
            role,
            action,
            resource,
            org_id,
        )
        raise AuthorizationError(
            message=(
                f"Role '{role}' is insufficient to perform '{action}' "
                f"on resource '{resource}'. "
                f"Required: {PERMISSION_MATRIX.get((resource, action), 'undefined')!r} or higher."
            ),
        )

    logger.debug(
        "Permission granted: user %s role=%r %s on %s in org %s",
        user_id,
        role,
        action,
        resource,
        org_id,
    )
