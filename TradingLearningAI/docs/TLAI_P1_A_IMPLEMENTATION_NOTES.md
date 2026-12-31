# TradingLearningAI P1-A Implementation Notes

**Baseline:** Approved P1 technical specification v1.1  
**Scope:** Source registry + rights policy + append-only audit  
**Status:** P1-A implementation and reported regression verification complete; scope frozen  
**Verification date:** 2026-11-11

## 1. Delivered scope

- PostgreSQL models for learning sources, immutable policy decisions and audit events.
- Store-only HTTP(S) source registration; no DNS lookup, remote fetch, worker or content extraction.
- Conservative canonical URI normalization: preserves meaningful query parameters and removes only an explicit tracking-parameter allowlist.
- Rejection of embedded URL credentials, credential-bearing query parameters and nested credential-like metadata keys.
- Rejection of obvious local/internal hostnames and non-public literal IP addresses at registration.
- Operation-specific policy schema and fail-closed runtime policy evaluation.
- REFERENCE_ONLY permits metadata retrieval only; schema validation and runtime evaluation both enforce this.
- Policy version allocation serialized with a PostgreSQL source-row lock; unique (source_id, policy_version) remains the database integrity guard.
- Concurrent duplicate source registration recovers from the unique-identity conflict and returns the existing source without a duplicate registration audit event.
- Source registration, retrieval, cursor-paginated listing and policy history/create API endpoints.
- Append-only policy and audit history enforced by PostgreSQL triggers.
- Mutation endpoints disabled by default. Mutations require development environment, explicit TLAI_SOURCE_REGISTRY_MUTATIONS_ENABLED=true and a loopback request peer.
- Audit actor is sourced from configured TLAI_SOURCE_REGISTRY_ACTOR_ID, not a caller-supplied reviewer identity.

## 2. Files in P1-A scope

- backend/app/models/learning_source.py
- backend/app/models/__init__.py
- backend/app/schemas/source.py
- backend/app/services/source_registry_service.py
- backend/app/api/v1/endpoints/sources.py
- backend/app/api/v1/router.py
- backend/app/core/config.py
- backend/alembic/versions/a71c9e2f4b10_add_learning_source_registry_p1a.py
- backend/tests/test_source_registry_unit.py
- backend/tests/test_source_registry_api.py

## 3. Migration

- Revision: a71c9e2f4b10
- Down revision: 5ddb440c52af
- Creates learning_sources, source_policy_decisions and source_audit_events, their indexes/constraints, and append-only triggers for policy/audit history.
- Existing migration files were not modified.
- Isolated test database was downgraded to 5ddb440c52af and upgraded back to a71c9e2f4b10 (head); schema and trigger presence were inspected.
- No production database migration is authorized or implied by this record.

## 4. Verification record

The user reported that all final validation commands passed after the last Ruff formatting correction.

- Targeted Ruff check covering the P1-A migration, implementation files and related tests: passed.
- Targeted source-registry unit and API tests: passed.
- Full backend pytest suite: passed (44 passed, 1 warning in the previously reported run).
- Isolated PostgreSQL migration downgrade/upgrade: passed.
- Alembic current revision after upgrade: a71c9e2f4b10 (head).
- Schema inspection confirmed the three P1-A tables, expected indexes and append-only policy/audit triggers.
- Concurrency tests cover duplicate source registration and sequential policy version allocation.
- API tests cover unsafe URL rejection and non-loopback mutation rejection.

The test warning previously reported was a Starlette deprecation warning concerning httpx integration with TestClient; it was non-failing. Re-run tests against the current checkout before relying on this evidence after any subsequent code changes.

## 5. Configuration and operational boundary

Defaults:
- TLAI_SOURCE_REGISTRY_MUTATIONS_ENABLED=false
- TLAI_SOURCE_REGISTRY_ACTOR_ID=local-development-service
- TLAI_ENVIRONMENT=development (existing environment setting)

For local development mutations, explicitly set:
- TLAI_ENVIRONMENT=development
- TLAI_SOURCE_REGISTRY_MUTATIONS_ENABLED=true

Keep the development server bound to 127.0.0.1. Do not expose this API to a network or put it behind a network-accessible reverse proxy. The loopback peer check is defense-in-depth, not production authentication or RBAC.

## 6. Known limitations and deferred controls

- Registration is store-only. It does not resolve DNS or fetch URLs.
- Hostname checks do not prevent a hostname from resolving to a private address. Any future fetcher must validate every resolved address at connection time, revalidate redirects, defend against DNS rebinding/SSRF, and enforce outbound allowlists, response-size and timeout limits.
- URI canonicalization is intentionally conservative. Source-specific/native-ID identity rules may require an adapter-specific ADR.
- Production deployment remains blocked until authentication, roles/scopes, reviewer identity and authorization tests exist.
- This phase does not implement ingestion jobs, workers, artifacts, segments, content extraction, embeddings or training-data ingestion.

## 7. Freeze decision and next approval gate

**P1-A is accepted as complete and frozen within the scope above.** No further P1-A feature expansion is implied.

P1-B remains unapproved and unimplemented. Its design review must address scoped idempotency and request fingerprints, durable job attempts, worker leases/atomic claims, retry and recovery semantics, policy-version snapshots/rechecks, audit coverage and operational boundaries. P1-B coding requires separate explicit user approval.

P1-C remains unapproved and unimplemented. No public source scraping or remote content fetching is authorized by this P1-A completion.
