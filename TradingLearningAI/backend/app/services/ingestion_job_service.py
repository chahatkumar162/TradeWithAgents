import hashlib
import json
import random
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.content_artifact import ContentArtifact, ContentSegment
from app.models.ingestion_job import IngestionJob, IngestionJobAttempt
from app.models.learning_source import LearningSource, SourcePolicyDecision
from app.services.source_registry_service import policy_allows_operation, record_audit
from app.services.transcript_fixture_service import (
    TranscriptFixtureError,
    resolve_fixture_path,
)

JOB_OPERATIONS = {
    "METADATA_ONLY": "fetch_metadata",
    "CONTENT_IMPORT": "download_content",
    "TRANSCRIPT_IMPORT": "transcribe",
    "DOCUMENT_PARSE": "download_content",
}
CONTENT_JOB_TYPES = frozenset(
    {"CONTENT_IMPORT", "TRANSCRIPT_IMPORT", "DOCUMENT_PARSE"}
)
# Capabilities are server-owned; API callers cannot declare or extend them.
ADAPTER_REGISTRY: dict[tuple[str, str], frozenset[str]] = {
    ("metadata_noop", "1"): frozenset({"fetch_metadata"}),
    ("transcript_fixture", "1"): frozenset(
        {"transcribe", "store_full_text", "store_excerpt"}
    ),
}


def _policy_allows_job(policy, job_type: str, capabilities: set[str]) -> bool:
    operation = JOB_OPERATIONS[job_type]
    if not policy_allows_operation(
        policy, operation, adapter_capabilities=capabilities
    ):
        return False
    if job_type == "TRANSCRIPT_IMPORT":
        return policy_allows_operation(
            policy, "store_full_text", adapter_capabilities=capabilities
        )
    return True


def _validate_transcript_request(payload) -> None:
    if payload.job_type != "TRANSCRIPT_IMPORT":
        return
    if (payload.adapter_name, payload.adapter_version) != ("transcript_fixture", "1"):
        raise IngestionError(
            "ADAPTER_UNAVAILABLE",
            "TRANSCRIPT_IMPORT requires the transcript_fixture adapter version 1.",
            409,
        )
    if set(payload.options) != {"fixture_path"} or not isinstance(
        payload.options.get("fixture_path"), str
    ):
        raise IngestionError(
            "INVALID_FIXTURE_OPTIONS",
            "Transcript fixture options must contain only a relative fixture_path.",
            422,
        )
    try:
        resolve_fixture_path(payload.options["fixture_path"])
    except (TranscriptFixtureError, OSError, ValueError) as exc:
        raise IngestionError("INVALID_FIXTURE_PATH", str(exc), 422) from exc
VALID_ATTEMPT_OUTCOMES = {"SUCCEEDED", "FAILED", "UNAVAILABLE"}


