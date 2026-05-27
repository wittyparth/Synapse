# Plan 18: Permission System — Production-Quality Improvement

## Current State Analysis

The Permission System implements a full RBAC (Role-Based Access Control) matrix with 9 resources × 10 actions × 4 roles. Currently function-based with no caching, no policy-as-code, and no fine-grained resource-level permissions.

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/core/permissions.py` | (full file) | RBAC matrix: `check_permission()`, `require_permission()`, role hierarchy |
| `backend/app/api/deps.py` | (relevant) | `get_current_user`, `require_permission` DI |

### Current RBAC Matrix

| Resource | admin | editor | viewer | custom |
|----------|-------|--------|--------|--------|
| organization | CRUD | read | read | configurable |
| users | CRUD | read | none | configurable |
| documents | CRUD | CRUD | read | configurable |
| collections | CRUD | create,read | read | configurable |
| connectors | CRUD | create,read | read | configurable |
| webhooks | CRUD | create,read | read | configurable |
| conversations | CRUD | CRUD | read | configurable |
| evaluation | CRUD | read | none | configurable |
| analytics | read | read | read | configurable |

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **No permission caching** — `check_permission()` recomputed on every request | — | Adds latency to every protected endpoint |
| 2 | **No resource-level permissions** — permission checked at resource TYPE level, not per resource instance | — | Can't grant access to specific documents only |
| 3 | **No policy-as-code** — RBAC matrix is hardcoded Python dict | — | Can't update permissions without code deploy |
| 4 | **No audit trail for permission checks** — denied access not logged | — | Can't detect unauthorized access attempts |
| 5 | **No rate limiting integration** — permission system doesn't consider rate limits | — | No abuse protection |
| 6 | **No attribute-based conditions** — can't express "document.owner == user.id" | — | Only role-based, no ABAC |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Performance** | Permission checks < 1ms (cached); zero DB queries on hot path |
| **Granularity** | Resource-level permissions (entity_id); ABAC attribute conditions |
| **Auditability** | Every denied access logged with user, resource, action, timestamp |
| **Configurability** | Permission policies stored in DB; admin UI for custom roles |
| **Resilience** | Rate limit aware; cache fallback on Redis failure |

---

## Implementation Plan

### Phase 1: Caching & Performance (Days 1-2)

**1.1 Add permission cache**:
```python
class PermissionCache:
    def __init__(self, redis: Redis | None):
        self.redis = redis
    
    async def check(self, user_id: UUID, resource: str, action: str, 
                     org_id: UUID) -> bool | None:
        """Check cached permission decision. Returns None if not cached."""
        if not self.redis:
            return None
        
        key = f"perm:{org_id}:{user_id}:{resource}:{action}"
        cached = await self.redis.get(key)
        if cached is not None:
            return cached == b"allow"
        return None
    
    async def set(self, user_id: UUID, resource: str, action: str,
                   org_id: UUID, allowed: bool, ttl: int = 300):
        """Cache a permission decision."""
        if not self.redis:
            return
        key = f"perm:{org_id}:{user_id}:{resource}:{action}"
        await self.redis.setex(key, ttl, b"allow" if allowed else b"deny")
    
    async def invalidate_user(self, user_id: UUID, org_id: UUID):
        """Invalidate all cached permissions for a user (on role change)."""
        if not self.redis:
            return
        # Pattern-based deletion
        pattern = f"perm:{org_id}:{user_id}:*"
        async for key in self.redis.scan_iter(match=pattern):
            await self.redis.delete(key)
```

**1.2 Integrate cache into permission check**:
```python
async def check_permission(
    user: User, resource: str, action: str,
    org_id: UUID, cache: PermissionCache | None = None
) -> bool:
    """Check permission with caching."""
    
    # Try cache first
    if cache:
        cached = await cache.check(user.id, resource, action, org_id)
        if cached is not None:
            return cached
    
    # Compute permission (existing logic)
    role = user.role
    allowed = _check_rbac_matrix(role, resource, action)
    
    # Cache result
    if cache:
        await cache.set(user.id, resource, action, org_id, allowed)
    
    # Audit denied access
    if not allowed:
        await _audit_denied_access(user, resource, action, org_id)
    
    return allowed
```

### Phase 2: Resource-Level Permissions & ABAC (Days 3-5)

**2.1 Add resource-level permission model**:
```python
class ResourcePermission(Base):
    """Fine-grained per-resource permission overrides."""
    __tablename__ = "resource_permissions"
    
    id: UUID
    organization_id: UUID
    resource_type: str  # document, connector, collection, etc.
    resource_id: UUID   # specific entity ID
    user_id: UUID       # who this permission is for
    permission: str     # read, write, admin
    granted_by: UUID    # who granted it
    expires_at: datetime | None
    created_at: datetime

class ResourcePermissionChecker:
    """Check resource-level permissions with RBAC fallback."""
    
    async def check(self, user: User, resource_type: str, resource_id: UUID, 
                     action: str, org_id: UUID) -> bool:
        # 1. Resource-level override
        perm = await resource_perm_repo.find(user.id, resource_type, resource_id)
        if perm:
            action_permitted = self._perm_to_actions(perm.permission)
            if action in action_permitted:
                return True
        
        # 2. Fall back to RBAC
        return await check_permission(user, resource_type, action, org_id)
