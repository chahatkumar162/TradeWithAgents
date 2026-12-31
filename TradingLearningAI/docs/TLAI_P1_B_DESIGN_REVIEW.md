# TradingLearningAI — P1-B Ingestion Job Foundation Design Review

**Baseline:** Approved P1 specification v1.1; P1-A frozen  
**Scope:** Design review only — ingestion jobs, idempotency, attempts, worker leases and recovery  
**Status:** Design finalized and implementation approved by user; initial implementation drafted, validation pending  
**Date:** 2026-11-11

> User explicitly approved P1-B implementation on 2026-11-11. Implementation remains limited to this document's scope; validation and any database migration are still pending.

## 1. Review outcome

P1-B should be a small PostgreSQL-backed job system inside the existing synchronous FastAPI/SQLAlchemy modular monolith. It should not introduce Redis, Celery, Kafka, a message broker, async database access or a distributed worker fleet.

P1-B owns the durable execution envelope only. It does not fetch public URLs, parse documents, download YouTube content, persist artifacts/segments, create embeddings, or modify TradingAgents. P1-C owns the first fixture import and artifact/segment persistence.

Recommended initial runtime: one manually started local worker process by default, with the design supporting multiple concurrent worker processes; one configured development service identity, PostgreSQL as the durable queue, and bounded polling. The API only validates and queues; it never performs ingestion work synchronously.

## 2. Proposed P1-B scope

Included:
- Create a logical ingestion job for an approved source and allowlisted job type.
- Require a caller-scoped idempotency key and persist a deterministic request fingerprint.
- Snapshot the current policy decision ID and version on the job.
- Persist each execution attempt as a separate durable row.
- Atomically claim jobs using PostgreSQL row locking with SKIP LOCKED.
- Track worker ownership, heartbeat and lease expiry.
- Recover abandoned attempts and schedule bounded retries.
- Expose job status and attempt history through read APIs.
- Audit request, claim/start, recovery, retry, completion/failure/cancellation and rights-block events using safe metadata.
- Provide a local worker command with graceful shutdown and bounded polling.

Explicitly excluded:
- Public URL fetch, DNS resolution or redirect following.
- YouTube/PDF/article parsing or content extraction.
- Artifact files, segment text, embeddings or RAG.
- Redis/Celery/Kafka or a separate queue service.
- Multi-host production worker deployment or production authentication/RBAC.
- Any TradingAgents repository/database changes, Dhan expansion or live/paper trading.

## 3. Proposed data model

### 3.1 ingestion_jobs

Recommended typed columns:
- id UUID primary key.
- source_id FK to learning_sources.
- job_type constrained to METADATA_ONLY, CONTENT_IMPORT, TRANSCRIPT_IMPORT, DOCUMENT_PARSE.
- adapter_name and adapter_version, required and bounded strings.
- policy_decision_id FK to source_policy_decisions; policy_version integer snapshot.
- status constrained to QUEUED, RUNNING, WAITING_APPROVAL, COMPLETED, PARTIAL, FAILED, CANCELLED, BLOCKED_RIGHTS, UNAVAILABLE.
- idempotency_scope, idempotency_key, request_fingerprint.
- attempt_count, max_attempts, next_retry_at.
- locked_by, lease_expires_at, heartbeat_at.
- requested_at, started_at, completed_at, updated_at.
- error_code and redacted error_summary.
- correlation_id and small, schema-validated request/result JSONB for non-secret options/summary only.

Constraints and indexes:
- Unique (idempotency_scope, idempotency_key).
- Check attempt_count >= 0; max_attempts >= 1; attempt_count <= max_attempts.
- Check policy_version >= 1.
- Index for eligible queue scans, covering status/next_retry_at/requested_at.
- Index source_id/requested_at and policy_decision_id.
- Do not put large content or credentials in JSONB.

Scope rule:
- Initial scope is the configured service identity, not a client-supplied arbitrary string.
- Future authenticated principals may receive separate scopes only after auth/RBAC is implemented.
- Idempotency keys are opaque, length-limited values. Do not log raw keys; store a safe hash or redacted representation in audit metadata.

