# TLAI Architecture v1.0 — P0 Review Notes

**Review date:** 2026-11-11  
**Reviewed document:** docs/TLAI_MASTER_ARCHITECTURE_v1.0.md  
**Review scope:** Internal consistency, ownership boundaries, implementation readiness and risks  
**Review outcome:** Suitable as the target architecture baseline after the clarifications below. Not yet an implementation-ready physical database/API specification.

## 1. Review summary

The blueprint correctly captures the agreed system boundary:
- TLAI owns learning, education ingestion, knowledge, research, ML and intelligence publication.
- TradingAgents remains separately owned; no source-code imports or direct database access.
- Market-data reuse is preferred; new connectors require a documented capability gap.
- TLAI's agents are independent; future remote invocation uses explicit authenticated/versioned contracts.
- ML, LLM reasoning and deterministic risk enforcement remain separate.
- Live order execution is out of scope.
- Validation includes historical, anchored/rolling walk-forward, OOS, forward, paper (when genuinely available) and robustness testing.

No architectural reversal is recommended.

## 2. Clarifications required before implementation

### R1 — Distinguish paper-trading intelligence from paper execution
The phrase “paper-trading intelligence” describes research/analysis support only. TLAI does not own or execute a paper-trading engine in the current plan. It may consume verified hypothetical fills/outcomes from the system that owns paper execution. Keep this distinction in module names, APIs and UI.

**Disposition:** Clarification; no new engine.

### R2 — Treat the ER model as conceptual, not final DDL
The current ER diagram and table catalogue define the domain, but do not yet constitute migration-ready schema. During P1/P2/P5/P6, specify:
- Full foreign keys, deletion/supersession behaviour and uniqueness constraints.
- Tenant/user/service-principal and role/scope model appropriate to the actual deployment.
- Source rights/permission evidence and policy-version history.
- Dataset snapshot row/schema manifests, data revision policy and immutable checksums.
- Experiment fold/split records and protocol version.
- Prediction idempotency and outcome-resolution/revision rules.
- Model artifact retention, signatures/checksums and promotion history.

Do not create every table in one initial migration. Deliver schema incrementally with its module.

**Disposition:** Phase-specific design gate.

### R3 — Hold expansion of the existing Dhan/provider path pending ownership review
The current backend has Dhan authentication and provider-health foundations. Their presence does not authorize building a second canonical market-data ingestion path. Preserve the existing code and migrations; before expanding it, document whether it is strictly for auth diagnostics, an approved standalone/gap adapter, or a future integration boundary.

**Disposition:** No deletion or refactor now; review before feature expansion.

### R4 — Define rights/access rules per content adapter
“Permitted source” must be operationally defined for each ingestion method. A public URL or accessible transcript does not automatically grant permission to download, store, transcribe, embed, train on or redistribute the full content. Each adapter needs its own access/retention/attribution rules and must support metadata/reference-only mode where required.

**Disposition:** Required before enabling each adapter.

### R5 — Make abstention and freshness first-class API outcomes
A consumer must be able to distinguish valid, partial, stale, unavailable, unauthorized, failed and abstained results. Do not represent missing provider data as empty-but-valid data, zero values or generated estimates.

**Disposition:** Required in shared response schemas before data-consuming workflows.

### R6 — Do not overbuild infrastructure in P0
The current workstation has limited reported RAM. Begin with FastAPI, PostgreSQL and a simple background worker. Add Qdrant, Redis, a message broker, object storage service or GPU only after a measured requirement and an ADR.

**Disposition:** Accepted implementation constraint.

## 3. P0 completion checklist

- [ ] User approves the v1.0 target architecture and ownership boundary.
- [ ] Record this review as accepted; keep v0.1 and v1.0 history.
- [ ] Create ADR index and use append-only decision records for future changes.
- [ ] Freeze module ownership and explicit non-goals.
- [ ] Confirm no TradingAgents repository edits or direct DB access are in scope.
- [ ] Confirm no TLAI live order execution or paper engine is in scope.
- [ ] Confirm current Dhan/provider code is preserved but not expanded without R3 review.
- [ ] Create a requirements-to-module-to-test traceability matrix before P1 coding.
- [ ] For each phase, write detailed physical schema/API and acceptance criteria immediately before implementation.

## 4. Recommendation

Approve v1.0 as the **target architecture baseline**, with this review note attached. Do not describe it as a fully frozen physical schema or promise that every future endpoint/table is final. The next engineering artifact should be a P0 requirements and acceptance traceability matrix, followed by a P1 vertical-slice technical specification. No source-code changes are required to complete this review.
