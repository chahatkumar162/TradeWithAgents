# TradingLearningAI — Requirements-to-Module-to-Test Traceability Matrix

**Baseline:** TLAI Master Architecture v1.0 (approved)  
**P0 status:** Frozen on 2026-11-11  
**Purpose:** Map each requirement to an owner, phase, deliverable and acceptance test.

> PLANNED means not implemented. VERIFIED requires implementation and recorded test evidence. This matrix does not claim planned modules already exist.

## 1. Traceability matrix

| ID | Requirement | Owning module | Phase | Verification / acceptance |
|---|---|---|---|---|
| GOV-001 | TLAI and TradingAgents remain independent repositories/deployment boundaries | Architecture governance | P0/P8 | Repository boundary review; no direct imports |
| GOV-002 | No direct cross-database reads/writes | Integration governance | P0/P8 | Contract tests confirm API/event boundary |
| GOV-003 | No live order execution in TLAI | API/workflow governance | All | Endpoint and permission inventory; negative authorization test |
| GOV-004 | No assumed TLAI paper-execution engine | Outcome integration | P5/P7 | Paper outcome ingestion blocked without verified owner contract |
| GOV-005 | New market-data adapter requires approved capability-gap record | Market-data adapter | P5/P8 | Adapter activation rejected without approval |
| GOV-006 | Agent actions enforce permissions, budgets and approvals | Coordinator / Agent Gateway | P4/P8 | Unauthorized action, budget exhaustion and approval tests |
| SRC-001 | Register sources with stable identity and metadata | Source Registry | P1 | CRUD, canonical URI deduplication |
| SRC-002 | Record rights, access, retention and attribution policy | Source Registry | P1 | Ingestion denied for unresolved/disallowed rights |
| SRC-003 | Source lifecycle is explicit and auditable | Source Registry | P1 | Invalid state transitions rejected; audit event created |
| ING-001 | Ingestion jobs are idempotent and retryable | Ingestion Orchestrator | P1 | Duplicate idempotency key creates one logical job |
| ING-002 | Store permitted artifact reference, hash and parser version | Artifact Store | P1 | Fixture verifies URI, hash, MIME and parser version |
| ING-003 | Preserve video timestamps and document page/section/offsets | Parser / Segmenter | P1 | Golden YouTube/PDF fixtures assert locators |
| ING-004 | Partial/failed ingestion is visible, never marked complete | Ingestion Orchestrator | P1 | Failure/partial fixture verifies status and retry |
| KNO-001 | Extract concepts, claims, setups and rules as structured candidates | Knowledge Extraction | P2 | Golden-set schema and extraction tests |
| KNO-002 | Every promoted knowledge item links to source evidence | Knowledge Curator | P2 | Promotion rejected without valid evidence references |
| KNO-003 | Distinguish source claims, facts, measured results, model inference, opinions and outcomes | Knowledge Domain Model | P2 | Epistemic-type validation tests |
| KNO-004 | Contradictions and superseded knowledge retain history | Knowledge Graph / Curator | P2 | Contradiction and supersession tests; no destructive overwrite |
| RET-001 | Retrieval returns source/segment references and epistemic/review status | Retrieval / RAG | P3 | Retrieval contract validates citations and metadata |
| RET-002 | Vector index is not the source of truth | Retrieval Adapter | P3 | Index rebuilds from authoritative PostgreSQL records |
| RET-003 | Similarity score is not presented as truth/probability | Retrieval / API | P3 | Response schema and wording tests |
| MEM-001 | Separate episodic, semantic, procedural and performance memory | Memory Manager | P3/P7 | Category validation and retrieval tests |
| MEM-002 | Unverified claims cannot be promoted to trusted memory | Memory Manager / Approval | P3/P7 | Promotion gate rejects unreviewed claims |
| ORC-001 | Coordinator decomposes work into bounded steps | Learning Coordinator | P4 | Workflow integration test verifies plan/stage order |
| ORC-002 | Store workflow inputs, outputs, versions, errors, budgets and correlation IDs | Workflow / Agent Run Store | P4 | Persist-and-reload lineage test |
| ORC-003 | Support completed, failed, cancelled, needs-approval and abstained states | Workflow State Machine | P4 | State transition tests for every state |
| ORC-004 | Validate structured agent output before use/persistence | Agent Contract Validator | P4 | Malformed output rejected and logged |
| RSH-001 | Convert ideas into falsifiable hypotheses with exact rules and horizon | Strategy Research | P5 | Completeness validator rejects missing rules/target/horizon |
| RSH-002 | Deterministic metrics/backtests include explicit cost assumptions | Statistical Research | P5 | Golden calculation fixtures and independent recomputation |
| RSH-003 | Research retains dataset, code, config and protocol lineage | Experiment Registry | P5 | Reproducibility manifest comparison |
| DAT-001 | Consume market data only through approved versioned products | Market Data Adapter | P5/P8 | Contract tests reject undocumented schema/source |
| DAT-002 | Track source, freshness, completeness, quality and timestamps | Data Quality / Snapshot Builder | P5 | Stale, missing, duplicate and out-of-order fixtures |
| DAT-003 | No silent provider switching or source mixing | Snapshot Builder | P5 | Mixed-provider fixture rejected absent explicit policy |
| DAT-004 | Research snapshots are immutable and checksummed | Dataset Manifest / Artifact Store | P5 | Checksum and mutation-detection tests |
| PIT-001 | Distinguish event, receive, ingest, publish, available and as-of times | Data Contract / Dataset Builder | P5/P6 | Timestamp contract and point-in-time fixtures |
| PIT-002 | Inputs must have been available by simulated decision time | Dataset Builder / Evaluation | P5/P6 | Automated future-data leakage test |
| ML-001 | Version feature formulas, inputs, units and availability lag | Feature Registry | P6 | Feature schema/version tests |
| ML-002 | Define label horizon, event ordering, costs and missing outcome policy | Label Registry | P6 | Label fixtures including same-bar ambiguity |
| ML-003 | Time-aware splits are reproducible | Dataset Splitter | P6 | Split manifest tests; no default random shuffle |
| ML-004 | Compare baselines before advanced model families | Experiment Orchestrator | P6 | Advanced candidate stage requires baseline result |
| ML-005 | Link model artifact to code/data/features/labels/config | Training / Model Registry | P6 | Artifact lineage completeness test |
| ML-006 | Probability requires calibration evidence and target/horizon definition | Calibration / Inference | P6 | Calibration report and API contract; uncalibrated score not called probability |
| ML-007 | Model promotion requires independent evaluation and human approval | Evaluation / Governance | P6 | Promotion rejected without evaluation and approver |
| ML-008 | Prediction stores model version and input as-of time | Inference / Prediction Ledger | P6 | Prediction lineage persistence/retrieval tests |
| EVA-001 | Historical backtests include realistic costs and assumptions | Evaluation Framework | P5/P6 | Backtest fixtures and cost sensitivity |
| EVA-002 | Support anchored and rolling walk-forward tests | Evaluation Framework | P6 | Fold-generation tests and complete reports |
| EVA-003 | OOS and forward periods remain unseen during selection | Evaluation Governance | P6 | Locked-period access/tuning audit |
| EVA-004 | Robustness covers regimes, sensitivity, stability and ablation | Evaluation Framework | P6 | Required robustness report sections |
| EVA-005 | Audit leakage, survivorship, timestamps and data quality | Data Quality / Evaluation | P5/P6 | Negative fixtures and audit reports |
| EVA-006 | Paper evaluation only after live data and paper workflow are verified | Outcome Integration | P7 | Gate blocks paper status without verification evidence |
| FDB-001 | Link predictions to measured outcomes with source lineage | Outcome Resolver | P7 | Outcome resolution, timing and idempotency tests |
| FDB-002 | Agent opinions are not ground-truth labels | Feedback / Label Governance | P7 | Label admission rejects opinion-only outcome |
| FDB-003 | Monitor drift/degradation and support review/rollback | Monitoring / Model Governance | P7 | Synthetic drift creates review event |
| API-001 | APIs are versioned, typed, authenticated and scope-authorized | API / AuthZ | P1 onward | OpenAPI, auth and permission contract tests |
| API-002 | Long-running jobs execute in workers and return job IDs | API / Worker | P1/P4 onward | API/job lifecycle integration test |
| API-003 | Retryable mutations support idempotency | API / Domain Services | P1 onward | Duplicate request integration test |
| INT-001 | Future integration contracts carry schema version, producer, timestamps and lineage | Integration Contracts | P8 | Provider/consumer contract tests |
| INT-002 | Agent Gateway restricts allowlist, scopes, budgets and recursion | Agent Gateway | P8 | Scope escalation, timeout and recursion tests |
| INT-003 | Remote failures are explicit; no fabricated fallback | Agent Gateway / Consumer | P8 | Timeout returns unavailable/abstained status |
| SEC-001 | Secrets never enter source control, domain rows, logs or prompts | Security / Config | All | Secret scan and log-redaction tests |
| SEC-002 | Audit rights decisions, promotions, API access and publications | Audit Service | P1 onward | Protected-action audit completeness |
| SEC-003 | Retrieved external content is treated as untrusted input | Content/Agent Security | P2 onward | Prompt-injection fixture cannot override system policy |
| OPS-001 | Jobs are retryable, resumable, observable and idempotent | Worker / Job Framework | P1 onward | Crash/retry/replay tests |
| OPS-002 | Backup/restore is tested before production | Infrastructure / Operations | Production gate | Restore drill and integrity verification |
| OPS-003 | Optional infrastructure requires measured need and ADR | Architecture Governance | All | ADR/resource review before dependency addition |
| UI-001 | Frontend waits until backend/core contracts stabilize | Product Architecture | P9 | Roadmap gate; UI consumes APIs only |

