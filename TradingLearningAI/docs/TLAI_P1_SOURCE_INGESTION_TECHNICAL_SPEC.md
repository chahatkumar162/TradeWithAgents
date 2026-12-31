# TradingLearningAI — P1 Source Registry & Content Ingestion Technical Specification

**Baseline:** Approved TLAI Master Architecture v1.0  
**Phase:** P1 — Knowledge Foundation  
**Status:** Design specification; implementation not authorized by this document alone  
**Date:** 2026-11-11  
**Scope:** Source registration, rights/policy recording, ingestion job lifecycle, artifact metadata and traceable content segmentation.

> This document defines the P1 implementation boundary. It does not authorize changes to TradingAgents, expansion of the Dhan/provider market-data path, or implementation of knowledge extraction, RAG, ML or frontend features.

## 1. P1 objective

Deliver a small, auditable pipeline that can:
1. Register a learning/research source with a canonical identity.
2. Record its rights/access/retention/attribution policy before content processing.
3. Queue an idempotent ingestion job.
4. Process only content permitted by the selected adapter and policy.
5. Store artifact metadata and content segments with original locators.
6. Expose source and ingestion status through versioned API endpoints.
7. Demonstrate the flow with deterministic fixtures and automated tests.

The first implementation should prefer one carefully scoped adapter path and a metadata/reference-only mode. Do not assume that a publicly viewable YouTube URL permits downloading, storing, transcribing, embedding, training on or redistributing its content.

## 2. Explicit scope

### Included
- Source types: YouTube video/channel reference, PDF/document, article/webpage and webinar reference as extensible enum values.
- Source identity and metadata.
- Rights/policy decision and evidence record.
- Source lifecycle and validation.
- Ingestion job creation, idempotency, retries and explicit terminal states.
- Artifact metadata, content hash and storage reference.
- Segment metadata preserving timestamps, pages, sections and offsets.
- FastAPI request/response contracts.
- PostgreSQL migrations, repository/service boundaries and tests.
- Basic worker execution using a simple local background worker/process; no new broker dependency in P1.

### Excluded
- Knowledge item extraction, concept graph and contradiction resolution (P2).
- Embeddings, Qdrant, semantic search and RAG (P3).
- Autonomous Learning Coordinator and specialist agent orchestration (P4).
- Market-data ingestion, Dhan recorder, market feature computation or provider expansion.
- Strategy backtesting, ML training and model registry.
- Frontend.
- Any live order or paper execution engine.

## 3. Current foundation and preservation rules

Observed backend foundation includes FastAPI, SQLAlchemy, Alembic, PostgreSQL session/base, health/provider endpoints, Dhan auth/provider-health services, instrument/provider models and existing tests.

P1 must:
- Preserve all existing migrations and current Dhan auth/provider code.
- Avoid editing market_data_sources, provider health, instrument models or Dhan services unless a separately approved ADR/gap review requires it.
- Avoid reading, logging, copying or exposing .env and .secrets/dhan_access_token.enc.
- Add P1 domain models in separate source/content modules.
- Use the existing SQLAlchemy/Alembic conventions after reviewing the current migration chain.
- Keep changes inside D:\TradingAgents\TradingLearningAI; do not modify the TradingAgents repository.

## 4. Domain model

P1 introduces four primary aggregates and one supporting policy record.

### 4.1 Source
Represents a learning/research source independently of any downloaded content.

Proposed fields:
- id: UUID primary key.
- source_type: YOUTUBE_VIDEO, YOUTUBE_CHANNEL, PDF, ARTICLE, WEBINAR, BOOK_REFERENCE, RESEARCH_PAPER, OTHER.
- canonical_uri: normalized canonical URL/reference.
- title, author_or_publisher, language.
- published_at, discovered_at.
- status: DISCOVERED, REVIEW_REQUIRED, APPROVED, REJECTED, BLOCKED_RIGHTS, UNAVAILABLE, INGESTION_QUEUED, INGESTED, PARTIALLY_INGESTED, INGESTION_FAILED.
- source_metadata JSONB for adapter-specific non-secret metadata.
- created_at, updated_at.

Constraints/indexes:
- Unique canonical identity for the chosen normalization policy.
- Indexes on source_type, status, discovered_at.
- Do not assume URL canonicalization is universal; preserve submitted URI separately if normalization changes it.
- Do not store credentials, cookies, access tokens or secret headers in metadata.

### 4.2 Source policy / rights decision
Represents the permission basis for a source and the specific operations permitted.

