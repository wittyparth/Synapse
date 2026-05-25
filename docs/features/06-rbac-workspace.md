# Feature 06: RBAC & Workspace — Extended Permissions

## What This Is

Extends the template's existing Organization-level RBAC (`owner/admin/member/viewer`) with Synapse-specific resource-level permissions. Adds audit logging for all destructive operations and RLS policies for multi-tenant data isolation.

**Template provides:** Organization, OrganizationMember (with roles), `ActiveOrg` dependency, `RequireOrgRole` checks.

---

## Synapse-Resource Permissions Matrix

| Resource | OWNER | ADMIN | MEMBER | VIEWER |
|----------|-------|-------|--------|--------|
| **Connectors** | Connect, disconnect, sync | Connect, sync | View, trigger sync | View |
| **Knowledge Graph** | CRUD, merge entities | CRUD, merge | Read, suggest edits | Read |
| **Entities** | CRUD, merge, delete | CRUD, merge | Read, suggest edits | Read |
| **Decisions** | CRUD all | CRUD all | CRUD own, read all | Read |
| **Conflict Resolution** | Resolve, dismiss all | Resolve, dismiss all | Acknowledge | Read |
| **Staleness Reviews** | Archive, keep all | Archive, keep all | Review assigned | Read |
| **Onboarding Paths** | CRUD all | CRUD all | Generate own | None |
| **Analytics** | Full access | Full access | Read dashboards | None |
| **Evals** | Run, view all | View results | None | None |
| **Webhook Config** | CRUD | CRUD | None | None |
| **Billing** | CRUD | View | None | None |

---

## Implementation

### Resource-Level Permission Check

```python
from functools import wraps
from app.api.deps import ActiveOrg, CurrentUser

class SynapsePermission:
    """Resource-level permission checker extending template's org roles."""
    
    RESOURCE_PERMISSIONS = {
        "connector":  {"VIEWER": ["read"], "MEMBER": ["read", "sync"], 
                        "ADMIN": ["read", "sync", "manage"], "OWNER": ["*"]},
        "knowledge_graph": {"VIEWER": ["read"], "MEMBER": ["read", "suggest"],
                            "ADMIN": ["read", "write", "merge"], "OWNER": ["*"]},
        "decision":    {"VIEWER": ["read"], "MEMBER": ["read", "create"],
                        "ADMIN": ["read", "create", "delete"], "OWNER": ["*"]},
        "conflict":    {"VIEWER": ["read"], "MEMBER": ["read", "acknowledge"],
                        "ADMIN": ["read", "resolve"], "OWNER": ["*"]},
    }
    
    @staticmethod
    def require(resource: str, action: str):
        """FastAPI dependency: check resource-level permission."""
        async def dependency(current_user=Depends(CurrentUser), 
                             active_org=Depends(ActiveOrg)):
            member = await org_repo.get_member(active_org.id, current_user.id)
            if not member:
                raise HTTPException(403, "Not a member of this organization")
            
            allowed = SynapsePermission.RESOURCE_PERMISSIONS[resource]
            role_actions = allowed.get(member.role.upper(), [])
            if "*" not in role_actions and action not in role_actions:
                raise HTTPException(403, f"'{action}' not allowed on '{resource}' for role '{member.role}'")
            return member
        return dependency
```

### Usage in Routes

```python
@router.post("/api/v1/connectors/{type}/oauth/authorize")
async def start_oauth(
    type: str,
    member = Depends(SynapsePermission.require("connector", "manage")),
    active_org = Depends(ActiveOrg),
):
    ...
```

### Audit Logging

```python
class AuditService:
    """Logs all destructive operations."""
    
    AUDITABLE_ACTIONS = {
        "connector.disconnect", "connector.reset",
        "entity.merge", "entity.delete",
        "decision.delete",
        "conflict.resolve", "conflict.dismiss",
        "staleness.archive",
        "member.role_change", "member.remove",
        "webhook.delete",
    }
    
    async def log(self, action: str, target_type: str, target_id: UUID,
                  user_id: UUID, org_id: UUID, changes: dict | None = None):
        if action in self.AUDITABLE_ACTIONS:
            await self.repo.create(AuditLog(
                action=action, target_type=target_type, target_id=str(target_id),
                user_id=str(user_id), org_id=str(org_id), changes=changes or {}
            ))
```

---

### OpenCode Delegation Notes
- **ultrabrain**: Permission matrix design, SynapsePermission class
- **quick**: Extend API routes to use new permission dependencies, audit service, AuditLog queries
- Template's existing `deps.py` `RequireOrgRole` already provides org-level checks — layer SynapsePermission on top
