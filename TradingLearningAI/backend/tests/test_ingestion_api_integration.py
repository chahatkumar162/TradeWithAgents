import threading
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints import ingestions as ingestions_endpoint
from app.db.session import get_db_session
from app.main import app
from app.models.ingestion_job import IngestionJob, IngestionJobAttempt
from app.models.learning_source import (
    LearningSource,
    SourceAuditEvent,
    SourcePolicyDecision,
)
from app.schemas.ingestion import IngestionCreate
from app.services.ingestion_job_service import (
    cancel_job,
    claim_one,
    create_ingestion_job,
    finish_attempt,
    heartbeat,
    recover_expired_leases,
)
from app.workers.ingestion_worker import _heartbeat_loop


@pytest.fixture()
def ingestion_db(monkeypatch: pytest.MonkeyPatch):
    """Use the explicitly configured P1-B disposable integration database."""
    import os

    database_url = os.getenv("TLAI_TEST_DATABASE_URL")
    if not database_url:
        raise RuntimeError("TLAI_TEST_DATABASE_URL is not configured.")

    engine = create_engine(database_url, pool_pre_ping=True)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with engine.begin() as connection:
        database_name = connection.execute(
            text("SELECT current_database()")
        ).scalar_one()
        revision = connection.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one_or_none()
        if database_name != "tradinglearningai_test" or revision != "e4b7c2a91f60":
            engine.dispose()
            raise RuntimeError(
                "Ingestion integration tests require "
                "tradinglearningai_test at P1-C schema head."
            )
        # The test database is disposable. Neutralize queued/running jobs from
        # earlier test cases so SKIP LOCKED claims remain deterministic.
        connection.execute(
            text("""
                UPDATE ingestion_job_attempts
                SET status = 'CANCELLED',
                    finished_at = now(),
                    retryable = false,
                    retry_decision = 'STOP'
                WHERE status IN ('CLAIMED', 'RUNNING')
            """)
        )
        connection.execute(
            text("""
                UPDATE ingestion_jobs
                SET status = 'CANCELLED',
                    completed_at = now(),
                    locked_by = NULL,
                    active_attempt_id = NULL,
                    lease_expires_at = NULL,
                    heartbeat_at = NULL
                WHERE status IN ('QUEUED', 'RUNNING', 'RETRYABLE_FAILURE')
            """)
        )

    monkeypatch.setattr(
        ingestions_endpoint,
        "get_settings",
        lambda: SimpleNamespace(
            environment="development",
            source_registry_mutations_enabled=True,
            source_registry_actor_id="ingestion-integration-test",
        ),
    )

    def create_source_and_policy():
        source_id = uuid4()
        policy_id = uuid4()
        with factory() as session:
            source = LearningSource(
                id=source_id,
                source_type="ARTICLE",
                submitted_uri=f"https://example.com/ingestion-tests/{source_id}",
                canonical_uri=f"https://example.com/ingestion-tests/{source_id}",
                title="Ingestion integration source",
                source_status="REVIEW_REQUIRED",
                source_metadata={"test": True},
            )
            session.add(source)
            session.flush()
            policy = SourcePolicyDecision(
                id=policy_id,
                source_id=source_id,
                policy_version=1,
                decision_status="ALLOWED",
                fetch_metadata=True,
                basis_type="USER_PROVIDED",
                reviewed_by="ingestion-integration-test",
            )
            session.add(policy)
            session.commit()
        return source_id, policy_id

    try:
        yield engine, factory, create_source_and_policy
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _payload(**overrides) -> dict:
    payload = {
        "job_type": "METADATA_ONLY",
        "adapter_name": "metadata_noop",
        "adapter_version": "1",
        "options": {"requested_by_test": True},
    }
    payload.update(overrides)
    return payload


def _create_job(factory, source_id, *, idempotency_key=None, options=None):
    payload = IngestionCreate(
        **_payload(options=options or {"requested_by_test": True})
    )
    with factory() as session:
        job, replayed = create_ingestion_job(
            session,
            source_id,
            payload,
            idempotency_key=idempotency_key or f"test-{uuid4()}",
            actor_id="ingestion-integration-test",
            correlation_id="ingestion-integration-correlation",
        )
        return job.id, replayed


