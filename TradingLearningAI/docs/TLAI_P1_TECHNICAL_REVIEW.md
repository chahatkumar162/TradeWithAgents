# TradingLearningAI — P1 Technical Specification Review

**Review date:** 2026-11-11  
**Reviewed:** docs/TLAI_P1_SOURCE_INGESTION_TECHNICAL_SPEC.md  
**Baseline:** Approved TLAI Master Architecture v1.0 and P0 freeze  
**Outcome:** Direction approved; revise the design details below before implementation planning is frozen.  
**Code/database changes:** None.

## 1. Executive assessment

The P1 scope is correctly limited to source registration, rights/policy decisions, ingestion jobs, artifacts and traceable segments. It preserves the modular-monolith direction, avoids expanding the Dhan/provider path, defers Qdrant/Redis/frontend, and keeps content extraction and RAG in later phases.

The existing backend is a suitable foundation: FastAPI router, SQLAlchemy declarative base, PostgreSQL session, Alembic environment and model-registration import are present. The API router currently includes health, providers and Dhan auth. app.models.__init__ explicitly imports current models; new models must be added there for Alembic metadata autogeneration to discover them. The Alembic environment imports app.models and uses Base.metadata.

The current specification is not yet sufficiently precise in several areas that affect data integrity, permissions and worker correctness. Resolve these before writing migrations or implementation code.

## 2. Findings and required design decisions

### P1-RV-01 — Separate source review state from ingestion state
**Severity:** High

The proposed Source status combines independent concepts: source discovery/review, rights blocking, availability and ingestion progress. This can create invalid or ambiguous transitions (for example, a source that is already INGESTED but later has a new ingestion queued).

**Required change:**
- Keep source_status for source lifecycle/review, e.g. DISCOVERED, REVIEW_REQUIRED, APPROVED, REJECTED, UNAVAILABLE, ARCHIVED.
- Keep ingestion lifecycle exclusively on ingestion_jobs.
- Derive or separately record latest-ingestion summary rather than making ingestion state the source's core lifecycle.
- Rights status remains in the append-only policy decision record.

### P1-RV-02 — Make rights policy an explicit operation matrix
**Severity:** Critical

REFERENCE_ONLY currently appears alongside Boolean operation flags, but the rule says explicit operation flags may still allow operations. This is ambiguous. It is also unclear whether storing transcript segments is governed by store_full_text or store_excerpt.

**Required change:**
- Define policy evaluation as the intersection of: current policy decision, operation-specific permission, adapter capability, retention validity and any required approval.
- Make REFERENCE_ONLY a decision profile with explicit allowed operations, not a bypass or an implicit blanket rule.
- Define exactly which permission gates each operation: metadata fetch, content fetch, transcription, full-text storage, excerpt/segment storage, embedding, training use and redistribution.
- Store the policy decision ID/version used by every ingestion job and artifact.
- Define what happens to already stored artifacts when permission is revoked or expires (block access immediately; retention/deletion workflow according to policy).

### P1-RV-03 — Define idempotency scope and concurrency behaviour
**Severity:** Critical

The spec says the idempotency key is unique within a caller/operation scope but does not define the caller identity or database constraint. A globally unique key may cause unrelated users/operations to collide; a non-unique key may permit duplicate jobs.

**Required change:**
- Define the key scope now, even if local development initially has one service principal.
- Persist a deterministic request fingerprint (source ID, job type, adapter/version, policy version and normalized options).
- Same scope + same key + same fingerprint returns the existing job.
- Same scope + same key + different fingerprint returns HTTP 409.
- Enforce this with a database unique constraint, not only an application pre-check.
- Specify transaction handling for concurrent duplicate requests.

### P1-RV-04 — Model job attempts and worker leases explicitly
**Severity:** Critical

attempt_count on a single job is not enough to explain retries, worker crashes or which attempt produced an artifact. The requirement for lease/heartbeat recovery is not translated into fields or claim semantics.

