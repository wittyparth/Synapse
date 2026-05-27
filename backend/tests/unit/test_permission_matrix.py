import pytest
from uuid import uuid4
from fastapi import HTTPException
from unittest.mock import AsyncMock, MagicMock
from app.core.permissions import has_permission, require_permission, get_user_org_role

@pytest.mark.parametrize(
    "role, resource, action, expected",
    [
        # Viewer tests
        ("viewer", "analytics", "read", False),
        ("viewer", "decision", "read", True),
        ("viewer", "decision", "create", False),
        ("viewer", "conflict", "read", True),
        ("viewer", "conflict", "resolve", False),
        ("viewer", "connector", "read", True),
        ("viewer", "onboarding", "read", False),
        
        # Member tests
        ("member", "decision", "create", True),
        ("member", "decision", "update", True),
        ("member", "decision", "delete", False),
        ("member", "onboarding", "generate", True),
        ("member", "connector", "read", True),
        ("member", "connector", "create", False),
        
        # Admin tests
        ("admin", "connector", "create", True),
        ("admin", "connector", "delete", True),
        ("admin", "conflict", "resolve", True),
        ("admin", "conflict", "approve", True),
        ("admin", "organization", "delete", False),
        
        # Owner tests
        ("owner", "organization", "delete", True),
        ("owner", "organization", "archive", True),
        ("owner", "eval", "create", True),
    ]
)
def test_has_permission(role, resource, action, expected):
    assert has_permission(role, resource, action) == expected

@pytest.mark.asyncio
async def test_require_permission_success(mocker):
    # Mock database session
    db = AsyncMock()
    user_id = uuid4()
    org_id = uuid4()
    
    # Mock get_user_org_role to return "member"
    mocker.patch("app.core.permissions.get_user_org_role", return_value="member")
    
    # "member" can create decision
    await require_permission(db, user_id, org_id, "decision", "create")
    # Should not raise any exception

@pytest.mark.asyncio
async def test_require_permission_forbidden(mocker):
    db = AsyncMock()
    user_id = uuid4()
    org_id = uuid4()
    
    # Mock get_user_org_role to return "viewer"
    mocker.patch("app.core.permissions.get_user_org_role", return_value="viewer")
    
    # "viewer" cannot create decision
    with pytest.raises(HTTPException) as exc_info:
        await require_permission(db, user_id, org_id, "decision", "create")
    assert exc_info.value.status_code == 403
    assert "does not have permission" in exc_info.value.detail

@pytest.mark.asyncio
async def test_require_permission_not_member(mocker):
    db = AsyncMock()
    user_id = uuid4()
    org_id = uuid4()
    
    # Mock get_user_org_role to return None
    mocker.patch("app.core.permissions.get_user_org_role", return_value=None)
    
    with pytest.raises(HTTPException) as exc_info:
        await require_permission(db, user_id, org_id, "decision", "read")
    assert exc_info.value.status_code == 403
    assert "not a member" in exc_info.value.detail