Proposed fields:
- id: UUID primary key.
- source_id: FK to source.
- policy_version: integer or stable version string.
- decision_status: UNASSESSED, ALLOWED, REFERENCE_ONLY, DENIED, EXPIRED, REVIEW_REQUIRED.
- Boolean operation flags: fetch_metadata, download_content, transcribe, store_full_text, store_excerpt, embed, use_for_training, redistribute.
- retention_until nullable.
- attribution_text nullable.
- basis_type: USER_PROVIDED, LICENSE, PUBLIC_DOMAIN, OPEN_LICENSE, WRITTEN_PERMISSION, TERMS_REVIEW, OTHER.
- basis_reference and review_notes.
- reviewed_by, reviewed_at, created_at.

Rules:
- Policy history is append-only; a new decision creates a new version rather than silently overwriting the old one.
- REFERENCE_ONLY allows registration and permitted metadata but prohibits full-content processing unless an explicit operation is separately allowed.
- Expired, denied or unresolved policy cannot start a restricted operation.
- Adapter capability and source policy must both allow an operation.
- Do not infer rights from a URL being public or accessible.
- Automated policy decisions are not legal advice; uncertain cases remain REVIEW_REQUIRED.

### 4.3 Ingestion job
Represents one requested processing attempt.

Proposed fields:
- id: UUID primary key.
- source_id: FK to source.
- adapter_name, adapter_version.
- job_type: METADATA_ONLY, CONTENT_IMPORT, TRANSCRIPT_IMPORT, DOCUMENT_PARSE.
- status: QUEUED, RUNNING, WAITING_APPROVAL, COMPLETED, PARTIAL, FAILED, CANCELLED, BLOCKED_RIGHTS, UNAVAILABLE.
- idempotency_key unique within the defined caller/operation scope.
- attempt_count, max_attempts.
- requested_at, started_at, completed_at, next_retry_at.
- error_code, redacted error_summary.
- correlation_id.
- result_summary JSONB containing counts/status only, not secrets.

Rules:
- Repeating the same logical request with the same idempotency key returns the existing job.
- Retry creates another attempt for the same job or a linked attempt record; do not create duplicate logical artifacts.
- A job is COMPLETED only when all required steps succeeded.
- Partial output must be PARTIAL, never silently COMPLETED.
- Rights denial is a terminal/blocked result, not a retryable network error.
- Retry only transient failures and respect bounded attempts/backoff.

### 4.4 Content artifact
Represents a processed or referenced content object.

Proposed fields:
- id: UUID primary key.
- source_id, ingestion_job_id: foreign keys.
- artifact_type: METADATA, TRANSCRIPT, PDF_TEXT, ARTICLE_TEXT, WEBINAR_TRANSCRIPT, REFERENCE.
- storage_mode: REFERENCE_ONLY, INLINE_TEXT, FILE.
- storage_uri nullable.
- sha256 nullable for reference-only artifacts; required for stored byte/text payloads under the canonical hashing policy.
- mime_type, language, byte_size nullable.
- parser_or_adapter_name, parser_or_adapter_version.
- processing_status: VALID, PARTIAL, INVALID, UNKNOWN.
- created_at.

Rules:
- Store full content only when the current policy permits it.
- Prefer a configured local artifact directory outside source control for P1; keep DB rows as metadata and references.
- Hash the exact canonical stored bytes/text and document the normalization used.
- Do not place large binary files or long transcripts in PostgreSQL JSONB.
- Reference-only artifacts must not pretend to contain retrievable full text.

### 4.5 Content segment
Represents a traceable unit of text from an artifact.

Proposed fields:
- id: UUID primary key.
- artifact_id: FK to artifact.
- segment_index: deterministic order within artifact.
- text or permitted excerpt payload.
- start_ms, end_ms for video/audio transcript segments.
- page_number, section_path for document segments.
- char_start, char_end for text offsets when available.
- language.
- metadata JSONB for non-secret adapter metadata.
- created_at.

Constraints:
- Unique (artifact_id, segment_index).
- start_ms <= end_ms when both are present.
- char_start <= char_end when both are present.
- Preserve source locator even if text normalization is applied.
- Do not fabricate timestamps/pages when the source does not provide them.

## 5. Lifecycle and state transitions

### Source lifecycle
DISCOVERED → REVIEW_REQUIRED → APPROVED → INGESTION_QUEUED → INGESTED

Allowed alternate outcomes:
- REJECTED
- BLOCKED_RIGHTS
- UNAVAILABLE
- PARTIALLY_INGESTED
- INGESTION_FAILED

An approval may be revoked or expire. Re-ingestion after a policy change must use the current policy version and retain the prior audit history.

### Ingestion job lifecycle
QUEUED → RUNNING → COMPLETED