**Required change:**
- Add an ingestion_job_attempts table (or equivalent durable attempt records) with attempt number, worker ID, started/heartbeat/finished timestamps, outcome, safe error code and retry decision.
- Add locked_by, lease_expires_at or an equivalent claim/lease mechanism to the job.
- Specify atomic claim semantics (e.g. transaction with row locking / skip-locked semantics supported by PostgreSQL).
- A worker may only complete a job while it owns a valid lease.
- Define stale-running recovery and max-attempt terminal behaviour.
- Link artifacts to the attempt that produced them, while retaining the logical job link.

### P1-RV-05 — Add SSRF and local-file protections to URI handling
**Severity:** Critical

The spec validates URI scheme and embedded credentials, but a future metadata/content adapter that fetches arbitrary URLs can be abused to access localhost, private network services, cloud metadata endpoints or local files.

**Required change:**
- Default P1 source registration to store-only; it must not fetch remote URLs.
- Before enabling any remote-fetch adapter, require host allowlists or a strict outbound-fetch policy, block loopback/private/link-local/reserved IP ranges after DNS resolution, re-check redirects, restrict ports and enforce response-size/time limits.
- Reject file:, ftp: and unsupported schemes.
- Prevent local filesystem path input from being interpreted as a URL or artifact path.
- Add tests for localhost, private IP, DNS rebinding/redirect-to-private, credential-bearing URLs and oversized responses.

### P1-RV-06 — Clarify artifact/segment content and policy enforcement
**Severity:** High

The artifact model supports REFERENCE_ONLY, INLINE_TEXT and FILE, but the segment model always proposes a text field. The policy separately distinguishes full text and excerpts, but segment storage can itself retain content.

**Required change:**
- Define whether segments may store full text, excerpts, or only offsets/references.
- Enforce the relevant permission before segment creation and on every read.
- Add explicit content-retention/deletion state and artifact storage checksum semantics.
- Clarify whether a segment belongs to a particular artifact revision/version and how reprocessing avoids overwriting historical evidence.
- Do not persist text for a reference-only artifact.

### P1-RV-07 — Define source identity and URI normalization contract
**Severity:** High

Canonical URI and uniqueness are underspecified. Different URL forms may refer to the same content, while aggressive normalization can merge distinct resources or discard meaningful query parameters.

**Required change:**
- Store both submitted_uri and canonical_uri.
- Define canonicalization separately per source type/adapter.
- Use a documented uniqueness key, likely source type + canonical URI, after confirming cross-type identity requirements.
- Preserve source-native stable identifiers (e.g. provider/video ID) when available.
- Do not remove query parameters unless the adapter contract explicitly identifies them as tracking-only.
- Add normalization and duplicate-resolution fixtures.

### P1-RV-08 — Make audit and policy history implementable
**Severity:** High

The spec requires audit of policy decisions, ingestion, retries, cancellation and deletion, but says an audit/outbox table may be added only if later specified. This leaves a mandatory requirement without an owner or persistence contract.

**Required change:**
- P1 must include a minimal append-only audit table or explicitly reuse a verified existing audit service (none was identified in the inspected backend tree).
- Record actor/service identity, action, object type/ID, timestamp, correlation ID, policy version and safe before/after metadata or hashes.
- Define append-only policy decision uniqueness (source_id, policy_version) and reviewer identity semantics.
- Do not log source full text or secrets in audit payloads.

### P1-RV-09 — Define authorization boundary for local development
**Severity:** High

The spec mentions an authorized reviewer but the current backend inspection shows no identity/role/scope system. A free-form reviewed_by field is not authorization.

**Required change:**
- For local P1, explicitly use one configured development service identity and disable remote exposure; document that this is not production-grade authorization.
- Do not expose policy-decision or content-ingestion mutation endpoints publicly without authentication.
- Keep actor identity in the audit trail.
- Production authentication/RBAC is a separate gate before network deployment.

### P1-RV-10 — Clarify API response and pagination semantics
**Severity:** Medium

The spec lists VALID, PARTIAL, STALE, UNAVAILABLE, UNAUTHORIZED, FAILED, ABSTAINED, BLOCKED_RIGHTS as if all are response states. These mix data quality, execution outcome and authorization.

