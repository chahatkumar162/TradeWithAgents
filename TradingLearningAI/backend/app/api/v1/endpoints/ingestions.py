import ipaddress
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db_session
from app.models.content_artifact import ContentArtifact, ContentSegment
from app.models.learning_source import SourcePolicyDecision
from app.schemas.ingestion import (
    IngestionAccepted,
    IngestionAttemptRead,
    IngestionCreate,
    IngestionRead,
)
from app.services.ingestion_job_service import (
    IngestionError,
    cancel_job,
    create_ingestion_job,
    get_job,
    list_attempts,
)
from app.services.source_registry_service import policy_allows_operation
from app.services.transcript_fixture_service import (
    TranscriptFixtureError,
    remove_artifact_file,
    resolve_artifact_path,
)

router = APIRouter(tags=["ingestions"])


def _require_local_mutations(request: Request) -> str:
    settings = get_settings()
    host = request.client.host if request.client else ""
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if (
        settings.environment.lower() != "development"
        or not settings.source_registry_mutations_enabled
        or not loopback
    ):
        raise HTTPException(
            status_code=403,
            detail=(
            "Ingestion mutations are enabled only in explicitly "
            "enabled local development."
        ),
        )
    return settings.source_registry_actor_id


def _require_local_reads(request: Request) -> None:
    settings = get_settings()
    host = request.client.host if request.client else ""
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if settings.environment.lower() != "development" or not loopback:
        raise HTTPException(
            status_code=403,
            detail=(
                "Ingestion reads are restricted to local development until "
                "authenticated access is implemented."
            ),
        )


def _read_model(db: Session, job) -> IngestionRead:
    attempts = list_attempts(db, job.id)
    return IngestionRead(
        **{
            key: getattr(job, key)
            for key in (
                "id",
                "source_id",
                "job_type",
                "adapter_name",
                "adapter_version",
                "policy_decision_id",
                "policy_version",
                "status",
                "attempt_count",
                "max_attempts",
                "next_retry_at",
                "requested_at",
                "started_at",
                "completed_at",
                "updated_at",
                "error_code",
                "error_summary",
                "correlation_id",
                "result_summary",
            )
        },
        attempts=[IngestionAttemptRead.model_validate(item) for item in attempts],
    )


@router.post(
    "/sources/{source_id}/ingestions",
    response_model=IngestionAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def enqueue_ingestion(
    source_id: UUID,
    payload: IngestionCreate,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db_session)],
    idempotency_key: str = Header(
        alias="Idempotency-Key", min_length=8, max_length=200
    ),
    correlation_id: str | None = Header(default=None, alias="X-Correlation-ID"),
):
    actor = _require_local_mutations(request)
    try:
        job, replayed = create_ingestion_job(
            db,
            source_id,
            payload,
            idempotency_key=idempotency_key,
            actor_id=actor,
            correlation_id=correlation_id,
        )
    except IngestionError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    response.status_code = status.HTTP_200_OK if replayed else status.HTTP_202_ACCEPTED
    return IngestionAccepted(
        id=job.id,
        status=job.status,
        replayed=replayed,
        status_url=f"/api/v1/ingestions/{job.id}",
    )