### 3.2 ingestion_job_attempts

Recommended columns:
- id UUID primary key; job_id FK.
- attempt_number integer; unique (job_id, attempt_number).
- worker_id bounded string.
- status/outcome: CLAIMED, RUNNING, SUCCEEDED, RETRYABLE_FAILURE, NON_RETRYABLE_FAILURE, ABANDONED, BLOCKED_RIGHTS, CANCELLED.
- started_at, heartbeat_at, finished_at.
- error_code and redacted error_summary.
- retryable boolean, retry_decision and created_at.

Attempt rows are append-only after finalization. Heartbeat may update only the active attempt's heartbeat timestamp; finalized attempt outcomes must not be rewritten. Job state remains the current aggregate projection; attempts retain execution history.

No artifact FK is needed in P1-B because artifacts belong to P1-C.

## 4. Idempotency contract and transaction

Fingerprint inputs must be deterministic and versioned:
- source_id
- job_type
- adapter_name and adapter_version
- policy_decision_id and policy_version
- normalized allowlisted options
- fingerprint schema/version

Serialize canonical JSON deterministically (stable key ordering, normalized scalar representation), then SHA-256 hash it. Do not include volatile values such as request time, correlation ID or worker ID.

Request flow:
1. Validate source exists and source lifecycle permits the requested job.
2. Resolve the latest policy decision and evaluate the requested operation fail-closed against the declared adapter capability.
3. Build the normalized request and fingerprint using that policy snapshot.
4. Look up (scope, idempotency_key).
5. If found with same fingerprint, return the existing job without creating another audit request event.
6. If found with different fingerprint, return HTTP 409 IDEMPOTENCY_KEY_REUSED.
7. Otherwise insert job + audit event in one transaction.
8. If concurrent insert loses the unique constraint, rollback the failed transaction, re-query by scope/key, and apply the same fingerprint comparison.

A policy version change creates a different fingerprint. A caller retrying the original key after policy change receives 409 rather than silently reusing a job under different rights. The caller must submit a new key after reviewing the current policy.

## 5. Job claim and lease protocol

Use PostgreSQL transaction-level row locks. Claim one job per transaction initially; avoid batch claim complexity.

Claim transaction:
1. Select one due QUEUED job where next_retry_at is null or <= now, ordered by requested_at/id, using FOR UPDATE SKIP LOCKED.
2. Re-check current policy while holding the job lock; if no longer permitted, mark BLOCKED_RIGHTS and audit it.
3. Increment attempt_count and create a new attempt row.
4. Set job RUNNING, locked_by, heartbeat_at, lease_expires_at and started_at (first start).
5. Commit before executing any work.

Ownership:
- Every heartbeat and terminal transition must match job ID, attempt ID, worker ID and a still-valid lease.
- A worker that has lost its lease must stop and must not mark the job complete.
- Lease duration and heartbeat interval must be configuration values with validation. Proposed initial defaults for a local prototype: 60-second lease and 15-second heartbeat; confirm during implementation against actual task duration. These are operational defaults, not guarantees.
- Use UTC database timestamps consistently; avoid trusting worker machine clocks for lease decisions where SQL now() can be used.

P1-B worker executes only a no-op/test adapter or a controlled placeholder task. Real file/transcript ingestion is P1-C. This keeps the job engine independently testable.

## 6. Recovery and retry rules

A periodic recovery pass finds RUNNING jobs with expired leases:
- Lock the job row.
- Confirm the lease is still expired.
- Mark the active attempt ABANDONED with a safe error code such as WORKER_LEASE_EXPIRED.
- Clear ownership/lease fields.
- If attempts remain, set QUEUED and compute next_retry_at using bounded exponential backoff plus jitter; otherwise mark FAILED.
- Write one audit event for recovery/retry decision.
- Commit atomically.

