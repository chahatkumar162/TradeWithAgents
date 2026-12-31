# TradingLearningAI — P1 Source Registry & Content Ingestion Technical Specification v1.1

**Baseline:** Approved TLAI Master Architecture v1.0 and P0 freeze  
**Supersedes:** TLAI_P1_SOURCE_INGESTION_TECHNICAL_SPEC.md (initial draft; retained unchanged)  
**Review basis:** TLAI_P1_TECHNICAL_REVIEW.md  
**Status:** Revised design; implementation still requires separate approval  
**Date:** 2026-11-11

> P1 is limited to source registration, rights/policy governance, ingestion jobs, artifact metadata and traceable segments. This specification does not authorize code or database changes, public URL fetching, TradingAgents changes, Dhan/provider expansion, RAG, ML or frontend work.

## 1. Goal and delivery boundary

P1 delivers an auditable foundation to register learning sources, record operation-specific permissions, queue controlled ingestion, and persist permitted artifacts/segments with provenance.

Delivery is split into:
- **P1-A:** Source registry, append-only rights decisions and minimal audit. No worker or remote fetch.
- **P1-B:** Ingestion jobs, scoped idempotency, durable attempts, worker leases and recovery.
- **P1-C:** Artifact/segment persistence using a user-provided local fixture/file path.

Start with one local fixture path. Do not scrape/download public YouTube content or enable arbitrary URL fetching in the first vertical slice.

## 2. Explicit non-goals

- Knowledge extraction, concept graph and contradiction handling (P2).
- Embeddings, Qdrant, semantic retrieval and RAG (P3).
- Learning Coordinator and autonomous specialist agents (P4).
- Market-data ingestion, Dhan recorder, provider expansion or market feature computation.
- Strategy backtesting, ML training/model registry, frontend.
- Live order execution or any TLAI paper-execution engine.
- Public remote source fetching in P1-A/B/C.

## 3. Existing backend integration constraints

The inspected backend already has FastAPI, synchronous SQLAlchemy sessions, PostgreSQL, Alembic and a manually assembled API router. The models package explicitly imports model classes; new models must be registered there for Alembic metadata discovery. The API router explicitly includes endpoint routers; new routers must be included there. The Alembic environment imports the models package and uses Base.metadata.

Preserve existing migrations, provider/instrument models, Dhan auth/provider-health code and endpoints. Do not edit the TradingAgents repository. Never read, log, copy or expose .env or .secrets/dhan_access_token.enc. Keep P1 synchronous and CPU/local-first; no Redis, Celery, Kafka, Qdrant or new broker without a measured need and ADR.

## 4. Domain model

### 4.1 Source

A source is a durable reference to a learning/research resource, not an ingestion run.