@router.get("/ingestions/{job_id}", response_model=IngestionRead)
def read_ingestion(
    job_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
):
    _require_local_reads(request)
    job = get_job(db, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Ingestion job not found.")
    return _read_model(db, job)


@router.get("/artifacts/{artifact_id}")
def read_content_artifact(
    artifact_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
):
    _require_local_reads(request)
    artifact = db.get(ContentArtifact, artifact_id)
    if artifact is None or artifact.retention_status != "ACTIVE":
        raise HTTPException(status_code=404, detail="Content artifact not found.")
    policy = db.execute(
        select(SourcePolicyDecision)
        .where(SourcePolicyDecision.source_id == artifact.source_id)
        .order_by(SourcePolicyDecision.policy_version.desc())
        .limit(1)
    ).scalar_one_or_none()
    if (
        policy is None
        or policy.id != artifact.policy_decision_id
        or not policy_allows_operation(
            policy, "store_full_text", adapter_capabilities={"store_full_text"}
        )
    ):
        raise HTTPException(
            status_code=403, detail="Current policy does not permit full-text access."
        )
    try:
        path = resolve_artifact_path(artifact.storage_uri)
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TranscriptFixtureError) as exc:
        raise HTTPException(status_code=410, detail="Artifact file is unavailable.") from exc
    return {
        "id": str(artifact.id),
        "source_id": str(artifact.source_id),
        "artifact_type": artifact.artifact_type,
        "sha256": artifact.sha256,
        "byte_size": artifact.byte_size,
        "language": artifact.language,
        "validation_status": artifact.validation_status,
        "retention_status": artifact.retention_status,
        "created_at": artifact.created_at,
        "transcript": payload,
    }


@router.get("/artifacts/{artifact_id}/segments")
def read_content_artifact_segments(
    artifact_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
):
    _require_local_reads(request)
    artifact = db.get(ContentArtifact, artifact_id)
    if artifact is None or artifact.retention_status != "ACTIVE":
        raise HTTPException(status_code=404, detail="Content artifact not found.")
    policy = db.execute(
        select(SourcePolicyDecision)
        .where(SourcePolicyDecision.source_id == artifact.source_id)
        .order_by(SourcePolicyDecision.policy_version.desc())
        .limit(1)
    ).scalar_one_or_none()
    if (
        policy is None
        or policy.id != artifact.policy_decision_id
        or not policy_allows_operation(
            policy, "store_full_text", adapter_capabilities={"store_full_text"}
        )
    ):
        raise HTTPException(
            status_code=403, detail="Current policy does not permit artifact access."
        )
    segments = db.execute(
        select(ContentSegment)
        .where(ContentSegment.artifact_id == artifact_id)
        .order_by(ContentSegment.segment_index)
    ).scalars().all()
    return {
        "artifact_id": str(artifact_id),
        "segments": [
            {
                "segment_index": item.segment_index,
                "start_ms": item.start_ms,
                "end_ms": item.end_ms,
                "text_excerpt": item.text_excerpt if policy.store_excerpt else None,
                "language": item.language,
            }
            for item in segments
        ],
    }


@router.delete("/artifacts/{artifact_id}")
def delete_content_artifact(
    artifact_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
):
    _require_local_mutations(request)
    artifact = db.execute(
        select(ContentArtifact)
        .where(ContentArtifact.id == artifact_id)
        .with_for_update()
    ).scalar_one_or_none()
    if artifact is None:
        raise HTTPException(status_code=404, detail="Content artifact not found.")
    if artifact.retention_status == "DELETED":
        return {"id": str(artifact.id), "retention_status": "DELETED"}
    artifact.retention_status = "DELETE_PENDING"
    storage_uri = artifact.storage_uri
    db.commit()
    try:
        removed = remove_artifact_file(storage_uri)
    except (OSError, TranscriptFixtureError) as exc:
        raise HTTPException(
            status_code=409, detail="Artifact deletion is pending; retry later."
        ) from exc
    if not removed:
        raise HTTPException(
            status_code=409, detail="Artifact deletion is pending; retry later."
        )
    artifact = db.execute(
        select(ContentArtifact)
        .where(ContentArtifact.id == artifact_id)
        .with_for_update()
    ).scalar_one()
    artifact.retention_status = "DELETED"
    db.commit()
    return {"id": str(artifact.id), "retention_status": "DELETED"}


@router.post("/ingestions/{job_id}/cancel", response_model=IngestionRead)
def request_ingestion_cancel(
    job_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
    correlation_id: str | None = Header(default=None, alias="X-Correlation-ID"),
):
    actor = _require_local_mutations(request)
    job = cancel_job(db, job_id, actor_id=actor, correlation_id=correlation_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Ingestion job not found.")
    return _read_model(db, job)