class IngestionError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def _fingerprint(
    payload: dict,
    source_id: UUID,
    policy_decision_id: UUID,
    policy_version: int,
) -> str:
    canonical = {
        "schema": 1,
        "source_id": str(source_id),
        "job_type": payload["job_type"],
        "adapter_name": payload["adapter_name"],
        "adapter_version": payload["adapter_version"],
        "policy_decision_id": str(policy_decision_id),
        "policy_version": policy_version,
        "options": payload["options"],
    }
    encoded = json.dumps(
        canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _read_existing(
    session: Session,
    scope: str,
    key_hash: str,
    payload: dict,
    source_id: UUID,
):
    existing = session.execute(
        select(IngestionJob).where(
            IngestionJob.idempotency_scope == scope,
            IngestionJob.idempotency_key_hash == key_hash,
        )
    ).scalar_one_or_none()
    if existing is None:
        return None
    request_fingerprint = _fingerprint(
        payload,
        source_id,
        existing.policy_decision_id,
        existing.policy_version,
    )
    if existing.request_fingerprint != request_fingerprint:
        raise IngestionError(
            "IDEMPOTENCY_KEY_REUSED",
            "Idempotency-Key was already used for a different request.",
            409,
        )
    return existing


def create_ingestion_job(
    session: Session,
    source_id: UUID,
    payload,
    *,
    idempotency_key: str,
    actor_id: str,
    correlation_id: str | None,
) -> tuple[IngestionJob, bool]:
    source = session.get(LearningSource, source_id)
    if source is None:
        raise IngestionError("SOURCE_NOT_FOUND", "Source not found.", 404)

    scope = get_settings().source_registry_actor_id
    key_hash = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
    body = payload.model_dump(mode="json")

    # Idempotency identifies the original request, not the current policy.
    # Replays return the original job; worker claim/finalization still recheck
    # current rights before any operation can be accepted or published.
    existing = _read_existing(session, scope, key_hash, body, source_id)
    if existing is not None:
        return existing, True

    policy = session.execute(
        select(SourcePolicyDecision)
        .where(SourcePolicyDecision.source_id == source_id)
        .order_by(SourcePolicyDecision.policy_version.desc())
        .limit(1)
    ).scalar_one_or_none()
    if policy is None:
        raise IngestionError(
            "RIGHTS_NOT_APPROVED", "No source policy decision exists.", 403
        )

    _validate_transcript_request(payload)
    adapter_key = (payload.adapter_name, payload.adapter_version)
    capabilities = set(ADAPTER_REGISTRY.get(adapter_key, frozenset()))
    if payload.job_type in {"CONTENT_IMPORT", "DOCUMENT_PARSE"}:
        raise IngestionError(
            "ADAPTER_UNAVAILABLE",
            "This content adapter is not implemented in the current P1-C slice.",
            409,
        )
    if not capabilities or not _policy_allows_job(
        policy, payload.job_type, capabilities
    ):
        raise IngestionError(
            "RIGHTS_OR_CAPABILITY_DENIED",
            (
                "Current source policy or registered adapter does not "
                "permit this operation."
            ),
            403,
        )

    fingerprint = _fingerprint(
        body, source_id, policy.id, policy.policy_version
    )
    job = IngestionJob(
        source_id=source_id,
        job_type=payload.job_type,
        adapter_name=payload.adapter_name,
        adapter_version=payload.adapter_version,
        policy_decision_id=policy.id,
        policy_version=policy.policy_version,
        status="QUEUED",
        idempotency_scope=scope,
        idempotency_key_hash=key_hash,
        request_fingerprint=fingerprint,
        max_attempts=3,
        correlation_id=correlation_id,
        request_options=payload.options,
    )
    session.add(job)
    try:
        session.flush()
        record_audit(
            session,
            actor_id=actor_id,
            action="INGESTION_REQUESTED",
            object_type="INGESTION_JOB",
            object_id=str(job.id),
            correlation_id=correlation_id,
            policy_decision_id=policy.id,
            policy_version=policy.policy_version,
            metadata={"job_type": job.job_type, "adapter": job.adapter_name},
        )
        session.commit()
        session.refresh(job)
        return job, False
    except IntegrityError:
        session.rollback()
        # Another request may have won the unique-key race. Compare against
        # that job's stored policy snapshot, not the policy read by this call.
        existing = _read_existing(session, scope, key_hash, body, source_id)
        if existing is not None:
            return existing, True
        raise


def get_job(session: Session, job_id: UUID) -> IngestionJob | None:
    return session.get(IngestionJob, job_id)


def list_attempts(session: Session, job_id: UUID) -> list[IngestionJobAttempt]:
    return (
        session.execute(
            select(IngestionJobAttempt)
            .where(IngestionJobAttempt.job_id == job_id)
            .order_by(IngestionJobAttempt.attempt_number.asc())
        )
        .scalars()
        .all()
    )


def cancel_job(
    session: Session, job_id: UUID, *, actor_id: str, correlation_id: str | None
) -> IngestionJob | None:
    job = session.execute(
        select(IngestionJob).where(IngestionJob.id == job_id).with_for_update()
    ).scalar_one_or_none()
    if job is None:
        return None
    if job.status in {
        "COMPLETED",
        "PARTIAL",
        "FAILED",
        "CANCELLED",
        "BLOCKED_RIGHTS",
        "UNAVAILABLE",
    }:
        return job
    if job.status == "QUEUED":
        job.status = "CANCELLED"
        job.completed_at = datetime.now(UTC)
        action = "INGESTION_CANCELLED"
    else:
        job.cancel_requested_at = job.cancel_requested_at or datetime.now(UTC)
        action = "INGESTION_CANCEL_REQUESTED"
    record_audit(
        session,
        actor_id=actor_id,
        action=action,
        object_type="INGESTION_JOB",
        object_id=str(job.id),
        correlation_id=correlation_id,
        policy_decision_id=job.policy_decision_id,
        policy_version=job.policy_version,
    )
    session.commit()
    session.refresh(job)
    return job


def claim_one(session: Session, worker_id: str, lease_seconds: int = 60):
    now = datetime.now(UTC)
    job = session.execute(
        select(IngestionJob)
        .where(
            IngestionJob.status == "QUEUED",
            (
                IngestionJob.next_retry_at.is_(None)
                | (IngestionJob.next_retry_at <= func_now())
            ),
        )
        .order_by(IngestionJob.requested_at, IngestionJob.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    ).scalar_one_or_none()
    if job is None:
        return None
    policy = session.get(SourcePolicyDecision, job.policy_decision_id)
    current = session.execute(
        select(SourcePolicyDecision)
        .where(SourcePolicyDecision.source_id == job.source_id)
        .order_by(SourcePolicyDecision.policy_version.desc())
        .limit(1)
    ).scalar_one_or_none()
    capabilities = set(
        ADAPTER_REGISTRY.get((job.adapter_name, job.adapter_version), ())
    )
    if (
        current is None
        or current.id != job.policy_decision_id
        or not _policy_allows_job(policy, job.job_type, capabilities)
    ):
        job.status = "BLOCKED_RIGHTS"
        job.error_code = "RIGHTS_REVOKED_OR_CHANGED"
        job.error_summary = "Current source policy no longer permits this job."
        job.completed_at = now
        record_audit(
            session,
            actor_id=get_settings().source_registry_actor_id,
            action="INGESTION_BLOCKED_RIGHTS",
            object_type="INGESTION_JOB",
            object_id=str(job.id),
            correlation_id=job.correlation_id,
            policy_decision_id=job.policy_decision_id,
            policy_version=job.policy_version,
            metadata={"worker_id": worker_id, "execution_actor": "INGESTION_WORKER"},
        )
        session.commit()
        return None

    attempt_number = job.attempt_count + 1
    attempt = IngestionJobAttempt(
        job_id=job.id,
        attempt_number=attempt_number,
        worker_id=worker_id,
        status="RUNNING",
        heartbeat_at=now,
    )
    session.add(attempt)
    session.flush()
    job.attempt_count = attempt_number
    job.status = "RUNNING"
    job.locked_by = worker_id
    job.active_attempt_id = attempt.id
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=lease_seconds)
    job.started_at = job.started_at or now
    record_audit(
        session,
        actor_id=get_settings().source_registry_actor_id,
        action="INGESTION_ATTEMPT_STARTED",
        object_type="INGESTION_JOB",
        object_id=str(job.id),
        correlation_id=job.correlation_id,
        policy_decision_id=job.policy_decision_id,
        policy_version=job.policy_version,
        metadata={
            "attempt_number": attempt_number,
            "worker_id": worker_id,
            "execution_actor": "INGESTION_WORKER",
        },
    )
    session.commit()
    return job.id, attempt.id


def func_now():
    return text("now()")


def heartbeat(
    session: Session,
    job_id: UUID,
    attempt_id: UUID,
    worker_id: str,
    lease_seconds: int = 60,
) -> bool:
    now = datetime.now(UTC)
    job = session.execute(
        select(IngestionJob).where(IngestionJob.id == job_id).with_for_update()
    ).scalar_one_or_none()
    if (
        job is None
        or job.status != "RUNNING"
        or job.locked_by != worker_id
        or job.active_attempt_id != attempt_id
        or job.lease_expires_at is None
        or job.lease_expires_at <= now
    ):
        session.rollback()
        return False
    attempt = session.get(IngestionJobAttempt, attempt_id)
    if attempt is None or attempt.status != "RUNNING":
        session.rollback()
        return False
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=lease_seconds)
    attempt.heartbeat_at = now
    session.commit()
    return True