Retry classification:
- Retryable: transient DB/network/service unavailability, worker crash/lease expiry, explicitly classified temporary adapter errors.
- Non-retryable: invalid request/options, unsupported adapter capability, invalid source state, rights denied/revoked/expired, permanent parse/content validation errors (actual parser belongs to P1-C).
- Never retry a rights denial automatically.
- Maximum attempts are bounded and persisted per job. Proposed initial default: 3 attempts; make it configurable within a safe upper bound.
- Do not store raw stack traces or secrets in public error summaries. Full diagnostic logging, if later needed, must be redacted and correlation-linked.

## 7. Policy and cancellation race handling

- At queue time, persist policy decision ID/version.
- At claim time, re-read the latest policy and evaluate the exact operation. If the current policy is not equivalent or no longer permits it, block the job. Do not silently replace the policy snapshot.
- During execution, worker checks policy again before each restricted side effect/checkpoint.
- Policy revocation is not a retryable failure.
- Cancellation is a requested state change. If queued, transition immediately to CANCELLED. If running, set a cancellation request marker/state and let the worker stop at a safe checkpoint; lease owner performs final CANCELLED transition.
- Terminal states must be immutable except for a separate administrative correction mechanism (not in P1-B).
- P1-B has no content side effects; this protocol is still implemented and tested so P1-C can safely use it.

## 8. Worker process and API boundary

Proposed worker command: python -m app.workers.ingestion_worker.

- One process, synchronous SQLAlchemy sessions, bounded polling (for example, 1–2 seconds), graceful SIGINT/SIGTERM shutdown.
- Worker ID generated per process start; do not use a secret or user-supplied ID.
- Worker has no public HTTP listener.
- API request handler only validates and persists a job; returns 202 Accepted with job ID/status and status URL.
- Read endpoint returns job fields, attempt summaries and safe errors; never includes secrets or raw content.
- Keep all mutation routes local-only until production auth/RBAC is delivered.
- No worker should run automatically as a FastAPI startup background task; separate process avoids API lifecycle coupling and duplicate workers under reload/multiple server processes.

## 9. Audit events

Minimum actions:
- INGESTION_REQUESTED
- INGESTION_CLAIMED / INGESTION_ATTEMPT_STARTED
- INGESTION_ATTEMPT_ABANDONED
- INGESTION_RETRY_SCHEDULED
- INGESTION_COMPLETED / INGESTION_FAILED / INGESTION_BLOCKED_RIGHTS / INGESTION_CANCELLED

Audit records should carry actor/service identity, job ID, attempt ID, policy decision ID/version, correlation ID, occurred_at and safe metadata. Do not store full source content, credentials, raw idempotency keys or unsafe error detail.

Heartbeat audit recommendation: do not create an append-only audit row on every heartbeat. Keep heartbeat timestamps on active job/attempt rows; audit lease recovery and attempt lifecycle boundaries. This avoids unbounded audit growth.

## 10. API proposal

- POST /api/v1/sources/{source_id}/ingestions
  - Requires Idempotency-Key header.
  - Request includes job_type, adapter_name/version and allowlisted options.
  - Returns 202 for new job and 200 for same-key/same-fingerprint replay; returns 409 for key reuse with different fingerprint; 403 for rights denial; 404 for missing source.
- GET /api/v1/ingestions/{job_id}
  - Returns job status, timestamps, attempt summaries and safe error/result summary.
- POST /api/v1/ingestions/{job_id}/cancel
  - Local-only; idempotent cancellation request.
- No endpoint for arbitrary retry/requeue in first implementation. Automatic retry/recovery only; manual administrative replay requires later design.

Exact response envelope and status codes should be finalized before coding.

## 11. Proposed P1-B migration and files (not created)

Migration:
- New revision after current head a71c9e2f4b10.
- Create ingestion_jobs and ingestion_job_attempts, constraints/indexes/FKs.
- Add database checks for status/attempt bounds and uniqueness.
- Decide append-only enforcement for finalized attempts; active heartbeat update requires a narrowly defined exception or separate lease table. Do not apply a blanket append-only trigger to rows whose heartbeat must change.
- Downgrade drops only P1-B objects; never modify P1-A migration.

