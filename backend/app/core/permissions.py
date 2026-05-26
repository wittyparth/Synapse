"""Resource-level RBAC — org role hierarchy and permission checks.

Implementation of the full RBAC permission matrix for Synapse.

Resources:
- connector
- knowledge_graph
- decision
- conflict
- staleness_review
- analytics
- onboarding
- eval
- organization

Actions:
- create
- read
- update
- delete
- trigger_sync
- merge
- resolve
- archive
- generate
- approve

Roles:
- viewer
- member
- admin
- owner

Usage in routes:
Replace _validate_org_access with require_permission:

@router.get("/{org_id}/decisions")
async def get_decisions(
    org_id: UUID,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    await require_permission(db, user.id, org_id, "decision", "read")
    ...
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select

from app.db.models.organization import OrganizationMemberRole, OrganizationMember

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


# Full RBAC Permission Matrix
# Maps (resource, action) -> set of minimum required roles
PERMISSION_MATRIX: dict[tuple[str, str], set[str]] = {
    # Organization
    ("organization", "read"): {"viewer", "member", "admin", "owner"},
    ("organization", "update"): {"admin", "owner"},
    ("organization", "delete"): {"owner"},
    
    # Analytics
    ("analytics", "read"): {"viewer", "member", "admin", "owner"},
    
    # Decisions
    ("decision", "read"): {"viewer", "member", "admin", "owner"},
    ("decision", "create"): {"member", "admin", "owner"},
    ("decision", "update"): {"member", "admin", "owner"},
    ("decision", "delete"): {"admin", "owner"},
    
    # Conflicts
    ("conflict", "read"): {"viewer", "member", "admin", "owner"},
    ("conflict", "resolve"): {"admin", "owner"},
    ("conflict", "approve"): {"admin", "owner"}, # HITL
    
    # Staleness Review
    ("staleness_review", "read"): {"viewer", "member", "admin", "owner"},
    ("staleness_review", "update"): {"member", "admin", "owner"},
    
    # Knowledge Graph
    ("knowledge_graph", "read"): {"viewer", "member", "admin", "owner"},
    ("knowledge_graph", "create"): {"member", "admin", "owner"},
    ("knowledge_graph", "update"): {"member", "admin", "owner"},
    ("knowledge_graph", "merge"): {"admin", "owner"},
    
    # Onboarding
    ("onboarding", "read"): {"viewer", "member", "admin", "owner"},
    ("onboarding", "generate"): {"member", "admin", "owner"},
    ("onboarding", "update"): {"member", "admin", "owner"},
    ("onboarding", "delete"): {"admin", "owner"},
    
    # Connectors
    ("connector", "read"): {"member", "admin", "owner"},
    ("connector", "create"): {"admin", "owner"},
    ("connector", "update"): {"admin", "owner"},
    ("connector", "delete"): {"admin", "owner"},
    ("connector", "trigger_sync"): {"admin", "owner"},
    
    # Eval
    ("eval", "read"): {"admin", "owner"},
    ("eval", "create"): {"admin", "owner"},
    
    # Archive / Global delete
    ("organization", "archive"): {"owner"},
}


def has_permission(user_role: str, resource: str, action: str) -> bool:
    """Check if the user's role has permission to perform action on resource."""
    allowed_roles = PERMISSION_MATRIX.get((resource, action))
    if not allowed_roles:
        return False
    return user_role in allowed_roles


async def get_user_org_role(db: "AsyncSession", user_id: UUID, org_id: UUID) -> str | None:
    """Get the role of a user in an organization."""
    result = await db.execute(
        select(OrganizationMember)
        .where(OrganizationMember.organization_id == org_id)
        .where(OrganizationMember.user_id == user_id)
    )
    member = result.scalars().first()
    if not member:
        return None
    # Assuming OrganizationMemberRole is an Enum
    return member.role.value if hasattr(member.role, 'value') else str(member.role)


async def require_permission(
    db: "AsyncSession", 
    user_id: UUID, 
    org_id: UUID, 
    resource: str, 
    action: str
) -> None:
    """Enforce that the user has permission to perform action on resource in the org.
    
    Raises HTTPException 403 if unauthorized.
    """
    role = await get_user_org_role(db, user_id, org_id)
    if not role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not a member of this organization",
        )
        
    if not has_permission(role, resource, action):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role}' does not have permission to {action} {resource}",
        )


# ---------------------------------------------------------------------------
# Backward Compatibility layer for deps.py and existing code
# ---------------------------------------------------------------------------

from enum import StrEnum

class ResourceOp(StrEnum):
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

_ROLE_RANK: dict[str | OrganizationMemberRole, int] = {
    "viewer": 0,
    "member": 1,
    "admin": 2,
    "owner": 3,
    OrganizationMemberRole.VIEWER: 0,
    OrganizationMemberRole.MEMBER: 1,
    OrganizationMemberRole.ADMIN: 2,
    OrganizationMemberRole.OWNER: 3,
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
            user_role_str = user_role
        else:
            user_role_str = user_role.value
    else:
        user_role_str = user_role.value

    user_rank = _ROLE_RANK.get(user_role_str, -1)
    required_rank = _ROLE_RANK.get(required_role, -1)
    return user_rank >= required_rank