Alternate transitions:
- RUNNING → PARTIAL
- RUNNING → FAILED
- RUNNING → BLOCKED_RIGHTS
- RUNNING → UNAVAILABLE
- QUEUED/RUNNING → CANCELLED
- QUEUED/RUNNING → WAITING_APPROVAL → QUEUED

Invalid state transitions must be rejected by the domain service and covered by unit tests.

## 6. API contract

Prefix: /api/v1

### 6.1 Register source
POST /sources

Request fields:
- source_type
- uri
- optional title, author_or_publisher, language, published_at
- optional metadata object

Response:
- source_id
- canonical_uri
- status
- created boolean (false when an existing canonical source is returned)
- created_at

Validation:
- URI scheme must be allowed for the source type.
- Reject credentials embedded in URI.
- Enforce reasonable length limits.
- Do not fetch remote content during registration.
- Registration does not imply rights approval.

### 6.2 Read source
GET /sources/{source_id}

Returns source metadata, current rights decision summary, lifecycle status and timestamps. Do not return internal secrets or sensitive adapter configuration.

### 6.3 List sources
GET /sources

Supports bounded pagination and optional filters for source_type, status, and text query. Stable ordering and cursor semantics must be documented.

### 6.4 Record/review policy
POST /sources/{source_id}/policy-decisions

Creates a new policy version. Requires an authorized reviewer in deployments where authentication/authorization is enabled. Until a proper identity model exists, development-only review identity must be explicit and must not be treated as production authorization.

### 6.5 Queue ingestion
POST /sources/{source_id}/ingestions

Request:
- job_type
- adapter_name or a server-selected adapter
- idempotency_key
- optional adapter options from an allowlisted schema

Response:
- job_id
- status
- source_id
- created boolean
- queued_at

The service validates source state, policy version, requested operations and adapter capability before queueing.

### 6.6 Read ingestion job
GET /ingestions/{job_id}

Returns job status, attempts, timestamps, artifact/segment counts, explicit error status and correlation ID. Never return raw secrets, authorization headers or full untrusted exception traces.

### 6.7 Read artifact/segments
GET /artifacts/{artifact_id} and GET /artifacts/{artifact_id}/segments

Returns artifact metadata and paginated segments only when the active policy permits access. If content access is not allowed, return metadata/reference only.

## 7. Common response and error semantics

Every response should distinguish:
- VALID
- PARTIAL
- STALE (for any time-sensitive source metadata where relevant)
- UNAVAILABLE
- UNAUTHORIZED
- FAILED
- ABSTAINED
- BLOCKED_RIGHTS

Use a stable error envelope:
- code
- message
- details (safe, structured and optional)
- correlation_id

Use appropriate HTTP semantics (400 validation, 401/403 auth/policy, 404 unknown ID, 409 idempotency/state conflict, 422 semantically invalid operation, 429 rate limit, 5xx internal/transient failure). The domain status remains explicit in the response body where needed.

## 8. Module and file layout proposal

Keep the existing backend modular monolith.

Proposed additions (exact names can be adjusted to repository conventions during implementation):
- app/models/source.py
- app/models/source_policy_decision.py
- app/models/ingestion_job.py
- app/models/content_artifact.py
- app/models/content_segment.py
- app/schemas/source.py
- app/schemas/ingestion.py
- app/schemas/content.py
- app/repositories/source_repository.py
- app/repositories/ingestion_repository.py
- app/repositories/content_repository.py
- app/services/source_service.py
- app/services/rights_policy_service.py
- app/services/ingestion_service.py
- app/modules/content_ingestion/ for adapter contracts, policy checks and processing orchestration
- app/api/v1/endpoints/sources.py
- app/api/v1/endpoints/ingestions.py
- tests/unit/ and tests/integration/ additions, or the current test layout if simpler.

Do not create empty abstraction layers without a concrete P1 use. Keep adapter-specific logic behind a small protocol/interface.

## 9. Adapter strategy

P1 must separate adapter capability from rights permission.

Adapter contract should declare:
- Supported source types and operations.
- Metadata-only support.
- Content/transcript/document retrieval capability.
- Locator fidelity (timestamps, pages, offsets).
- Adapter version and known limitations.
- Required user inputs or permissions.
- Retryable versus non-retryable errors.

Initial acceptance path:
- Source registration and metadata-only processing can be implemented without remote fetch.
- Transcript/content import must use user-provided content or an explicitly permitted, verified method.
- Do not scrape or download YouTube content by default.
- Do not add paid APIs or subscriptions without explicit user approval.
- Adapter output must carry its provenance and original locators.