Likely code areas:
- backend/app/models/ingestion_job.py
- backend/app/schemas/ingestion.py
- backend/app/services/ingestion_job_service.py
- backend/app/workers/ingestion_worker.py
- backend/app/api/v1/endpoints/ingestions.py
- tests for service/idempotency, API, claim/lease/recovery and migration.

These are proposed paths only; no files have been created by this design review.

## 12. Acceptance test matrix

- Same scope/key/fingerprint replay returns same job and does not duplicate request audit.
- Same scope/key/different fingerprint returns 409.
- Concurrent duplicate requests create one logical job.
- Queue insert and audit event are atomic.
- Two workers racing for one queued job result in one owner/attempt.
- SKIP LOCKED allows workers to claim different jobs concurrently.
- Heartbeat extends lease only for current owner and active attempt.
- Expired lease marks attempt ABANDONED and either requeues or fails at max attempts.
- Old worker cannot complete after lease loss or reassignment.
- Retryable failures retry with bounded backoff; non-retryable failures terminate.
- Rights revoked after queue but before claim blocks the job.
- Rights revoked during execution prevents next restricted side effect.
- Queued cancellation is immediate; running cancellation completes only after safe worker checkpoint.
- Audit rows contain no source content, credentials, raw idempotency keys or unsafe error detail.
- Alembic upgrade/downgrade works on isolated disposable PostgreSQL database.
- Full existing suite remains green; no TradingAgents files or database are touched.

## 13. Finalized user decisions

The user confirmed the following design choices:

1. **Job types:** retain all four v1.1 values — METADATA_ONLY, CONTENT_IMPORT, TRANSCRIPT_IMPORT and DOCUMENT_PARSE. Their presence in the contract does not mean all adapters are implemented in P1-B. Content-oriented types remain blocked/unavailable until a real P1-C adapter exists; P1-B must not report placeholder work as content ingestion.
2. **Worker concurrency:** design for multiple workers using PostgreSQL SKIP LOCKED; run one worker by default locally and test two competing workers.
3. **Retry defaults:** maximum 3 attempts, 60-second lease, 15-second heartbeat and 1–2-second polling. Keep values configurable and validated; these are initial defaults, not guarantees.
4. **Cancellation:** include a local-only idempotent cancel endpoint. Queued jobs cancel immediately; running jobs observe a cancellation request at a safe checkpoint and finalize only while holding a valid lease.
5. **Adapter registry:** use a static code allowlist with explicit adapter name/version and capability checks. Do not create a database-driven plugin registry.

Additional finalized policy mapping: METADATA_ONLY requires fetch_metadata; CONTENT_IMPORT requires download_content and, when persisting full text, store_full_text; TRANSCRIPT_IMPORT requires transcribe and the relevant full-text/excerpt storage permission; DOCUMENT_PARSE requires download_content and the appropriate full-text/excerpt permission. Adapter capability and policy permission are both mandatory. REFERENCE_ONLY remains metadata-only under P1-A. Unsupported content adapters must not be able to complete a job as if content had been processed.

## 14. Implementation approval and current status

The user explicitly approved P1-B implementation on 2026-11-11. Initial code has been drafted for the SQLAlchemy job/attempt models, request schemas, enqueue/status/cancel API, policy-aware job service, static metadata-only no-op adapter, local worker entry point, and Alembic migration `c82f14a9d631` after P1-A head `a71c9e2f4b10`.

**Validation is pending. The migration has not been applied to any database, and no test suite or lint command has yet been run against this implementation.** Do not describe P1-B as complete until syntax/import checks, targeted tests, full backend tests, disposable-database migration upgrade/downgrade, idempotency/concurrency, lease/recovery, cancellation and redaction checks pass.

The only shipped adapter entry is `metadata_noop` version `1`. It exists to exercise the durable lifecycle and is deliberately finalized as `UNAVAILABLE` by the worker; it must never claim that metadata was actually fetched. Content-oriented job types remain rejected as unavailable until P1-C provides real adapters. No public URL fetch or content extraction is implemented.