def finish_attempt(
    session: Session,
    job_id: UUID,
    attempt_id: UUID,
    worker_id: str,
    *,
    outcome: str,
    error_code: str | None = None,
    error_summary: str | None = None,
    retryable: bool = False,
    result_summary: dict | None = None,
    artifact_bundle: dict | None = None,
) -> bool:
    if outcome not in VALID_ATTEMPT_OUTCOMES:
        raise ValueError(f"Unsupported ingestion attempt outcome: {outcome}")
    now = datetime.now(UTC)
    job = session.execute(
        select(IngestionJob).where(IngestionJob.id == job_id).with_for_update()
    ).scalar_one_or_none()
    if (
        job is None
        or job.status != "RUNNING"
        or job.locked_by != worker_id
        or job.active_attempt_id != attempt_id
        or job.lease_expires_at is None
        or job.lease_expires_at <= now
    ):
        session.rollback()
        return False
    attempt = session.get(IngestionJobAttempt, attempt_id)
    if attempt is None or attempt.status != "RUNNING":
        session.rollback()
        return False

    if job.cancel_requested_at is not None:
        attempt.status = "CANCELLED"
        attempt.retryable = False
        job.status = "CANCELLED"
        action = "INGESTION_CANCELLED"
    else:
        # Serialize final publication against policy updates, which lock this
        # same source row before allocating a new policy version.
        session.execute(
            select(LearningSource)
            .where(LearningSource.id == job.source_id)
            .with_for_update()
        ).scalar_one()
        current_policy = session.execute(
            select(SourcePolicyDecision)
            .where(SourcePolicyDecision.source_id == job.source_id)
            .order_by(SourcePolicyDecision.policy_version.desc())
            .limit(1)
        ).scalar_one_or_none()
        capabilities = set(
            ADAPTER_REGISTRY.get((job.adapter_name, job.adapter_version), ())
        )
        policy_allowed = (
            current_policy is not None
            and current_policy.id == job.policy_decision_id
            and _policy_allows_job(current_policy, job.job_type, capabilities)
        )
        if not policy_allowed:
            attempt.status = "BLOCKED_RIGHTS"
            attempt.retryable = False
            attempt.retry_decision = "STOP"
            attempt.error_code = "RIGHTS_REVOKED_OR_CHANGED"
            attempt.error_summary = (
                "Source policy changed or no longer permits this operation."
            )
            job.status = "BLOCKED_RIGHTS"
            job.completed_at = now
            job.error_code = attempt.error_code
            job.error_summary = attempt.error_summary
            action = "INGESTION_BLOCKED_RIGHTS"
        elif outcome == "SUCCEEDED":
            if job.job_type == "TRANSCRIPT_IMPORT":
                if not artifact_bundle:
                    raise ValueError(
                        "Transcript import cannot complete without a persisted artifact bundle."
                    )
                artifact = ContentArtifact(
                    source_id=job.source_id,
                    ingestion_job_id=job.id,
                    ingestion_attempt_id=attempt.id,
                    artifact_type="TRANSCRIPT",
                    storage_mode="FILE",
                    storage_uri=artifact_bundle["storage_uri"],
                    sha256=artifact_bundle["sha256"],
                    mime_type="application/json",
                    byte_size=artifact_bundle["byte_size"],
                    language=artifact_bundle.get("language"),
                    parser_name="transcript_fixture",
                    parser_version="1",
                    validation_status="VALID",
                    retention_status="ACTIVE",
                    policy_decision_id=job.policy_decision_id,
                    policy_version=job.policy_version,
                    artifact_metadata=artifact_bundle.get("metadata", {}),
                )
                session.add(artifact)
                session.flush()
                segments = artifact_bundle["segments"]
                if not segments:
                    raise ValueError("Transcript artifact must contain segments.")
                session.add_all([
                    ContentSegment(
                        artifact_id=artifact.id,
                        segment_index=index,
                        start_ms=segment["start_ms"],
                        end_ms=segment["end_ms"],
                        text_excerpt=(
                            segment["text"]
                            if current_policy.store_excerpt
                            else None
                        ),
                        language=artifact_bundle.get("language"),
                        segment_metadata={},
                    )
                    for index, segment in enumerate(segments)
                ])
                job.result_summary = {
                    **(result_summary or {}),
                    "artifact_id": str(artifact.id),
                    "segment_count": len(segments),
                    "sha256": artifact.sha256,
                }
            else:
                job.result_summary = result_summary or {}
            attempt.status = "SUCCEEDED"
            job.status = "COMPLETED"
            action = "INGESTION_COMPLETED"
        elif outcome == "UNAVAILABLE":
            attempt.status = "NON_RETRYABLE_FAILURE"
            attempt.retryable = False
            attempt.error_code = error_code or "ADAPTER_NOT_IMPLEMENTED"
            attempt.error_summary = (
                error_summary or "No executable adapter is installed."
            )[:500]
            job.status = "UNAVAILABLE"
            job.completed_at = now
            job.error_code = attempt.error_code
            job.error_summary = attempt.error_summary
            action = "INGESTION_UNAVAILABLE"
        else:
            attempt.status = (
                "RETRYABLE_FAILURE" if retryable else "NON_RETRYABLE_FAILURE"
            )
            attempt.retryable = retryable
            attempt.error_code = error_code or "WORKER_FAILURE"
            attempt.error_summary = (error_summary or "Worker failed.")[:500]
            if retryable and job.attempt_count < job.max_attempts:
                delay = min(300, 2**job.attempt_count) + random.uniform(0, 1)
                job.status = "QUEUED"
                job.next_retry_at = now + timedelta(seconds=delay)
                action = "INGESTION_RETRY_SCHEDULED"
            else:
                job.status = "FAILED"
                job.completed_at = now
                job.error_code = attempt.error_code
                job.error_summary = attempt.error_summary
                action = "INGESTION_FAILED"
    attempt.finished_at = now
    attempt.retry_decision = "RETRY" if retryable and job.status == "QUEUED" else "STOP"
    job.locked_by = None
    job.active_attempt_id = None
    job.lease_expires_at = None
    job.heartbeat_at = None
    if job.status in {"COMPLETED", "CANCELLED", "FAILED", "UNAVAILABLE"}:
        job.completed_at = now
    record_audit(
        session,
        actor_id=get_settings().source_registry_actor_id,
        action=action,
        object_type="INGESTION_JOB",
        object_id=str(job.id),
        correlation_id=job.correlation_id,
        policy_decision_id=job.policy_decision_id,
        policy_version=job.policy_version,
        metadata={
            "attempt_id": str(attempt.id),
            "attempt_status": attempt.status,
            "worker_id": worker_id,
            "execution_actor": "INGESTION_WORKER",
        },
    )
    session.commit()
    return True