## 2. Phase exit gates

| Phase | Deliverables | Exit criteria |
|---|---|---|
| P0 | Approved architecture, review notes, ADR baseline, traceability matrix | Ownership/non-goals frozen; matrix accepted |
| P1 | Source registry, rights model, ingestion jobs, artifact/segment persistence | One permitted source ingested idempotently with traceable segments and tests |
| P2 | Knowledge items, evidence links, relations, curation/review | Every promoted item has valid source evidence and audit history |
| P3 | Graph queries, embedding adapter if justified, source-aware RAG and memory | Retrieval returns traceable evidence and correct epistemic labels |
| P4 | Coordinator, bounded agents, approvals and audit | Workflow handles success, failure, cancellation, abstention and approval |
| P5 | Hypotheses, dataset manifests, quality checks, deterministic research | Reproducible pinned research run with cost assumptions |
| P6 | Feature/label registry, ML experiments, calibration, model registry/inference | Baseline-to-evaluation-to-approval-to-prediction lifecycle verified |
| P7 | Outcome resolution, drift, feedback and rollback | Outcome lineage and drift governance verified without leakage |
| P8 | Versioned TradingAgents contracts and optional Agent Gateway | Both owners approve; auth/schema/failure/shadow tests pass |
| P9 | Frontend and dashboards | Backend contracts stable; UI consumes APIs only |

