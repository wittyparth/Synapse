"""Decision memory API endpoints.

POST   /decisions                     Create decision (manual)
GET    /decisions                     List decisions
GET    /decisions/{id}                Get decision with options + outcomes
PATCH  /decisions/{id}                Update decision
POST   /decisions/{id}/options        Add option
GET    /decisions/{id}/options        List options
POST   /decisions/{id}/outcomes       Log outcome
GET    /decisions/{id}/outcomes       List outcomes
GET    /decisions/search              Search decisions
GET    /decisions/timeline            Decision timeline
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession, OrgID
from app.core.exceptions import AuthorizationError
from app.schemas.decision import (
    DecisionCreate,
    DecisionOptionCreate,
    DecisionOutcomeCreate,
    DecisionUpdate,
)
from app.services.decision import DecisionService

router = APIRouter()


async def _validate_org_access(db: DBSession, user: CurrentUser, organization_id: UUID) -> None:
    """Ensure the current user belongs to the target organization."""
    from app.db.models.organization import OrganizationMember

    result = await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.organization_id == organization_id,
        )
    )
    if result.scalar_one_or_none() is None:
        raise AuthorizationError(
            message="User does not belong to this organization",
        )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_decision(
    db: DBSession,
    user: CurrentUser,
    data: DecisionCreate,
    organization_id: OrgID = None,
) -> Any:
    """Create a new decision (manual entry)."""
    await _validate_org_access(db, user, organization_id)
    service = DecisionService(db)
    create_data = data.model_copy(update={"organization_id": organization_id})
    decision = await service.create(create_data, user_id=user.id)
    return {
        "id": str(decision.id),
        "title": decision.title,
        "status": decision.status,
        "decision_type": decision.decision_type,
        "organization_id": str(decision.organization_id),
    }


@router.get("")
async def list_decisions(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    status: str | None = Query(None),
    decision_type: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> Any:
    """List decisions with optional filters."""
    await _validate_org_access(db, user, organization_id)
    service = DecisionService(db)
    decisions = await service.list(
        organization_id,
        status=status,
        decision_type=decision_type,
        skip=skip,
        limit=limit,
    )
    return decisions


@router.get("/{decision_id}")
async def get_decision(
    db: DBSession,
    user: CurrentUser,
    decision_id: UUID,
    organization_id: OrgID = None,
) -> Any:
    """Get a decision with its options and outcomes."""
    await _validate_org_access(db, user, organization_id)
    service = DecisionService(db)
    decision = await service.get(decision_id)
    options = await service.get_options(decision_id)
    outcomes = await service.get_outcomes(decision_id)
    return {
        "id": str(decision.id),
        "organization_id": str(decision.organization_id),
        "title": decision.title,
        "description": decision.description,
        "context": decision.context,
        "decision_type": decision.decision_type,
        "status": decision.status,
        "decided_by_user_id": str(decision.decided_by_user_id)
        if decision.decided_by_user_id
        else None,
        "stakeholders": decision.stakeholders,
        "decided_at": decision.decided_at.isoformat() if decision.decided_at else None,
        "effective_at": decision.effective_at.isoformat() if decision.effective_at else None,
        "tags": decision.tags,
        "extraction_confidence": decision.extraction_confidence,
        "options": [
            {
                "id": str(o.id),
                "title": o.title,
                "description": o.description,
                "pros": o.pros,
                "cons": o.cons,
                "is_chosen": o.is_chosen,
                "rank": o.rank,
            }
            for o in options
        ],
        "outcomes": [
            {
                "id": str(o.id),
                "rating": o.rating,
                "summary": o.summary,
                "evidence": o.evidence,
                "documented_at": o.documented_at.isoformat() if o.documented_at else None,
            }
            for o in outcomes
        ],
    }


@router.patch("/{decision_id}")
async def update_decision(
    db: DBSession,
    user: CurrentUser,
    decision_id: UUID,
    data: DecisionUpdate,
) -> Any:
    """Update a decision's metadata or status."""
    # Fetch first to verify org access
    service = DecisionService(db)
    decision = await service.get(decision_id)
    await _validate_org_access(db, user, decision.organization_id)
    updated = await service.update(decision_id, data)
    return {"id": str(updated.id), "status": "updated"}