def recover_expired_leases(session: Session) -> int:
    recovered = 0
    jobs = (
        session.execute(
            select(IngestionJob)
            .where(
                IngestionJob.status == "RUNNING",
                IngestionJob.lease_expires_at <= func_now(),
            )
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    for job in jobs:
        attempt = (
            session.get(IngestionJobAttempt, job.active_attempt_id)
            if job.active_attempt_id
            else None
        )
        if job.cancel_requested_at is not None:
            if attempt is not None and attempt.status == "RUNNING":
                attempt.status = "CANCELLED"
                attempt.finished_at = datetime.now(UTC)
                attempt.error_code = None
                attempt.error_summary = (
                    "Cancellation acknowledged after worker lease expiry."
                )
                attempt.retryable = False
                attempt.retry_decision = "STOP"
            job.status = "CANCELLED"
            job.completed_at = datetime.now(UTC)
            action = "INGESTION_CANCELLED"
        else:
            if attempt is not None and attempt.status == "RUNNING":
                attempt.status = "ABANDONED"
                attempt.finished_at = datetime.now(UTC)
                attempt.error_code = "WORKER_LEASE_EXPIRED"
                attempt.error_summary = "Worker lease expired before completion."
                attempt.retryable = True
                attempt.retry_decision = "RETRY"
            if job.attempt_count < job.max_attempts:
                job.status = "QUEUED"
                job.next_retry_at = datetime.now(UTC) + timedelta(
                    seconds=min(300, 2**job.attempt_count) + random.uniform(0, 1)
                )
                action = "INGESTION_RETRY_SCHEDULED"
            else:
                job.status = "FAILED"
                job.completed_at = datetime.now(UTC)
                job.error_code = "WORKER_LEASE_EXPIRED"
                job.error_summary = "Worker lease expired; retry limit reached."
                action = "INGESTION_FAILED"
        job.locked_by = None
        job.active_attempt_id = None
        job.lease_expires_at = None
        job.heartbeat_at = None
        if action != "INGESTION_CANCELLED":
            record_audit(
                session,
                actor_id=get_settings().source_registry_actor_id,
                action="INGESTION_ATTEMPT_ABANDONED",
                object_type="INGESTION_JOB",
                object_id=str(job.id),
                correlation_id=job.correlation_id,
                policy_decision_id=job.policy_decision_id,
                policy_version=job.policy_version,
                metadata={
                    "attempt_id": str(attempt.id) if attempt else None,
                    "worker_id": attempt.worker_id if attempt else job.locked_by,
                    "execution_actor": "INGESTION_WORKER",
                },
            )
        record_audit(
            session,
            actor_id=get_settings().source_registry_actor_id,
            action=action,
            object_type="INGESTION_JOB",
            object_id=str(job.id),
            correlation_id=job.correlation_id,
            policy_decision_id=job.policy_decision_id,
            policy_version=job.policy_version,
            metadata={
                "attempt_id": str(attempt.id) if attempt else None,
                "worker_id": attempt.worker_id if attempt else job.locked_by,
                "execution_actor": "INGESTION_WORKER",
            },
        )
        recovered += 1
    session.commit()
    return recovered