## 3. Cross-cutting deterministic test fixtures

Use synthetic or legally redistributable fixtures; ordinary unit tests must not depend on live broker APIs.

- youtube_transcript_basic: timestamped transcript with repeated phrases and multilingual text.
- pdf_pages_basic: multi-page document with headings, tables and page references.
- rights_blocked_source: policy forbids full-content ingestion.
- partial_ingestion_failure: parser fails after metadata retrieval.
- knowledge_contradiction_pair: two source claims disagree.
- market_data_stale_gap: stale timestamps and missing intervals.
- market_data_mixed_provider: mixed sources without normalization policy.
- point_in_time_leakage: feature published after simulated decision time.
- overlapping_label_windows: labels overlap split boundaries.
- barrier_same_bar_ambiguity: target and stop reached in same candle.
- agent_prompt_injection_content: source contains hostile instructions.
- agent_timeout_unavailable: remote agent timeout/outage.
- model_miscalibrated_probabilities: overconfident predictions.
- outcome_revision: corrected/revised outcome.

## 4. Definition of VERIFIED

A requirement becomes VERIFIED only when implementation exists in its designated TLAI module, automated normal/edge/failure tests pass, required lineage/security/audit evidence exists, test result and code revision are recorded, and external contracts have been verified with their owner.

A design document, mock response, seeded record or successful import alone is not proof of runtime capability.

## 5. Current status

### P1-A — Verified within the implemented scope

The following source-registry capabilities have been implemented and their reported validation gates passed:

- Source registration, canonical identity and duplicate handling (SRC-001): P1-A implementation; targeted unit/API tests and full backend suite passed.
- Rights policy records and fail-closed operation checks (SRC-002): P1-A implementation; policy validation and runtime policy tests passed.
- Source registration/policy audit history (SRC-003 audit portion): append-only audit/policy tables and triggers inspected; API audit tests passed.
- P1-A migration a71c9e2f4b10: isolated PostgreSQL downgrade to 5ddb440c52af and upgrade to head passed; schema/index/trigger inspection completed.
- Targeted Ruff and full backend pytest suite passed in the user's latest reported validation. The previously reported full-suite result was 44 passed with one non-failing Starlette/httpx deprecation warning.

This is a scoped P1-A completion record, not a claim that every requirement in P1 is verified. SRC-003 lifecycle transition coverage beyond the implemented P1-A scope remains open. ING-001 through ING-004 remain PLANNED: ingestion jobs, workers, artifacts and traceable segments have not been implemented. P1-B and P1-C require separate approval.

All other requirements remain PLANNED unless later updated with implementation and evidence. Existing FastAPI/PostgreSQL/provider foundations do not prove education ingestion, RAG, research or ML capabilities are implemented.