```

**2.2 Add ABAC attribute conditions**:
```python
class ABACCondition:
    """Attribute-based condition for fine-grained access control."""
    
    @staticmethod
    def is_owner(resource: Any, user_id: UUID) -> bool:
        """Condition: user owns the resource."""
        return getattr(resource, "owner_id", None) == user_id
    
    @staticmethod
    def is_team_member(user_teams: list[UUID], resource_team_id: UUID) -> bool:
        """Condition: user belongs to resource's team."""
        return resource_team_id in user_teams
    
    @staticmethod
    def in_same_org(user_org: UUID, resource_org: UUID) -> bool:
        """Condition: user and resource are in same org."""
        return user_org == resource_org

# Policy example:
POLICIES = {
    "document:write": [
        {"role": "admin", "effect": "allow"},
        {"role": "editor", "effect": "allow"},
        {"condition": "is_owner", "effect": "allow"},
        {"effect": "deny"}
    ]
}
```

### Phase 3: Audit & Rate Limiting (Days 6-7)

**3.1 Add permission audit trail**:
```python
class PermissionAudit:
    """Audit all denied access attempts."""
    
    async def log_denied(self, user: User, resource: str, action: str, 
                          org_id: UUID, reason: str = "rbac_denied"):
        """Log a denied permission check."""
        
        await audit_repo.create(AuditLog(
            organization_id=org_id,
            user_id=user.id,
            action="permission.denied",
            resource_type=resource,
            metadata={
                "action": action,
                "reason": reason,
                "user_role": user.role
            }
        ))
        
        METRIC_PERMISSION_DENIED.labels(resource=resource, action=action).inc()
        
        # Alert on suspicious patterns
        recent_denials = await audit_repo.count_recent(
            user_id=user.id, action="permission.denied", minutes=5
        )
        if recent_denials >= 20:
            logger.warning(f"Suspicious access pattern for user {user.id}: "
                          f"{recent_denials} denials in 5 minutes")
            METRIC_SUSPICIOUS_ACCESS.labels(user_id=str(user.id)).inc()
```

**3.2 Integrate rate limiting**:
```python
class RateLimitedPermission:
    """Rate-limit permission checks to prevent abuse."""
    
    def __init__(self, redis: Redis):
        self.redis = redis
    
    async def check_rate_limit(self, user_id: UUID, action: str) -> bool:
        """Check if user is rate-limited for this action."""
        key = f"ratelimit:{user_id}:{action}"
        
        # 100 writes per minute, 1000 reads per minute
        limits = {"write": 100, "read": 1000, "admin": 20}
        limit = limits.get(action, 100)
        
        current = await self.redis.incr(key)
        if current == 1:
            await self.redis.expire(key, 60)  # 1 minute window
        
        return current <= limit
```

### Phase 4: Configurable Policies (Days 8-10)

**4.1 Store policies in DB** with admin CRUD API:
```python
class PermissionPolicy(Base):
    """Storable permission policies for dynamic RBAC."""
    __tablename__ = "permission_policies"
    
    id: UUID
    organization_id: UUID
    name: str
    description: str
    policy_json: dict = Field(sa_column=Column(JSON))  # Full policy definition
    active: bool = True
    priority: int = 0  # Higher = evaluated first
    created_at: datetime
    updated_at: datetime

class PolicyEngine:
    """Evaluate stored permission policies."""
    
    async def evaluate(self, user: User, resource: str, action: str,
                        org_id: UUID, context: dict = None) -> bool:
        """Evaluate all active policies for this request."""
        
        policies = await policy_repo.get_active_for_org(org_id)
        policies.sort(key=lambda p: p.priority, reverse=True)
        
        for policy in policies:
            result = self._evaluate_policy(policy.policy_json, user, resource, action, context)
            if result is not None:  # Policy matched
                return result
        
        # No policy matched → deny
        return False
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Permission cache** | 99% fewer permission recomputations | Redis cache with 5min TTL |
| **Cache invalidation on role change** | 100% cache accuracy | Pattern-based deletion on role updates |
| **DB-stored policies** | No code deploy for permission changes | Admin API for dynamic policy management |
| **Rate limiting** | Prevents abuse costs | 100 writes/min, 1000 reads/min |

---

## Verification Criteria

- [ ] Permission check cached in Redis with 5min TTL — < 1ms on hot path
- [ ] Cache invalidated on user role change via pattern-based deletion
- [ ] Resource-level permissions model (`ResourcePermission`) with DB table + checker
- [ ] ABAC conditions: `is_owner`, `is_team_member`, `in_same_org`
- [ ] All denied access attempts logged to audit trail with user, resource, action, timestamp
- [ ] Suspicious access pattern detection: >20 denials in 5min → alert
- [ ] Rate limiting per action type: 100 writes/min, 1000 reads/min
- [ ] Permission policies stored in DB with admin CRUD API
- [ ] Prometheus metrics: `synapse_permission_denied_total`, `synapse_suspicious_access_total`
- [ ] Policy engine evaluates stored policies in priority order with fallback to deny