def test_ingestion_api_enqueue_replay_conflict_and_read(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()

    def override_get_db_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    with TestClient(app, client=("127.0.0.1", 51000)) as client:
        headers = {"Idempotency-Key": f"integration-{uuid4()}"}
        first = client.post(
            f"/api/v1/sources/{source_id}/ingestions",
            json=_payload(),
            headers=headers,
        )
        assert first.status_code == 202
        first_data = first.json()
        assert first_data["status"] == "QUEUED"
        assert first_data["replayed"] is False

        replay = client.post(
            f"/api/v1/sources/{source_id}/ingestions",
            json=_payload(),
            headers=headers,
        )
        assert replay.status_code == 200
        assert replay.json()["id"] == first_data["id"]
        assert replay.json()["replayed"] is True

        conflict = client.post(
            f"/api/v1/sources/{source_id}/ingestions",
            json=_payload(options={"requested_by_test": False}),
            headers=headers,
        )
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_KEY_REUSED"

        read = client.get(first_data["status_url"])
        assert read.status_code == 200
        assert read.json()["id"] == first_data["id"]
        assert read.json()["attempts"] == []


def test_ingestion_api_replays_original_job_after_policy_change(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    idempotency_key = f"policy-replay-{uuid4()}"

    def override_get_db_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    with TestClient(app, client=("127.0.0.1", 51004)) as client:
        first = client.post(
            f"/api/v1/sources/{source_id}/ingestions",
            json=_payload(),
            headers={"Idempotency-Key": idempotency_key},
        )
        assert first.status_code == 202
        original_id = first.json()["id"]

        with factory() as session:
            session.add(
                SourcePolicyDecision(
                    source_id=source_id,
                    policy_version=2,
                    decision_status="REVOKED",
                    fetch_metadata=False,
                    basis_type="TERMS_REVIEW",
                    reviewed_by="ingestion-integration-test",
                )
            )
            session.commit()

        replay = client.post(
            f"/api/v1/sources/{source_id}/ingestions",
            json=_payload(),
            headers={"Idempotency-Key": idempotency_key},
        )
        assert replay.status_code == 200
        assert replay.json()["id"] == original_id
        assert replay.json()["replayed"] is True


def test_ingestion_api_replay_payload_conflict_after_policy_change(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    idempotency_key = f"policy-conflict-{uuid4()}"

    def override_get_db_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    with TestClient(app, client=("127.0.0.1", 51005)) as client:
        first = client.post(
            f"/api/v1/sources/{source_id}/ingestions",
            json=_payload(),
            headers={"Idempotency-Key": idempotency_key},
        )
        assert first.status_code == 202

        with factory() as session:
            session.add(
                SourcePolicyDecision(
                    source_id=source_id,
                    policy_version=2,
                    decision_status="REVOKED",
                    fetch_metadata=False,
                    basis_type="TERMS_REVIEW",
                    reviewed_by="ingestion-integration-test",
                )
            )
            session.commit()

        conflict = client.post(
            f"/api/v1/sources/{source_id}/ingestions",
            json=_payload(options={"changed": True}),
            headers={"Idempotency-Key": idempotency_key},
        )
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_ingestion_api_rejects_unimplemented_content_adapter(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()

    def override_get_db_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    with TestClient(app, client=("127.0.0.1", 51001)) as client:
        response = client.post(
            f"/api/v1/sources/{source_id}/ingestions",
            json=_payload(job_type="CONTENT_IMPORT"),
            headers={"Idempotency-Key": f"content-{uuid4()}"},
        )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ADAPTER_UNAVAILABLE"


def test_ingestion_api_cancel_queued_job(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()

    def override_get_db_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    with TestClient(app, client=("127.0.0.1", 51002)) as client:
        created = client.post(
            f"/api/v1/sources/{source_id}/ingestions",
            json=_payload(),
            headers={"Idempotency-Key": f"cancel-{uuid4()}"},
        )
        assert created.status_code == 202
        job_id = created.json()["id"]

        cancelled = client.post(f"/api/v1/ingestions/{job_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "CANCELLED"

        repeated = client.post(f"/api/v1/ingestions/{job_id}/cancel")
        assert repeated.status_code == 200
        assert repeated.json()["status"] == "CANCELLED"


def test_claim_heartbeat_and_successful_completion(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, replayed = _create_job(factory, source_id)
    assert replayed is False

    with factory() as session:
        claimed = claim_one(session, "worker-integration-1", lease_seconds=60)
    assert claimed is not None
    claimed_job_id, attempt_id = claimed
    assert claimed_job_id == job_id

    with factory() as session:
        assert heartbeat(
            session, job_id, attempt_id, "worker-integration-1", lease_seconds=60
        ) is True

    with factory() as session:
        assert finish_attempt(
            session,
            job_id,
            attempt_id,
            "worker-integration-1",
            outcome="SUCCEEDED",
            result_summary={"metadata_status": "NOOP_ADAPTER"},
        ) is True

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        attempt = session.get(IngestionJobAttempt, attempt_id)
        assert job.status == "COMPLETED"
        assert job.result_summary == {"metadata_status": "NOOP_ADAPTER"}
        assert attempt.status == "SUCCEEDED"


def test_worker_lifecycle_audit_records_execution_identity(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)
    worker_id = "worker-audit-check"

    with factory() as session:
        claimed = claim_one(session, worker_id, lease_seconds=60)
    assert claimed is not None
    _claimed_id, attempt_id = claimed

    with factory() as session:
        assert finish_attempt(
            session,
            job_id,
            attempt_id,
            worker_id,
            outcome="SUCCEEDED",
            result_summary={"audit_test": True},
        ) is True

    with factory() as session:
        events = session.execute(
            select(SourceAuditEvent)
            .where(
                SourceAuditEvent.object_type == "INGESTION_JOB",
                SourceAuditEvent.object_id == str(job_id),
            )
            .order_by(SourceAuditEvent.occurred_at, SourceAuditEvent.id)
        ).scalars().all()
        by_action = {event.action: event for event in events}

        assert "INGESTION_REQUESTED" in by_action
        assert "INGESTION_ATTEMPT_STARTED" in by_action
        assert "INGESTION_COMPLETED" in by_action
        assert by_action["INGESTION_REQUESTED"].actor_id == (
            "ingestion-integration-test"
        )
        for action in ("INGESTION_ATTEMPT_STARTED", "INGESTION_COMPLETED"):
            event = by_action[action]
            assert event.event_metadata["worker_id"] == worker_id
            assert event.event_metadata["execution_actor"] == "INGESTION_WORKER"
            assert event.policy_version == 1


def test_retry_attempt_then_success(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    with factory() as session:
        first_claim = claim_one(session, "worker-retry", lease_seconds=60)
    assert first_claim is not None
    _claimed_id, first_attempt_id = first_claim

    with factory() as session:
        assert finish_attempt(
            session,
            job_id,
            first_attempt_id,
            "worker-retry",
            outcome="FAILED",
            error_code="TEMPORARY_TEST_FAILURE",
            retryable=True,
        ) is True

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        assert job.status == "QUEUED"
        job.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()

    with factory() as session:
        second_claim = claim_one(session, "worker-retry", lease_seconds=60)
    assert second_claim is not None
    _claimed_id, second_attempt_id = second_claim
    assert second_attempt_id != first_attempt_id

    with factory() as session:
        assert finish_attempt(
            session,
            job_id,
            second_attempt_id,
            "worker-retry",
            outcome="SUCCEEDED",
        ) is True

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        attempts = session.execute(
            select(IngestionJobAttempt)
            .where(IngestionJobAttempt.job_id == job_id)
            .order_by(IngestionJobAttempt.attempt_number)
        ).scalars().all()
        assert job.status == "COMPLETED"
        assert job.attempt_count == 2
        assert [item.status for item in attempts] == ["RETRYABLE_FAILURE", "SUCCEEDED"]


def test_expired_lease_is_abandoned_and_old_worker_is_fenced(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    with factory() as session:
        first_claim = claim_one(session, "worker-stale", lease_seconds=60)
    assert first_claim is not None
    _claimed_id, stale_attempt_id = first_claim

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()

    with factory() as session:
        assert heartbeat(
            session, job_id, stale_attempt_id, "worker-stale", lease_seconds=60
        ) is False

    with factory() as session:
        assert recover_expired_leases(session) == 1

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        stale_attempt = session.get(IngestionJobAttempt, stale_attempt_id)
        assert job.status == "QUEUED"
        assert stale_attempt.status == "ABANDONED"
        job.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()

    with factory() as session:
        second_claim = claim_one(session, "worker-current", lease_seconds=60)
    assert second_claim is not None
    _claimed_id, current_attempt_id = second_claim
    assert current_attempt_id != stale_attempt_id

    with factory() as session:
        assert finish_attempt(
            session,
            job_id,
            stale_attempt_id,
            "worker-stale",
            outcome="SUCCEEDED",
        ) is False

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        assert job.status == "RUNNING"
        assert job.active_attempt_id == current_attempt_id


def test_claim_blocks_job_when_current_policy_is_revoked(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    with factory() as session:
        session.add(
            SourcePolicyDecision(
                source_id=source_id,
                policy_version=2,
                decision_status="REVOKED",
                fetch_metadata=False,
                basis_type="TERMS_REVIEW",
                reviewed_by="ingestion-integration-test",
            )
        )
        session.commit()

    with factory() as session:
        assert claim_one(session, "worker-policy-check", lease_seconds=60) is None

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        assert job.status == "BLOCKED_RIGHTS"
        assert job.error_code == "RIGHTS_REVOKED_OR_CHANGED"


def test_expired_lease_with_cancel_request_finishes_cancelled(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    with factory() as session:
        claimed = claim_one(session, "worker-cancel-expired", lease_seconds=60)
    assert claimed is not None
    _claimed_id, attempt_id = claimed

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        job.cancel_requested_at = datetime.now(UTC) - timedelta(seconds=1)
        job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()

    with factory() as session:
        assert recover_expired_leases(session) == 1

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        attempt = session.get(IngestionJobAttempt, attempt_id)
        assert job.status == "CANCELLED"
        assert attempt.status == "CANCELLED"


def test_retry_limit_stops_after_max_attempts(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    for attempt_number in range(1, 4):
        with factory() as session:
            claimed = claim_one(session, f"worker-limit-{attempt_number}", 60)
        assert claimed is not None
        _claimed_id, attempt_id = claimed
        with factory() as session:
            assert finish_attempt(
                session,
                job_id,
                attempt_id,
                f"worker-limit-{attempt_number}",
                outcome="FAILED",
                error_code="RETRY_LIMIT_TEST",
                retryable=True,
            ) is True
        with factory() as session:
            job = session.get(IngestionJob, job_id)
            if attempt_number < 3:
                assert job.status == "QUEUED"
                job.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
                session.commit()
            else:
                assert job.status == "FAILED"
                assert job.attempt_count == 3


def test_finish_attempt_rejects_unknown_outcome(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)
    with factory() as session:
        claimed = claim_one(session, "worker-invalid-outcome", 60)
    assert claimed is not None
    _claimed_id, attempt_id = claimed

    with factory() as session:
        with pytest.raises(ValueError, match="Unsupported ingestion attempt outcome"):
            finish_attempt(
                session,
                job_id,
                attempt_id,
                "worker-invalid-outcome",
                outcome="MYSTERY",
            )

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        assert job.status == "RUNNING"
        assert job.active_attempt_id == attempt_id


def test_skip_locked_prevents_second_worker_from_claiming_locked_job(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    with factory() as locking_session:
        locked_job = locking_session.execute(
            select(IngestionJob)
            .where(IngestionJob.id == job_id)
            .with_for_update()
        ).scalar_one()
        assert locked_job.status == "QUEUED"
        with factory() as second_session:
            second_claim = claim_one(second_session, "worker-two", 60)
            assert second_claim is None
        locking_session.commit()

    with factory() as first_worker_session:
        first_claim = claim_one(first_worker_session, "worker-one", 60)
    assert first_claim is not None
    assert first_claim[0] == job_id


def test_heartbeat_loop_renews_lease_in_background(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    with factory() as session:
        claimed = claim_one(session, "worker-heartbeat-thread", lease_seconds=60)
    assert claimed is not None
    _claimed_id, attempt_id = claimed

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        initial_heartbeat = job.heartbeat_at

    stop_event = threading.Event()
    lease_lost = threading.Event()
    heartbeat_thread = threading.Thread(
        target=_heartbeat_loop,
        args=(
            factory,
            job_id,
            attempt_id,
            "worker-heartbeat-thread",
            60,
            0.05,
            stop_event,
            lease_lost,
        ),
        daemon=True,
    )
    heartbeat_thread.start()
    time.sleep(0.2)
    stop_event.set()
    heartbeat_thread.join(timeout=1)

    assert not heartbeat_thread.is_alive()
    assert not lease_lost.is_set()
    with factory() as session:
        job = session.get(IngestionJob, job_id)
        attempt = session.get(IngestionJobAttempt, attempt_id)
        assert job.heartbeat_at > initial_heartbeat
        assert attempt.heartbeat_at == job.heartbeat_at
        assert job.lease_expires_at > job.heartbeat_at


def test_active_cancellation_is_acknowledged_when_worker_finishes(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    with factory() as session:
        claimed = claim_one(session, "worker-active-cancel", lease_seconds=60)
    assert claimed is not None
    _claimed_id, attempt_id = claimed

    with factory() as session:
        job = cancel_job(
            session,
            job_id,
            actor_id="ingestion-integration-test",
            correlation_id="active-cancel-test",
        )
        assert job is not None
        assert job.status == "RUNNING"
        assert job.cancel_requested_at is not None

    with factory() as session:
        assert finish_attempt(
            session,
            job_id,
            attempt_id,
            "worker-active-cancel",
            outcome="SUCCEEDED",
            result_summary={"should_not_publish": True},
        ) is True

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        attempt = session.get(IngestionJobAttempt, attempt_id)
        assert job.status == "CANCELLED"
        # JSONB result_summary is non-nullable and defaults to an empty object.
        # Cancellation must prevent the worker's success payload from being stored.
        assert job.result_summary == {}
        assert attempt.status == "CANCELLED"
        assert attempt.retryable is False
        assert attempt.retry_decision == "STOP"


def test_heartbeat_db_failure_stops_worker_before_lease_deadline(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    with factory() as session:
        claimed = claim_one(session, "worker-heartbeat-db-failure", lease_seconds=1)
    assert claimed is not None
    _claimed_id, attempt_id = claimed

    def unavailable_factory():
        raise OSError("simulated database outage")

    stop_event = threading.Event()
    lease_lost = threading.Event()
    heartbeat_thread = threading.Thread(
        target=_heartbeat_loop,
        args=(
            unavailable_factory,
            job_id,
            attempt_id,
            "worker-heartbeat-db-failure",
            1,
            0.05,
            stop_event,
            lease_lost,
        ),
        daemon=True,
    )
    heartbeat_thread.start()
    heartbeat_thread.join(timeout=2)

    assert not heartbeat_thread.is_alive()
    assert lease_lost.is_set()

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        assert job.status == "RUNNING"
        assert job.active_attempt_id == attempt_id


def test_finish_attempt_blocks_success_after_policy_revocation(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    with factory() as session:
        claimed = claim_one(session, "worker-policy-finalize", lease_seconds=60)
    assert claimed is not None
    _claimed_id, attempt_id = claimed

    with factory() as session:
        session.add(
            SourcePolicyDecision(
                source_id=source_id,
                policy_version=2,
                decision_status="REVOKED",
                fetch_metadata=False,
                basis_type="TERMS_REVIEW",
                reviewed_by="ingestion-integration-test",
            )
        )
        session.commit()

    with factory() as session:
        assert finish_attempt(
            session,
            job_id,
            attempt_id,
            "worker-policy-finalize",
            outcome="SUCCEEDED",
            result_summary={"must_not_publish": True},
        ) is True

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        attempt = session.get(IngestionJobAttempt, attempt_id)
        assert job.status == "BLOCKED_RIGHTS"
        assert job.error_code == "RIGHTS_REVOKED_OR_CHANGED"
        assert job.result_summary == {}
        assert attempt.status == "BLOCKED_RIGHTS"
        assert attempt.retryable is False
        assert attempt.retry_decision == "STOP"


def test_transcript_finalize_persists_artifact_and_obeys_excerpt_policy(
    ingestion_db, monkeypatch, tmp_path
):
    from app.models.content_artifact import ContentArtifact, ContentSegment
    from app.services import ingestion_job_service

    _engine, factory, create_source = ingestion_db
    source_id, _ = create_source()
    with factory() as session:
        session.add(
            SourcePolicyDecision(
                source_id=source_id,
                policy_version=2,
                decision_status="ALLOWED",
                download_content=True,
                transcribe=True,
                store_full_text=True,
                store_excerpt=False,
                basis_type="USER_PROVIDED",
                reviewed_by="ingestion-integration-test",
            )
        )
        session.commit()

    from app.services import transcript_fixture_service

    fixture_root = tmp_path / "fixtures"
    fixture_root.mkdir()
    (fixture_root / "fixture.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        transcript_fixture_service,
        "get_settings",
        lambda: SimpleNamespace(transcript_fixture_root=str(fixture_root)),
    )
    monkeypatch.setattr(
        ingestion_job_service,
        "get_settings",
        lambda: SimpleNamespace(
            source_registry_actor_id="ingestion-integration-test",
            transcript_fixture_root=".",
        ),
    )
    payload = IngestionCreate(
        job_type="TRANSCRIPT_IMPORT",
        adapter_name="transcript_fixture",
        adapter_version="1",
        options={"fixture_path": "fixture.json"},
    )
    # Exercise the atomic publication/finalization contract directly. The
    # worker's fixture parser and file writer are covered by service tests.
    job_id = None
    with factory() as session:
        job, replayed = create_ingestion_job(
            session,
            source_id,
            payload,
            idempotency_key=f"transcript-{uuid4()}",
            actor_id="ingestion-integration-test",
            correlation_id="transcript-finalize-test",
        )
        assert replayed is False
        job_id = job.id

    with factory() as session:
        claimed = claim_one(session, "worker-transcript-finalize", lease_seconds=60)
    assert claimed is not None
    _claimed_id, attempt_id = claimed
    storage_uri = f"transcripts/{uuid4()}.json"
    artifact_bundle = {
        "storage_uri": storage_uri,
        "sha256": "a" * 64,
        "byte_size": 100,
        "language": "en",
        "segments": [
            {"start_ms": 0, "end_ms": 1000, "text": "private full text"}
        ],
        "metadata": {"schema_version": 1},
    }

    with factory() as session:
        assert finish_attempt(
            session,
            job_id,
            attempt_id,
            "worker-transcript-finalize",
            outcome="SUCCEEDED",
            result_summary={"adapter": "transcript_fixture"},
            artifact_bundle=artifact_bundle,
        )

    with factory() as session:
        job = session.get(IngestionJob, job_id)
        artifact = session.execute(
            select(ContentArtifact).where(
                ContentArtifact.ingestion_job_id == job_id
            )
        ).scalar_one()
        segment = session.execute(
            select(ContentSegment).where(
                ContentSegment.artifact_id == artifact.id
            )
        ).scalar_one()
        assert job.status == "COMPLETED"
        assert job.result_summary["segment_count"] == 1
        assert artifact.storage_uri == storage_uri
        assert segment.text_excerpt is None
        assert segment.start_ms == 0
        assert segment.end_ms == 1000


def test_ingestion_read_rejects_non_loopback_client(ingestion_db):
    _engine, factory, create_source = ingestion_db
    source_id, _policy_id = create_source()
    job_id, _ = _create_job(factory, source_id)

    def override_get_db_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    with TestClient(app, client=("203.0.113.10", 51003)) as client:
        response = client.get(f"/api/v1/ingestions/{job_id}")
    assert response.status_code == 403