**Required change:**
- Separate HTTP error semantics, job lifecycle status, artifact quality status and source availability.
- Define one stable response envelope and use a typed status appropriate to each resource.
- Specify cursor fields and stable ordering (e.g. created_at + id) for source/job/segment pagination.
- Define whether a source read returns current policy summary only or full policy history via a separate endpoint.

### P1-RV-11 — Clarify retention, revocation and deletion behaviour
**Severity:** High

The spec mentions expiry and deletion but does not define when the worker checks retention, whether policy changes affect already queued jobs, or how stored artifact deletion is tracked.

**Required change:**
- Queue job with policy decision ID/version; re-check current policy immediately before restricted processing and before publication/read.
- If policy is revoked while queued/running, block/cancel safely and record the decision.
- Add deletion/retention status and audit evidence; ensure file deletion and DB metadata update are recoverable/idempotent.
- Define what minimal provenance metadata may remain after content deletion.

### P1-RV-12 — Keep adapter and worker scope small
**Severity:** Medium

The proposed first implementation includes a worker, generic adapter protocol, multiple source types and several content formats. With the current local resource constraints, a broad generic ingestion framework could become premature abstraction.

**Required change:**
- P1 vertical slice should begin with source registration + manual policy decision + user-provided fixture/file import only.
- Start with one local PDF fixture or supplied timestamped transcript fixture; do not enable public YouTube fetching in the first slice.
- Add only the adapter protocol fields required by that first adapter.
- Prove end-to-end persistence and rights checks before adding additional adapters.

## 3. Repository-specific implementation notes

1. backend/app/models/__init__.py explicitly imports models. Every new SQLAlchemy model must be registered there so Base.metadata sees it in Alembic.
2. backend/alembic/env.py imports app.models and sets target_metadata = Base.metadata; this convention should be preserved.
3. backend/app/api/v1/router.py manually includes endpoint routers. New source/ingestion routers must be explicitly registered there.
4. backend/app/main.py mounts the API router under the configured /api/v1 prefix.
5. backend/app/db/session.py provides a synchronous SQLAlchemy session. A simple synchronous worker/service is consistent with the current stack; avoid introducing async DB architecture just for P1.
6. Existing migrations form a revision chain. Add new revisions after the actual current head; do not edit or squash existing migration files.
7. The current backend tree has no identified audit subsystem, no source-ingestion models and no job worker. Treat these as new capabilities, not existing services.
8. The current pyproject.toml does not declare a dedicated PDF parsing library. Select one only after fixture and environment testing; do not add a dependency without verifying Python 3.13 and Windows compatibility.

## 4. Recommended P1 vertical-slice order

To reduce risk, split P1 into controlled increments:

### P1-A — Source registry and rights policy
- Source registration and retrieval.
- Submitted/canonical URI handling.
- Append-only policy decisions and operation matrix.
- Minimal audit records.
- No remote fetch, no worker, no content extraction.
- Tests for identity, policy, audit and denied operations.

### P1-B — Ingestion job foundation
- Job record, request fingerprint and scoped idempotency.
- Policy version snapshot.
- Durable attempt/lease model.
- Queue/status API and one local worker command.
- Tests for duplicate requests, conflicts, claim locking, crash recovery and retry exhaustion.

### P1-C — Artifact and segment persistence
- One user-provided fixture import path.
- Artifact storage metadata/checksum and segment locator fields.
- Rights enforcement at write/read.
- Partial/failed result semantics.
- Tests for timestamps/pages/offsets, duplicate processing, retention and deletion.

Only after P1-A/B/C pass should additional adapters or external fetching be considered.

## 5. Review decision

**Approved directionally, not ready for implementation freeze.**

The P1 technical specification should be revised to incorporate the Critical and High findings before final sign-off. The most important decisions are:
1. Separate source lifecycle from ingestion lifecycle.
2. Make rights permissions operation-specific and version-bound.
3. Define scoped idempotency and durable job attempts/leases.
4. Protect any future URL fetcher against SSRF.
5. Make audit, authorization, retention and deletion behaviour concrete.
6. Start with a local/user-provided fixture path rather than public remote scraping.

No code, migrations, database records or TradingAgents files were modified during this review.