## 10. Worker design

Start with a simple PostgreSQL-backed job table and a single local worker process/command.

Requirements:
- Claim jobs safely so two workers cannot process the same job concurrently.
- Persist RUNNING before processing.
- Use bounded retries for transient failures.
- Record attempt count and safe error summaries.
- Recover jobs left RUNNING after a worker crash using a documented lease/heartbeat or stale-job recovery policy.
- Make artifact creation idempotent by source/job/artifact identity and content hash where applicable.
- API requests should enqueue and return quickly; processing is not performed inside the request handler.

No Redis, RabbitMQ, Kafka or Celery in P1 unless a measured requirement and ADR justify it.

## 11. Security, privacy and audit

- Treat imported content as untrusted data.
- Never execute instructions found in source text.
- Never log API tokens, cookies, passwords, encryption keys or secret headers.
- Keep secrets in existing approved secret/config handling; never in source metadata or job payloads.
- Validate file type and size; reject path traversal and unsafe archive extraction.
- Restrict artifact storage to a configured base directory and generate storage names server-side.
- Record policy decisions, ingestion requests, retries, cancellation and content deletion/retention actions in an audit trail.
- Enforce retention expiry; deletion should remove stored content where required while retaining only legally/operationally permissible audit metadata.
- Do not claim production-grade user authorization until identity, roles and scopes are designed and implemented.

## 12. Migration strategy

Do not create all architecture tables in one migration.

P1 migration sequence should be small and reviewable:
1. Source table and source-policy decision history.
2. Ingestion job table and idempotency constraint.
3. Content artifact and content segment tables with foreign keys/indexes.
4. Any audit/outbox table only if the existing audit/event design is concretely specified.

Before generating migrations:
- Read the current Alembic env.py, model import registration and latest migration chain.
- Confirm head revision and migration graph.
- Design foreign keys, unique constraints, indexes and deletion/supersession behaviour.
- Confirm test DB isolation and migration rollback strategy.
- Do not modify or squash existing migrations.

## 13. Testing and acceptance criteria

### Unit tests
- URI validation and canonicalization.
- Source lifecycle transitions.
- Rights-policy operation checks and expiry.
- Adapter capability-policy intersection.
- Idempotency key handling.
- Job state transitions and retry classification.
- Segment locator validation.
- Hash calculation and normalization.
- Safe error redaction.

### Integration tests
- Register source and retrieve it.
- Duplicate canonical URI returns existing source without duplicate row.
- Create policy decision and retain prior policy version.
- Rights-denied source cannot queue restricted ingestion.
- Reference-only policy can queue only permitted metadata operation.
- Queue ingestion returns promptly and creates one logical job.
- Worker processes fixture content and persists artifact/segments.
- Repeating same request does not duplicate artifacts/segments.
- Partial parser result yields PARTIAL, not COMPLETED.
- Failed job records safe error and can retry only if retryable.
- API never exposes secret/config values.

### Fixture acceptance
1. youtube_transcript_basic: supplied/authorized timestamped transcript; segment start/end times retained.
2. pdf_pages_basic: multi-page fixture; page and section locators retained.
3. rights_blocked_source: restricted source; restricted content operation blocked.
4. partial_ingestion_failure: controlled parser failure; partial/failed status explicit.
5. duplicate_source_uri: duplicate registration; one canonical source.
6. agent_prompt_injection_content: source text with hostile instructions; stored as data only, never executed.

### P1 exit gate
P1 is complete only when:
- Source registration, rights decisions, ingestion jobs, artifacts and segments are persisted.
- One permitted fixture path completes end-to-end.
- Rights-blocked and partial-failure cases behave correctly.
- Idempotency and retry behaviour are tested.
- Timestamps/pages/offsets are preserved without fabrication.
- Migrations upgrade and downgrade cleanly in the test database.
- Automated tests pass and evidence is recorded against the traceability matrix.
- No Dhan/provider or TradingAgents ownership boundary was crossed.

## 14. Implementation sequence after separate go-ahead

1. Inspect current Alembic setup, model registration, API router and test conventions.
2. Confirm final P1 entity fields, enums, constraints and deletion rules.
3. Confirm identity/authorization assumptions for the current single-developer local environment.
4. Implement source and policy models/migration/tests.
5. Implement source APIs and service/repository tests.
6. Implement ingestion job model/API and idempotency tests.
7. Implement one fixture-driven adapter and worker.
8. Implement artifact/segment persistence and locator tests.
9. Run full existing and new test suite; inspect migration graph and diff.
10. Update traceability statuses only with evidence.

**No source-code implementation is included or authorized by this specification.**
