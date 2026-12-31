import base64
import ipaddress
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db_session
from app.models.learning_source import LearningSource
from app.schemas.source import (
    PolicyDecisionCreate,
    PolicyDecisionRead,
    SourceCreate,
    SourceCreateResponse,
    SourceRead,
)
from app.services.source_registry_service import (
    create_policy_decision,
    register_source,
)

router = APIRouter(tags=["learning-sources"])


def encode_source_cursor(created_at: datetime, source_id: UUID) -> str:
    raw = f"{created_at.isoformat()}|{source_id}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_source_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(padded).decode("utf-8")
        timestamp, source_id = raw.split("|", 1)
        return datetime.fromisoformat(timestamp), UUID(source_id)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(
            status_code=422, detail="Invalid source pagination cursor."
        ) from exc


def require_local_reads(request: Request) -> None:
    settings = get_settings()
    client_host = request.client.host if request.client else ""
    try:
        is_loopback = ipaddress.ip_address(client_host).is_loopback
    except ValueError:
        is_loopback = False
    if settings.environment.lower() != "development" or not is_loopback:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Source registry reads are restricted to local development "
                "until authenticated access is implemented."
            ),
        )


def require_local_mutations(request: Request) -> str:
    settings = get_settings()
    mutations_enabled = settings.source_registry_mutations_enabled
    client_host = request.client.host if request.client else ""
    try:
        is_loopback = ipaddress.ip_address(client_host).is_loopback
    except ValueError:
        is_loopback = False
    if (
        settings.environment.lower() != "development"
        or not mutations_enabled
        or not is_loopback
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Source registry mutations are disabled outside explicitly "
                "enabled local development."
            ),
        )
    return settings.source_registry_actor_id


@router.post("/sources", response_model=SourceCreateResponse, status_code=201)
def create_source(
    payload: SourceCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
    correlation_id: str | None = Header(default=None, alias="X-Correlation-ID"),
):
    actor_id = require_local_mutations(request)
    try:
        source, created = register_source(
            db, payload, actor_id=actor_id, correlation_id=correlation_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return SourceCreateResponse(
        source_id=source.id,
        canonical_uri=source.canonical_uri,
        status=source.source_status,
        created=created,
        created_at=source.created_at,
    )


@router.get("/sources")
def list_sources(
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
    limit: int = 50,
    cursor: str | None = None,
    source_type: str | None = None,
    source_status: str | None = None,
):
    require_local_reads(request)
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100.")

    query = select(LearningSource)
    if source_type:
        query = query.where(LearningSource.source_type == source_type)
    if source_status:
        query = query.where(LearningSource.source_status == source_status)
    if cursor:
        cursor_time, cursor_id = decode_source_cursor(cursor)
        query = query.where(
            or_(
                LearningSource.created_at < cursor_time,
                and_(
                    LearningSource.created_at == cursor_time,
                    LearningSource.id < cursor_id,
                ),
            )
        )

    rows = db.execute(
        query.order_by(LearningSource.created_at.desc(), LearningSource.id.desc())
        .limit(limit + 1)
    ).scalars().all()
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_source_cursor(items[-1].created_at, items[-1].id)
        if has_more and items else None
    )
    return {
        "items": [
            SourceRead.model_validate(item).model_dump(mode="json")
            for item in items
        ],
        "next_cursor": next_cursor,
        "limit": limit,
    }


@router.get("/sources/{source_id}", response_model=SourceRead)
def read_source(
    source_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
):
    require_local_reads(request)
    source = db.get(LearningSource, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found.")
    return source


@router.get(
    "/sources/{source_id}/policy-decisions",
    response_model=list[PolicyDecisionRead],
)
def read_policy_history(
    source_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
):
    require_local_reads(request)
    from app.models.learning_source import SourcePolicyDecision

    if db.get(LearningSource, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found.")
    return db.execute(
        select(SourcePolicyDecision)
        .where(SourcePolicyDecision.source_id == source_id)
        .order_by(SourcePolicyDecision.policy_version.asc())
    ).scalars().all()


@router.post(
    "/sources/{source_id}/policy-decisions",
    response_model=PolicyDecisionRead,
    status_code=201,
)
def add_policy_decision(
    source_id: UUID,
    payload: PolicyDecisionCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
    correlation_id: str | None = Header(default=None, alias="X-Correlation-ID"),
):
    actor_id = require_local_mutations(request)
    try:
        return create_policy_decision(
            db, source_id, payload, actor_id=actor_id, correlation_id=correlation_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