@router.post("/{decision_id}/options", status_code=status.HTTP_201_CREATED)
async def add_decision_option(
    db: DBSession,
    user: CurrentUser,
    decision_id: UUID,
    data: DecisionOptionCreate,
) -> Any:
    """Add an option to a decision."""
    service = DecisionService(db)
    decision = await service.get(decision_id)
    await _validate_org_access(db, user, decision.organization_id)
    updated = await service.add_option(decision_id, data)
    return {"id": str(updated.id), "status": "option_added"}


@router.get("/{decision_id}/options")
async def list_decision_options(
    db: DBSession,
    user: CurrentUser,
    decision_id: UUID,
) -> Any:
    """List options for a decision."""
    service = DecisionService(db)
    decision = await service.get(decision_id)
    await _validate_org_access(db, user, decision.organization_id)
    options = await service.get_options(decision_id)
    return {
        "items": [
            {
                "id": str(o.id),
                "title": o.title,
                "description": o.description,
                "pros": o.pros,
                "cons": o.cons,
                "is_chosen": o.is_chosen,
                "rank": o.rank,
            }
            for o in options
        ]
    }


@router.post("/{decision_id}/outcomes", status_code=status.HTTP_201_CREATED)
async def add_decision_outcome(
    db: DBSession,
    user: CurrentUser,
    decision_id: UUID,
    data: DecisionOutcomeCreate,
) -> Any:
    """Log an outcome for a decision."""
    service = DecisionService(db)
    decision = await service.get(decision_id)
    await _validate_org_access(db, user, decision.organization_id)
    updated = await service.add_outcome(decision_id, data, user_id=user.id)
    return {"id": str(updated.id), "status": "outcome_logged"}


@router.get("/{decision_id}/outcomes")
async def list_decision_outcomes(
    db: DBSession,
    user: CurrentUser,
    decision_id: UUID,
) -> Any:
    """List outcomes for a decision."""
    service = DecisionService(db)
    decision = await service.get(decision_id)
    await _validate_org_access(db, user, decision.organization_id)
    outcomes = await service.get_outcomes(decision_id)
    return {
        "items": [
            {
                "id": str(o.id),
                "rating": o.rating,
                "summary": o.summary,
                "evidence": o.evidence,
                "documented_at": o.documented_at.isoformat() if o.documented_at else None,
            }
            for o in outcomes
        ]
    }


@router.get("/search")
async def search_decisions(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    q: str | None = Query(None),
    entity_id: UUID | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> Any:
    """Search decisions by text, entity, or date range."""
    await _validate_org_access(db, user, organization_id)
    service = DecisionService(db)
    from datetime import date

    parsed_from = date.fromisoformat(date_from) if date_from else None
    parsed_to = date.fromisoformat(date_to) if date_to else None
    decisions, total = await service.search(
        organization_id,
        query=q,
        entity_id=entity_id,
        date_from=parsed_from,
        date_to=parsed_to,
        skip=skip,
        limit=limit,
    )
    return {
        "items": [
            {
                "id": str(d.id),
                "title": d.title,
                "decision_type": d.decision_type,
                "status": d.status,
                "decided_at": d.decided_at.isoformat() if d.decided_at else None,
            }
            for d in decisions
        ],
        "total": total,
    }


@router.get("/timeline")
async def decision_timeline(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
) -> Any:
    """Get chronological decision timeline."""
    await _validate_org_access(db, user, organization_id)
    service = DecisionService(db)
    from datetime import date

    parsed_from = date.fromisoformat(date_from) if date_from else None
    parsed_to = date.fromisoformat(date_to) if date_to else None
    timeline = await service.timeline(organization_id, date_from=parsed_from, date_to=parsed_to)
    return {"items": timeline}
