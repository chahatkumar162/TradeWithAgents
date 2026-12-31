import logging
import signal
import socket
import threading
import time
from uuid import UUID, uuid4

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.models.content_artifact import ContentArtifact
from app.models.ingestion_job import IngestionJob
from app.services.ingestion_job_service import (
    claim_one,
    finish_attempt,
    heartbeat,
    recover_expired_leases,
)
from app.services.transcript_fixture_service import (
    TranscriptFixtureError,
    load_transcript_fixture,
    remove_artifact_file,
    store_artifact_bytes,
)

logger = logging.getLogger("tlai.ingestion_worker")
_STOP = False


def _stop(*_args):
    global _STOP
    _STOP = True


def _heartbeat_loop(
    factory,
    job_id: UUID,
    attempt_id: UUID,
    worker_id: str,
    lease_seconds: int,
    heartbeat_seconds: int,
    stop_event: threading.Event,
    lease_lost: threading.Event,
) -> None:
    """Renew a lease and fail closed if it cannot be renewed before expiry."""
    lease_deadline = time.monotonic() + lease_seconds
    while True:
        remaining = lease_deadline - time.monotonic()
        if remaining <= 0:
            lease_lost.set()
            logger.error("Worker lease renewal deadline passed for job %s", job_id)
            return
        if stop_event.wait(min(heartbeat_seconds, remaining)):
            return
        try:
            with factory() as session:
                renewed = heartbeat(
                    session,
                    job_id,
                    attempt_id,
                    worker_id,
                    lease_seconds=lease_seconds,
                )
        except Exception:
            # Retry transient DB errors only while the last known lease remains
            # valid. Never let processing continue beyond that local deadline.
            logger.exception("Heartbeat failed for ingestion job %s", job_id)
            continue
        if not renewed:
            lease_lost.set()
            logger.warning("Worker lease lost for ingestion job %s", job_id)
            return
        lease_deadline = time.monotonic() + lease_seconds


def _process_claimed_job(factory, job_id, attempt_id, worker_id, settings) -> None:
    """Execute the registered adapter under a renewable lease and fenced finalizer."""
    stop_event = threading.Event()
    lease_lost = threading.Event()
    heartbeat_thread = threading.Thread(
        target=_heartbeat_loop,
        args=(
            factory, job_id, attempt_id, worker_id,
            settings.ingestion_lease_seconds,
            settings.ingestion_heartbeat_seconds,
            stop_event, lease_lost,
        ),
        name=f"ingestion-heartbeat-{str(job_id)[:8]}",
        daemon=True,
    )
    artifact_bundle = None
    storage_uri = None
    outcome = "FAILED"
    error_code = "WORKER_FAILURE"
    error_summary = "Worker failed while processing the ingestion job."
    retryable = True
    result_summary = {}
    heartbeat_thread.start()
    try:
        with factory() as session:
            job = session.get(IngestionJob, job_id)
            if job is None:
                return
            job_type = job.job_type
            adapter_name = job.adapter_name
            adapter_version = job.adapter_version
            options = dict(job.request_options or {})
        if (job_type, adapter_name, adapter_version) == (
            "TRANSCRIPT_IMPORT", "transcript_fixture", "1"
        ):
            fixture, raw, digest = load_transcript_fixture(options["fixture_path"])
            storage_uri, stored_digest = store_artifact_bytes(raw)
            if stored_digest != digest:
                raise TranscriptFixtureError("Stored artifact hash verification failed.")
            artifact_bundle = {
                "storage_uri": storage_uri,
                "sha256": digest,
                "byte_size": len(raw),
                "language": fixture.language,
                "segments": [segment.model_dump() for segment in fixture.segments],
                "metadata": {
                    "schema_version": fixture.schema_version,
                    "fixture_adapter": "transcript_fixture",
                },
            }
            outcome = "SUCCEEDED"
            error_code = None
            error_summary = None
            retryable = False
            result_summary = {"adapter": "transcript_fixture", "validation": "VALID"}
        elif job_type == "METADATA_ONLY" and adapter_name == "metadata_noop":
            outcome = "SUCCEEDED"
            error_code = None
            error_summary = None
            retryable = False
            result_summary = {"metadata_status": "NOOP_ADAPTER"}
        else:
            outcome = "UNAVAILABLE"
            error_code = "ADAPTER_NOT_IMPLEMENTED"
            error_summary = "No executable adapter is registered for this job."
            retryable = False
    except TranscriptFixtureError as exc:
        outcome = "FAILED"
        error_code = "INVALID_TRANSCRIPT_FIXTURE"
        error_summary = str(exc)[:500]
        retryable = False
    except (OSError, TimeoutError) as exc:
        logger.exception("Transient fixture processing error for job %s", job_id)
        outcome = "FAILED"
        error_code = "ARTIFACT_STORAGE_ERROR"
        error_summary = str(exc)[:500]
        retryable = True
    except Exception as exc:
        logger.exception("Unexpected ingestion processing error for job %s", job_id)
        outcome = "FAILED"
        error_code = "WORKER_FAILURE"
        error_summary = str(exc)[:500]
        retryable = True
    finally:
        stop_event.set()
        heartbeat_thread.join(timeout=settings.ingestion_heartbeat_seconds + 1)

    finalized = False
    try:
        if not lease_lost.is_set():
            with factory() as session:
                finalized = finish_attempt(
                    session,
                    job_id,
                    attempt_id,
                    worker_id,
                    outcome=outcome,
                    error_code=error_code,
                    error_summary=error_summary,
                    retryable=retryable,
                    result_summary=result_summary,
                    artifact_bundle=artifact_bundle,
                )
    except Exception:
        logger.exception("Could not finalize ingestion job %s", job_id)

    if storage_uri:
        try:
            with factory() as session:
                published = session.execute(
                    select(ContentArtifact.id).where(
                        ContentArtifact.storage_uri == storage_uri
                    )
                ).scalar_one_or_none() is not None
            if not published:
                remove_artifact_file(storage_uri)
        except Exception:
            logger.exception(
                "Could not verify/clean unreferenced artifact for job %s", job_id
            )
    if not finalized:
        logger.warning(
            "Skipped or failed completion for ingestion job %s (lease_lost=%s)",
            job_id, lease_lost.is_set(),
        )


def run_worker() -> None:
    settings = get_settings()
    if not settings.database_url:
        raise RuntimeError(
            "Set TLAI_DATABASE_URL before starting the ingestion worker."
        )
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    worker_id = f"{socket.gethostname()}-{uuid4().hex[:12]}"
    logger.info("Ingestion worker started: %s", worker_id)
    try:
        while not _STOP:
            with factory() as session:
                recover_expired_leases(session)
                claimed = claim_one(
                    session, worker_id, settings.ingestion_lease_seconds
                )
            if claimed is None:
                time.sleep(settings.ingestion_poll_seconds)
                continue
            job_id, attempt_id = claimed
            _process_claimed_job(factory, job_id, attempt_id, worker_id, settings)
    finally:
        engine.dispose()
        logger.info("Ingestion worker stopped: %s", worker_id)


def main() -> None:
    logging.basicConfig(level=get_settings().log_level)
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    run_worker()


if __name__ == "__main__":
    main()