Proposed fields:
- id UUID primary key.
- source_type: YOUTUBE_VIDEO, YOUTUBE_CHANNEL, PDF, ARTICLE, WEBINAR, BOOK_REFERENCE, RESEARCH_PAPER, OTHER.
- submitted_uri: exact normalized input received (credentials rejected; do not retain secret query parameters).
- canonical_uri: adapter/source-type-specific canonical identity.
- native_source_id nullable (e.g. provider's stable video/document identifier).
- title, author_or_publisher, language, published_at, discovered_at.
- source_status: DISCOVERED, REVIEW_REQUIRED, APPROVED, REJECTED, UNAVAILABLE, ARCHIVED.
- source_metadata JSONB for non-secret metadata only.
- created_at, updated_at.

Identity rules:
- Keep source lifecycle separate from rights decisions and ingestion-job state.
- Canonicalization is source-type/adapter-specific. Preserve meaningful query parameters; remove only parameters explicitly identified as tracking-only by that adapter.
- Proposed uniqueness: (source_type, canonical_uri); verify this against native-ID identity before migration.
- Preserve the submitted form for audit where safe, but never retain embedded credentials or sensitive tokens.
- Registration is store-only. It does not perform DNS lookup, remote fetch or content processing.

### 4.2 Source policy decision

Policy decisions are append-only and versioned. Each row is an immutable decision snapshot.

Proposed fields:
- id UUID primary key; source_id FK.
- policy_version integer; unique (source_id, policy_version).
- decision_status: ALLOWED, REFERENCE_ONLY, DENIED, REVIEW_REQUIRED, EXPIRED, REVOKED.
- Operation flags: fetch_metadata, download_content, transcribe, store_full_text, store_excerpt, embed, use_for_training, redistribute.
- retention_until, attribution_text, basis_type, basis_reference, review_notes.
- reviewed_by actor/service identifier, reviewed_at, created_at.

Policy evaluation must be fail-closed and require all applicable checks:
1. Latest effective policy decision permits the requested operation.
2. The operation-specific flag is true.
3. The adapter declares that capability.
4. Retention has not expired.
5. Any required human approval is present.
6. The policy version used is persisted on the job/artifact.

REFERENCE_ONLY is not a bypass. It is a decision profile whose operation flags must explicitly permit only allowed reference/metadata operations. For example, metadata retrieval requires fetch_metadata; full content retrieval requires download_content; transcription requires transcribe; persisting complete text requires store_full_text; persisting excerpts/segment text requires store_excerpt; vectorization requires embed; training use requires use_for_training; redistribution requires redistribute.

Do not infer permission from public accessibility. Unclear cases remain REVIEW_REQUIRED. This policy model records the user's documented permission basis; it is not legal advice.

When a policy is revoked, expires or is superseded:
- Block new restricted work immediately.
- Re-check current policy before a queued job starts and before any content read/publication.
- Cancel/block a running job at its next safe checkpoint.
- Mark affected artifacts as access-restricted pending retention/deletion handling.
- Preserve minimal permitted audit/provenance metadata; delete stored content when the applicable policy requires it.

### 4.3 Ingestion job

A job represents one logical requested ingestion operation.

Proposed fields:
- id UUID primary key; source_id FK.
- job_type: METADATA_ONLY, CONTENT_IMPORT, TRANSCRIPT_IMPORT, DOCUMENT_PARSE.
- adapter_name, adapter_version.
- policy_decision_id FK and policy_version snapshot.
- status: QUEUED, RUNNING, WAITING_APPROVAL, COMPLETED, PARTIAL, FAILED, CANCELLED, BLOCKED_RIGHTS, UNAVAILABLE.
- idempotency_scope (initially one configured local development service identity), idempotency_key.
- request_fingerprint (hash of source ID, job type, adapter/version, policy version and normalized allowlisted options).
- attempt_count, max_attempts, next_retry_at.
- locked_by, lease_expires_at, heartbeat_at nullable.
- requested_at, started_at, completed_at.
- error_code, safe/redacted error_summary, correlation_id, result_summary.

Idempotency contract:
- Database unique constraint on (idempotency_scope, idempotency_key).
- Same scope/key and same fingerprint returns the existing job.
- Same scope/key but different fingerprint returns HTTP 409.
- The database constraint is authoritative; application pre-check alone is insufficient.
- Handle concurrent duplicates in a transaction and recover the existing row after unique-constraint conflict.

### 4.4 Durable job attempts

Add ingestion_job_attempts so retries and worker crashes are auditable.

Fields:
- id UUID; job_id FK; attempt_number.
- worker_id; started_at, heartbeat_at, finished_at.
- outcome_status, error_code, safe error_summary.
- retryable, retry_decision, created_at.

Constraints:
- Unique (job_id, attempt_number).
- Artifacts link to both logical job and producing attempt where applicable.
- Attempts are append-only; retry creates a new attempt record, not an overwrite.

Worker lease contract:
- Claim a queued/due job atomically in a database transaction using PostgreSQL row-lock/skip-locked semantics.
- Set worker ID, lease expiry and heartbeat before processing.
- Only the current lease owner may update/complete the attempt/job.
- Worker renews heartbeat during processing.
- Expired leases are recoverable by a later worker; recovery records the abandoned attempt and applies bounded retry policy.
- Exhausted attempts become terminal FAILED.
- Rights denial/revocation is not a transient retry.
- Artifact writes must be idempotent and tied to the job/attempt.

### 4.5 Content artifact

Proposed fields:
- id UUID; source_id, ingestion_job_id, ingestion_job_attempt_id FKs.
- artifact_type: METADATA, TRANSCRIPT, PDF_TEXT, ARTICLE_TEXT, REFERENCE.
- storage_mode: REFERENCE_ONLY, FILE; do not add INLINE_TEXT unless a measured small-text use case and policy review justify it.
- storage_uri nullable; server-generated path under configured artifact root.
- sha256 required for stored content; nullable for reference-only.
- mime_type, language, byte_size, parser_or_adapter_name/version.
- processing_status: VALID, PARTIAL, INVALID, UNKNOWN.
- content_revision, retention_status: ACTIVE, RESTRICTED, DELETE_PENDING, DELETED, EXPIRED.
- policy_decision_id, policy_version, created_at.

Never store large files or long full text in PostgreSQL JSONB. Hash exact stored bytes; document any text normalization before hashing. Reference-only artifacts contain metadata/locator only, not content.

### 4.6 Content segment

Proposed fields:
- id UUID; artifact_id FK; segment_index.
- text_excerpt nullable; never store segment text unless store_excerpt is permitted.
- start_ms, end_ms; page_number, section_path; char_start, char_end; language; metadata; created_at.

Rules:
- Unique (artifact_id, segment_index).
- Validate non-negative and ordered locators when present.
- Segment content is governed by store_excerpt; offsets/locators alone do not imply permission to store source text.
- No text for reference-only artifacts.
- Reprocessing creates a new artifact/content revision; do not overwrite evidence used by prior knowledge/research records.
- Every segment read re-checks current policy/retention status.

### 4.7 Minimal audit event

P1-A must introduce a minimal append-only audit table; no existing audit service was found in the inspected backend.

Fields:
- id UUID; actor_id (configured development service identity or future authenticated principal).
- action, object_type, object_id, occurred_at, correlation_id.
- policy_decision_id/version nullable.
- metadata containing safe redacted details or before/after hashes only.

Audit source registration, policy decision/revocation, ingestion request, attempt start/end/retry, cancellation, artifact restriction/deletion. Never write full source content, credentials, tokens or secret headers to audit.

## 5. State separation

Source lifecycle: DISCOVERED → REVIEW_REQUIRED → APPROVED; alternate REJECTED, UNAVAILABLE, ARCHIVED. Rights status is exclusively represented by policy decisions. Ingestion progress is exclusively represented by ingestion jobs. Artifact quality/retention is exclusively represented by artifact fields.

Job lifecycle: QUEUED → RUNNING → COMPLETED; alternate outcomes PARTIAL, FAILED, CANCELLED, BLOCKED_RIGHTS, UNAVAILABLE; WAITING_APPROVAL may return to QUEUED after approval. Invalid transitions are rejected by domain services and tested.

## 6. P1 API contracts

Prefix /api/v1.

- POST /sources: register source; store-only; returns source ID, canonical URI, source status and created flag.
- GET /sources/{id}: source metadata and current policy summary.
- GET /sources: bounded cursor pagination; stable ordering by (created_at, id); filters by type/status.
- GET /sources/{id}/policy-decisions: policy history.
- POST /sources/{id}/policy-decisions: create a new policy version/revocation.
- POST /sources/{id}/ingestions: queue an allowlisted job; require idempotency key; return job ID/status.
- GET /ingestions/{id}: job, attempts, timestamps, safe errors and artifact counts.
- GET /artifacts/{id} and GET /artifacts/{id}/segments: metadata and permitted content only; cursor pagination stable by (segment_index, id).

Separate status domains:
- HTTP errors: authentication/authorization, validation, not-found, conflict, rate-limit and server errors.
- Source status: discovery/review/availability lifecycle.
- Job status: queue/execution outcomes.
- Artifact processing status: valid/partial/invalid/unknown.
- Artifact retention status: active/restricted/delete-pending/deleted/expired.

Use a stable error envelope: code, message, safe details, correlation_id. A policy denial is HTTP 403; duplicate idempotency key with a different fingerprint is HTTP 409. Do not mix UNAUTHORIZED, STALE or ABSTAINED into every resource's status enum.

## 7. URI and fetch security

P1 registration is store-only; no DNS resolution or HTTP request occurs.

Allowed schemes are source-type-specific and initially limited to https/http where appropriate. Reject file:, ftp:, embedded credentials, unsupported schemes and local filesystem paths.

Any future remote-fetch adapter requires a separate security review/ADR and must:
- Use host allowlists or strict outbound policy.
- Resolve DNS and block loopback, private, link-local, multicast and reserved IP ranges.
- Re-check every redirect and DNS resolution to mitigate rebinding/redirect bypass.
- Restrict ports, response sizes, content types and request duration.
- Avoid forwarding internal credentials/cookies.
- Have tests for localhost/private IP, redirect-to-private, DNS changes, credential-bearing URLs and oversized responses.

No public URL fetcher is included in P1-A/B/C.

## 8. Authorization boundary

The inspected backend has no established user identity/RBAC system. For local-only P1:
- Use one configured development service identity for audit attribution.
- Bind the API to loopback/local development only; do not expose mutation endpoints to a network.
- Policy decision creation/revocation and ingestion mutation remain local development operations.
- A free-form reviewer string is audit attribution, not authorization.
- Production deployment is blocked until authentication, roles/scopes, reviewer identity and authorization tests are implemented.

## 9. Retention, revocation and deletion

- Every job stores the policy decision ID/version used at queue time.
- Re-check the latest policy immediately before restricted processing and before artifact/segment reads.
- A policy change while queued blocks the job until re-authorized under a new request/policy version.
- A policy change during processing stops work at a safe checkpoint and marks the result restricted/blocked.
- Artifact deletion is an idempotent workflow: mark DELETE_PENDING, remove the file under the configured storage root, verify absence, then mark DELETED.
- If file deletion fails, retain DELETE_PENDING, record a safe error and retry; do not claim deletion.
- Retain only minimal provenance/audit metadata that the applicable policy permits.
- Retention sweeps are local scheduled/manual operations in P1; no cloud scheduler dependency.

## 10. Initial adapter and worker scope

P1-A has no worker. P1-B introduces one simple PostgreSQL-backed local worker process; no broker.

P1-C first content path must use a user-provided local fixture/file or supplied timestamped transcript fixture. The first path may be a small PDF fixture only after selecting a parser compatible with Python 3.13 and Windows, or a supplied transcript fixture that avoids adding a parser dependency.

Validate file size, MIME/signature, extension consistency and storage-root confinement. Generate storage names server-side. Treat all imported content as untrusted data; never execute embedded instructions.

## 11. Migration and repository plan

Migrations are incremental; never modify/squash existing revisions.

Suggested order:
1. P1-A: sources, policy decisions and audit events.
2. P1-B: ingestion jobs, idempotency constraint and attempts/lease fields.
3. P1-C: content artifacts and segments.

Before each migration:
- Confirm actual Alembic head and test DB isolation.
- Review FK, unique/check constraints, indexes, deletion and supersession behaviour.
- Add new model imports to app.models.__init__.
- Register new routers in app.api.v1.router.
- Keep synchronous SQLAlchemy conventions.
- Verify upgrade/downgrade on the test DB and inspect generated SQL.
- Do not read .env or encrypted secret files.

## 12. Tests and acceptance gates

### P1-A tests
- Source URI validation, source-type-specific canonicalization and duplicate resolution.
- Source lifecycle transition validation.
- Append-only policy versions and unique (source_id, policy_version).
- Every operation denied unless policy + adapter capability + retention + approval all allow it.
- REFERENCE_ONLY does not permit content/transcript/excerpt storage by default.
- Audit event emitted for source and policy actions; payload redaction verified.
- Local-only mutation boundary documented and enforced in development configuration.

### P1-B tests
- Same scope/key/fingerprint returns same job.
- Same scope/key/different fingerprint returns 409.
- Concurrent duplicate submissions create one logical job.
- Atomic job claim prevents double processing.
- Lease heartbeat, expiry, abandoned attempt and recovery.
- Retryable vs non-retryable errors and retry exhaustion.
- Policy revocation while queued/running blocks restricted processing.

### P1-C tests
- Fixture import persists artifact and traceable segments.
- Full text/excerpt permissions independently enforced.
- Timestamp/page/section/offset fidelity; no fabricated locators.
- Hash verification and artifact revision history.
- Duplicate processing creates no duplicate logical artifact.
- Partial output is PARTIAL, not COMPLETED.
- Read denied after policy revocation/expiry.
- Deletion is idempotent; failed file deletion remains DELETE_PENDING.
- Path traversal, oversized file, mismatched MIME and unsafe archive rejection.

### P1 exit criteria
P1 is complete only when P1-A/B/C gates pass, migrations upgrade/downgrade cleanly, automated tests pass, traceability statuses are updated with evidence, and no market-data/TradingAgents boundary is crossed.

## 13. Implementation sequence and approval gate

1. Approve this v1.1 design baseline.
2. Implement P1-A only; review diff/migration/tests.
3. Verify P1-A acceptance and request separate approval for P1-B.
4. Implement P1-B; verify worker/idempotency/recovery tests and request separate approval for P1-C.
5. Implement P1-C fixture import; verify retention/security/locator tests.
6. Update traceability matrix only when evidence supports VERIFIED.

**This is a revised design document only. No source code, migrations, database records, dependencies or TradingAgents files were modified.**
