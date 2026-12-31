# TradingLearningAI — Master Architecture v1.0

**Status:** Proposed implementation blueprint; approval required before implementation  
**Historical baseline:** TLAI_MASTER_ARCHITECTURE.md (v0.1) remains unchanged  
**Scope:** India-first (NSE, BSE, MCX); education, research, ML and paper-trading intelligence only  
**Out of scope:** Live order execution

> This is a target-state specification, not a claim that every module exists today.

## 1. Executive decisions and ownership

TLAI is an independently owned learning, research and ML intelligence platform. It ingests permitted educational/research content, structures source-linked knowledge, creates testable hypotheses, researches approved market datasets, trains/evaluates models and publishes governed intelligence.

TradingAgents remains independently owned by its separate repository/team. TLAI will not import its internal modules, access its PostgreSQL tables, duplicate provider feeds by default, or modify its repository. Future integration uses explicit, authenticated, versioned APIs/events. Authorized remote agent invocation is a future capability, not part of the initial implementation.

| Capability | TLAI | TradingAgents |
|---|---|---|
| Education source registry, ingestion, parsing | Own | — |
| Source-linked knowledge, graph, RAG, learning memory | Own | — |
| Learning Coordinator and learning/research agents | Own | — |
| Strategy hypothesis and statistical research | Own | May provide market evidence |
| TLAI datasets, labels, experiments and ML lifecycle | Own | May provide canonical market features/data |
| Market-data ingestion and canonical instruments | Consume governed products; approved gap adapters only | Preferred owner |
| Deterministic market indicators/pattern events | Consume by default | Preferred owner |
| Existing trading/research agents | Do not copy or modify | Own |
| Risk enforcement and paper execution | Consume approved outputs/outcomes; no duplicate engine | Preferred owner |
| Intelligence publication and future agent gateway | Own client/publication side | Future authorized consumer/provider |

Non-negotiable rules:
1. No direct cross-database reads/writes.
2. No duplicate market-data connector without an approved capability-gap record.
3. Agent opinions are not ground truth.
4. Deterministic code owns calculations, costs, backtests and metrics.
5. ML prediction, LLM reasoning and deterministic risk controls remain separate.
6. Point-in-time correctness, provenance and reproducibility are mandatory.
7. An uncalibrated score is not a probability.
8. Candidate knowledge/models require review and validation before trusted publication.
9. Stale/missing evidence leads to explicit abstention, not fabricated fallback values.
10. TLAI does not execute live orders.

## 2. Logical architecture

```mermaid
flowchart TB
  S["YouTube / books / PDFs / papers / articles"] --> R["Source Registry & Rights"]
  R --> I["Ingestion, Parsing, Transcription"]
  I --> C["Timestamped Content Segments"]
  C --> K["Knowledge Extraction & Curation"]
  K --> G["Knowledge Graph / PostgreSQL"]
  G --> V["Semantic Index / RAG"]
  V --> L["Learning Coordinator"]
  L --> A["Bounded Specialist Agents"]
  A --> H["Strategy & Statistical Research"]
  M["Approved Market Data Contracts"] --> D["Immutable Dataset Manifests"]
  H --> D
  D --> F["Feature / Label Pipeline"]
  F --> T["ML Training & Evaluation"]
  T --> Q["Model Registry & Inference"]
  Q --> P["Prediction / Intelligence Registry"]
  P --> X["Future versioned API / Agent Gateway"]
  O["Approvals, Audit, Quality, Freshness, Drift"] --- L
  O --- K
  O --- T
```

| Layer | Responsibility | Durable output |
|---|---|---|
| Source intelligence | Register sources, rights and metadata | Source records |
| Content processing | Fetch permitted content, parse/transcribe, normalize and segment | Artifacts and traceable segments |
| Knowledge | Extract, resolve, link and review claims/concepts | Knowledge items, evidence and relations |
| Retrieval | Source-aware semantic and graph retrieval | Cited retrieval results |
| Orchestration | Plan bounded workflows, permissions and approvals | Workflow/agent run records |
| Research | Formalize hypotheses and calculate results | Reproducible findings |
| ML | Dataset, feature/label, training, evaluation and inference | Versioned model/prediction records |
| Delivery/feedback | Publish intelligence and resolve outcomes | Publications and feedback records |

## 3. Module specifications

### 3.1 Source Registry
Register YouTube videos/channels, webinars, books, PDFs, papers, articles and official publications. Track canonical URL/reference, author, language, publication/discovery dates, rights/permission status, permitted processing, retention and attribution requirements. Source reliability is an assessment with rationale, not a truth label.

States: DISCOVERED → REVIEW_REQUIRED → APPROVED → INGESTION_QUEUED → INGESTED; alternatives include REJECTED, BLOCKED_RIGHTS and UNAVAILABLE. Automated ingestion requires an allowed rights state.

### 3.2 Ingestion and content processing
Idempotent job → permitted metadata/content retrieval → artifact hash → parsing/transcription → language normalization → timestamp/page-aware segmentation → parser/model version and warnings → processed event. Preserve original language and offsets. Video segments retain start/end timestamps; PDFs retain page/section. Partial/failed jobs remain visible and cannot be marked complete.

### 3.3 Knowledge extraction and curation
Extract concepts, definitions, indicators, setups, entry/exit/invalidation rules, risk rules, examples, counterexamples and educator claims. Each item links to source segments and extraction version. Extraction confidence measures extraction quality only, not truth. Curator deduplicates, resolves entities, links concepts, detects contradictions and requests review for ambiguous/high-impact claims. Supersede old knowledge with history; do not silently overwrite it.

### 3.4 Knowledge graph and RAG
Start with relational node/edge tables in PostgreSQL. Qdrant is an optional semantic index introduced only when a measured retrieval need exists. PostgreSQL remains authoritative. Every vector result must resolve to a durable source/knowledge ID and include source locator, epistemic type, review status, publication/ingestion times and counter-evidence when available. Similarity is not truth.

### 3.5 Learning Coordinator
A workflow orchestrator, not an unrestricted autonomous LLM. It validates task permissions, decomposes work, selects bounded agents/tools, enforces budgets/timeouts/retries/approval gates, stores inputs/outputs/errors, validates schemas, synthesizes evidence and proposes memory updates. States: CREATED, PLANNED, RUNNING, WAITING_APPROVAL, VALIDATING, COMPLETED, FAILED, CANCELLED, ABSTAINED.

### 3.6 Research
Convert learning ideas into falsifiable hypotheses specifying universe, timeframe, exact rules, entry/exit/invalidation, horizon, feature availability, target definition, costs/slippage/taxes and evaluation protocol. Deterministic code calculates returns, expectancy, drawdown, MAE/MFE, turnover, confidence intervals and sensitivity. An educational strategy remains UNTESTED until evaluated.

### 3.7 Market data reuse
The user reported TradingAgents local PostgreSQL contains seeded/sample data including Yahoo-derived records; live Dhan population and end-to-end recorder operation are not verified. TLAI must not assume a live feed exists. Before a new adapter, create a gap record: required product/use case, existing owner/product and verification, missing fields/coverage/history/freshness/licensing, proposed owner/interface, fallback and approval. Do not use TradingAgents internal tables as contracts. TLAI may store immutable research snapshots/derived datasets with upstream lineage.

### 3.8 ML lifecycle
Candidate tasks: regime classification, setup classification, expected move/volatility, conditional outcome distributions, and target/stop event probabilities over a defined horizon. Start with naive/statistical and classical ML baselines. Compare deep learning/time-series models only when data and benchmark evidence justify complexity. Do not train all model families simultaneously by default. Prediction metadata includes model version, dataset/feature version, prediction time, input as-of time, horizon, target definition, units, calibration and limitations.

### 3.9 Evaluation and feedback
Mandatory ladder: unit/integration/data-quality tests; historical backtests with realistic costs; anchored and rolling walk-forward; strict OOS; forward testing; live-market paper evaluation only when a real data/paper workflow is verified; regime/sensitivity/stability/ablation; leakage/survivorship/timestamp audits; calibration/uncertainty; promotion review and rollback. TLAI does not assume its own paper execution engine. Consume outcomes only from the verified system that owns paper execution.

## 4. Specialist agents and contracts

All roles may initially be workflow stages in one modular monolith; separate processes are not required.

| Agent | Responsibility | Restriction |
|---|---|---|
| Source Discovery | Candidate sources | Cannot self-approve rights/trust |
| Content Understanding | Summaries and extraction candidates | Cannot turn claims into verified facts |
| Knowledge Curator | Deduplication, relations, contradictions | Cannot erase provenance |
| Strategy Research | Testable hypotheses and plans | Cannot claim profitability before testing |
| Market Discovery | Patterns in approved snapshots | Cannot assume ownership of live feed |
| Statistical Research | Metrics and robustness | LLM is not calculation engine |
| ML Research | Candidate experiments | Cannot approve its own model |
| Evaluation | Leakage/validation/robustness | Cannot tune against locked test set |
| Knowledge Reasoner | Evidence comparison | Cannot treat similarity as truth |
| Memory Manager | Memory update proposals | Cannot store unverified claims as trusted |
| Learning Coordinator | Workflow orchestration | Cannot bypass permissions/approvals |

Common result fields: status (completed/abstained/failed/needs_approval), task_id, agent_role, summary, claims, evidence_refs, counter_evidence_refs, assumptions, method, uncertainty, limitations, proposed_actions, created_at and agent_version.

Every claim is typed as SOURCE_CLAIM, OBSERVED_FACT, MEASURED_RESULT, MODEL_INFERENCE, AGENT_OPINION or EXECUTION_OUTCOME.

## 5. Database and ER design

### 5.1 Storage
- PostgreSQL: relational system of record for TLAI metadata, workflows, knowledge, experiments, model metadata, approvals and audit.
- Qdrant (later): vector index only, never source of truth.
- Filesystem/object storage: permitted raw artifacts, reports and model binaries.
- Parquet: immutable analytical snapshots identified by manifests/checksums.
- Redis (only when justified): cache/ephemeral coordination, not durable storage.

### 5.2 ER diagram

```mermaid
erDiagram
  SOURCES ||--o{ CONTENT_ARTIFACTS : provides
  CONTENT_ARTIFACTS ||--o{ CONTENT_SEGMENTS : contains
  CONTENT_SEGMENTS ||--o{ KNOWLEDGE_EVIDENCE : supports
  KNOWLEDGE_ITEMS ||--o{ KNOWLEDGE_EVIDENCE : cited_by
  KNOWLEDGE_ITEMS ||--o{ KNOWLEDGE_RELATIONS : relates
  SOURCES ||--o{ INGESTION_JOBS : processed_by
  WORKFLOW_RUNS ||--o{ AGENT_RUNS : contains
  WORKFLOW_RUNS ||--o{ APPROVAL_REQUESTS : requires
  STRATEGY_HYPOTHESES ||--o{ EXPERIMENT_RUNS : tested_by
  DATASET_MANIFESTS ||--o{ EXPERIMENT_RUNS : input_to
  FEATURE_DEFINITIONS ||--o{ DATASET_FEATURES : included
  LABEL_DEFINITIONS ||--o{ DATASET_LABELS : included
  EXPERIMENT_RUNS ||--o{ MODEL_ARTIFACTS : produces
  MODEL_ARTIFACTS ||--o{ MODEL_EVALUATIONS : evaluated
  MODEL_ARTIFACTS ||--o{ PREDICTION_RECORDS : generates
  PREDICTION_RECORDS ||--o| PREDICTION_OUTCOMES : resolves
  EXPERIMENT_RUNS ||--o{ RESEARCH_FINDINGS : produces
  INTELLIGENCE_PUBLICATIONS ||--o{ PUBLICATION_ITEMS : contains
  USERS ||--o{ AUDIT_EVENTS : performs
```

### 5.3 Core tables and fields

Use UUID primary keys by default, UTC timestamptz, created_at/updated_at, explicit status/version fields and append/supersede semantics.

| Table | Important fields |
|---|---|
| sources | source_type, canonical_uri, title, author, language, published_at, discovered_at, rights_status, rights_notes, trust_assessment, status, content_hash |
| ingestion_jobs | source_id, job_type, status, attempt_count, idempotency_key, started_at, completed_at, error_code |
| content_artifacts | source_id, artifact_type, storage_uri, sha256, mime_type, language, parser_name/version, processing_status |
| content_segments | artifact_id, segment_index, text, start_ms/end_ms, page_number, section_path, char offsets |
| knowledge_items | item_type, title, canonical_text, epistemic_type, review_status, extraction_quality, valid_from/to, supersedes_id |
| knowledge_evidence | knowledge_item_id, segment_id, evidence_role, excerpt, locator_json |
| knowledge_relations | from_item_id, to_item_id, relation_type, confidence, review_status, evidence_id |
| workflow_runs | workflow_type, requested_by, status, input/result JSON, budget, correlation_id, timestamps |
| agent_runs | workflow_run_id, agent_role/version, model/provider, prompt_version, input_refs, output_json, status, token_usage |
| approval_requests | object_type/id, action, requested_by, assigned_to, status, decision, decided_at, reason |
| strategy_hypotheses | name, thesis, rule_definition, universe, timeframe, horizon, cost_model_version, status, version |
| dataset_manifests | source_products, snapshot_uri, schema, universe, date range, as_of_policy, splits, checksum, quality_report |
| feature_definitions | name/version, formula_ref, inputs, availability_lag, unit, owner, status |
| label_definitions | name/version, target_logic, horizon, event_order_policy, cost_inclusion |
| dataset_features / dataset_labels | dataset_manifest_id + feature/label_definition_id composite keys |
| experiment_runs | hypothesis_id, dataset_manifest_id, code_commit, config, seed, protocol_version, status |
| model_artifacts | task_type, model_family/version, artifact_uri/checksum, experiment_run_id, feature/label versions, lifecycle_status |
| model_evaluations | model_artifact_id, evaluation_type, split, metrics, calibration, robustness, report_uri, passed, protocol_version |
| prediction_records | model_artifact_id, instrument_ref, prediction_time, input_as_of_time, horizon, target_definition, output, calibration_ref, dataset_version |
| prediction_outcomes | prediction_record_id, outcome_time/value, outcome_source_ref, quality, resolved_at |
| research_findings | experiment_run_id, finding_type, result, evidence_refs, uncertainty, limitations, review_status |
| intelligence_publications / publication_items | type/version/status/audience/validity and referenced knowledge/model items |
| audit_events | actor, action, object, before/after hashes, timestamp, correlation_id, redacted metadata |

JSONB is for variable payloads only; frequently queried fields remain typed columns. Do not store full market tick/candle history in TLAI PostgreSQL by default. Never store secrets/tokens in these tables.

### 5.4 Time semantics
Distinguish event_time, received_at, ingested_at, published_at, available_at and as_of_time. Training/backtesting joins must enforce available_at <= simulated decision time. Historical revisions retain lineage. Event date alone is not sufficient for point-in-time correctness.

## 6. API and event contracts

### 6.1 Conventions
Internal prefix /api/v1; HTTPS JSON; typed request/response models and generated OpenAPI; UUID IDs; UTC ISO-8601; cursor pagination; stable error envelope (code, message, details, correlation_id); idempotency for retryable mutations. Long-running work is queued and returns a job/workflow ID rather than blocking the API worker.

### 6.2 Initial internal endpoints

| Endpoint | Purpose | Scope |
|---|---|---|
| POST /api/v1/sources | Register source | sources:write |
| GET /api/v1/sources | List/search | sources:read |
| POST /api/v1/sources/{id}/ingestions | Queue ingestion | ingestion:run |
| GET /api/v1/ingestions/{id} | Job status | ingestion:read |
| GET /api/v1/knowledge | Search reviewed knowledge | knowledge:read |
| POST /api/v1/knowledge/{id}/review | Review/promote/supersede | knowledge:approve |
| POST /api/v1/workflows | Start bounded workflow | workflow:run |
| GET /api/v1/workflows/{id} | Workflow status/result | workflow:read |
| POST /api/v1/hypotheses | Create hypothesis | research:write |
| POST /api/v1/experiments | Queue experiment | research:run |
| GET /api/v1/experiments/{id} | Experiment report | research:read |
| GET /api/v1/models | List models | models:read |
| POST /api/v1/models/{id}/promotion-requests | Request promotion | models:promote:request |
| POST /api/v1/predictions | Approved inference | inference:run |
| GET /api/v1/publications/{id} | Read publication | intelligence:read |

Implement endpoints only as their module is delivered.

### 6.3 Event envelope

```json
{
  "event_id": "uuid",
  "event_name": "content.artifact.processed",
  "schema_version": "1.0",
  "producer": "tlai.content_pipeline",
  "occurred_at": "ISO-8601",
  "available_at": "ISO-8601",
  "correlation_id": "uuid",
  "idempotency_key": "stable-key",
  "subject": {"type": "content_artifact", "id": "uuid"},
  "payload": {},
  "source_refs": [],
  "quality_status": "valid | partial | invalid | unknown"
}
```

Initial events: source.registered, ingestion.requested/completed/failed, content.artifact.processed, knowledge.extraction.completed, knowledge.review.requested/promoted, workflow.started/completed, experiment.completed, model.evaluation.completed/promoted, prediction.created/outcome.resolved and intelligence.published. Start with PostgreSQL-backed job/event tables and a worker; add Redis/broker only when justified.

## 7. Future TradingAgents integration and Agent Gateway

The two systems remain independently deployable. No direct imports, shared database or undocumented internal endpoints. Integration requires jointly agreed schemas, canonical instrument references, freshness/coverage/retention/licensing guarantees, auth scopes, contract tests and shadow mode.

Future Agent Gateway controls:
- Service authentication and per-agent allowlists/scopes.
- Versioned request/response schemas and input validation.
- Payload limits, timeouts, bounded retries and rate limits.
- Correlation IDs, audit logs and source provenance.
- No arbitrary tools or recursive unrestricted calls.
- No bypass of TradingAgents risk/approval rules.
- Sensitive actions require explicit approval.
- Authorization failure is fail-closed; service failure yields explicit unavailable/abstained status, never invented output.

Remote invocation and publishing a TLAI model prediction are separate API capabilities and scopes.

| TradingAgents role | Potential TLAI counterpart | Possible exchange |
|---|---|---|
| Market Analyst | Market Discovery | Observations and historical research |
| News Analyst | Knowledge Reasoner | Source-linked news evidence/analogues |
| Sentiment Analyst | Statistical Research | Sentiment research |
| Fundamentals Analyst | Knowledge Curator | Fundamental evidence |
| Bull/Bear Researchers | Knowledge Reasoner | Hypotheses/counter-evidence |
| Research Manager | Learning Coordinator | Validated summaries |
| Trader | ML Intelligence API | Approved setup/prediction context |
| Risk Analysts | Evaluation/Statistical Research | Volatility/drawdown research |
| Portfolio Manager | Strategy/ML Research | Performance/correlation research |
| Memory Log | Memory Manager | Outcome-linked learning proposals |

These mappings are for future contract discovery, not instructions to clone agents. TradingAgents retains its decision authority.

## 8. ML training and evaluation

```mermaid
flowchart LR
  A["Approved data"] --> B["Immutable dataset snapshot"]
  B --> C["Quality / PIT checks"]
  C --> D["Feature and label build"]
  D --> E["Leakage / split checks"]
  E --> F["Baseline experiments"]
  F --> G["Candidate training"]
  G --> H["Walk-forward and OOS"]
  H --> I["Calibration / robustness"]
  I --> J{"Human promotion review"}
  J -->|Approved| K["Model registry"]
  J -->|Rejected| L["Research archive"]
  K --> M["Inference"]
  M --> N["Prediction ledger"]
  N --> O["Outcome and drift"]
```

Dataset manifests pin source products, snapshot hashes, date range, universe, filters, adjustment policy and schema. Feature definitions specify formula, inputs, units, lag, availability and version. Labels specify horizon, event ordering, barriers, costs and missing-outcome policy. Use time-aware splits; prevent overlapping-label leakage; fit transformations only on training data. Preserve train, validation, test and forward periods.

Compare naive/rule/statistical baselines first, classical ML next, and deep learning/time-series only when justified by data and benchmark gains. Evaluate discrimination, calibration, coverage, stability, regime slices, drawdown/utility where relevant, inference cost and latency—not accuracy alone.

Lifecycle: DRAFT → RESEARCH → TRAINED → VALIDATION → SHADOW/CHALLENGER → APPROVED → DEPRECATED/ROLLED_BACK. Promotion requires a predeclared task-specific protocol, OOS evidence, calibration/uncertainty where relevant, lineage, model card, limitations, reproducibility and human approval.

## 9. Security, operations and deployment

Security:
- Secrets remain outside source control and logs; never expose .env or encrypted token files.
- Least-privilege DB/service accounts and separate read/write/execute/approve/promote/publish permissions.
- TLS for network traffic; encrypt sensitive backups/artifacts.
- Validate external content and treat retrieved text as untrusted input/instructions.
- Redact credentials and unnecessary personal data from logs/prompts.
- Audit ingestion, rights decisions, knowledge/model promotion, API access and publication.
- Separate development/production credentials and datasets.

Operations: monitor API health/latency, ingestion queue/retries, partial failures, source freshness, extraction quality, dataset gaps/duplicates, training resource use, model latency/calibration/drift and publication freshness. Long jobs run in workers, not synchronous API handlers. Jobs are idempotent, resumable and observable.

Development topology: Windows workstation, local FastAPI/PostgreSQL and worker, filesystem artifacts. Initial single-host production target: Ubuntu + reverse proxy/TLS + FastAPI + worker + PostgreSQL + protected artifact storage + monitoring. No Kubernetes/microservices initially. Qdrant/Redis optional. CPU-first; GPU/cloud spend only after measured need.

## 10. Testing and acceptance gates

| Test | Acceptance |
|---|---|
| Unit/integration | Critical paths, migrations and real dependency tests pass |
| API/event contracts | Schema compatibility, idempotency and permission tests pass |
| Ingestion | Golden fixtures, timestamps, hashes, duplicates and partial failures validated |
| Knowledge | Every promoted item has evidence; review rules enforced |
| Data quality | Gaps, duplicates, stale data and timestamp anomalies flagged/blocked |
| Leakage | Point-in-time, target leakage, survivorship and split checks pass |
| Backtest | Costs/assumptions explicit and results reproducible |
| Walk-forward | Anchored and rolling folds reported; no test tuning |
| OOS/forward | Locked unseen periods retained |
| Robustness | Regime, sensitivity, ablation and parameter stability reported |
| ML | Calibration, uncertainty, reproducibility and drift checks pass |
| Paper | Only after real paper engine and data source are verified |
| Security/operations | Auth, scopes, secret redaction, retries, recovery and backup/restore tested |

A green unit suite does not establish profitability. No universal model threshold is assumed; define thresholds per task before final evaluation.

## 11. Phased roadmap

| Phase | Deliverables | Exit criteria |
|---|---|---|
| P0 Architecture | Approve blueprint, ADRs, contracts, security and acceptance | Ownership/interfaces frozen |
| P1 Knowledge foundation | Source registry, rights, ingestion jobs, artifacts, segments | One permitted source ingested idempotently |
| P2 Extraction | Knowledge/evidence/relations, curation and review | Promoted knowledge has citations |
| P3 Retrieval/memory | Embeddings adapter, optional Qdrant, graph queries, RAG | Retrieval returns traceable sources |
| P4 Orchestration | Coordinator, bounded agents, approvals and audit | End-to-end workflow handles failure/abstention |
| P5 Research | Hypotheses, approved data interface, manifests, quality and metrics | Reproducible pinned research run |
| P6 ML | Feature/label registry, baselines, experiments, calibration, registry | Train-evaluate-approve-predict lifecycle |
| P7 Continuous learning | Outcome linkage, drift, feedback and rollback | Outcome resolution without leakage |
| P8 TradingAgents contracts | Versioned data APIs/events, optional gateway, shadow mode | Joint contract/security tests and owner approval |
| P9 Frontend | Knowledge/research/model/operations UI | Backend contracts stable |

P1–P4 can progress without live TradingAgents market data. P5+ requires approved datasets or clearly labelled fixtures. Do not claim live validation until actual live recording and freshness are verified. Frontend is deferred.

## 12. First vertical slice

1. Register one permitted educational YouTube source.
2. Ingest metadata/transcript with timestamps.
3. Store stable content segments.
4. Extract one strategy concept with exact conditions.
5. Attach source timestamp evidence.
6. Human-review the item.
7. Retrieve it with citation.
8. Generate a hypothesis marked UNTESTED.

Success proves traceable knowledge workflow—not strategy profitability.

## 13. Architecture Decision Records

| ADR | Decision | Status |
|---|---|---|
| 001 | Independent TLAI and TradingAgents ownership | Accepted |
| 002 | India-first scope: NSE/BSE/MCX | Accepted |
| 003 | Modular monolith first | Accepted |
| 004 | PostgreSQL system of record; Qdrant optional; Parquet analytical snapshots | Accepted direction |
| 005 | Reuse TradingAgents market data; gap review before adapters | Accepted |
| 006 | TLAI owns independent learning agents; do not clone TradingAgents agents | Accepted |
| 007 | Future authorized remote invocation only through versioned Agent Gateway | Accepted; future phase |
| 008 | Separate ML, LLM reasoning and deterministic risk | Accepted |
| 009 | Compare ML families progressively; no blanket simultaneous training | Accepted |
| 010 | Historical, anchored/rolling walk-forward, OOS, forward, paper and robustness tests | Accepted |
| 011 | No assumed TLAI paper engine; consume verified owner outcomes | Accepted |
| 012 | Frontend deferred | Accepted |
| 013 | No live order execution | Accepted |

Open ADRs to resolve when needed: transcription/parser providers and rights; multilingual embeddings for English/Hinglish; job queue choice; experiment tracker/model registry; production artifact storage/retention; task-specific promotion thresholds. Do not add infrastructure without a workload justification. A reversal requires a new ADR with rationale and migration impact.

## 14. Current implementation and environment baseline

Observed repository foundation: FastAPI, SQLAlchemy, Alembic, initial instrument/provider/source-health models, Dhan authentication/provider-health services and API/test scaffolding. No complete education ingestion, knowledge graph/RAG, strategy research or ML training/model registry implementation was found in the inspected tree. Existing provider/auth code must be reviewed against ADR-005 before expansion. Frontend, infrastructure, ML, datasets and root tests folders were largely empty at inspected depth.

User-reported local PostgreSQL: Windows service PostgreSQL 18.6 running; TLAI and test databases exist; Alembic version 5ddb440c52af. TLAI tables observed: alembic_version, instruments, instrument_provider_mappings, market_data_sources, market_data_source_health and market_data_source_health_logs. Counts: instruments 0, mappings 0, sources 5, health rows 0, health logs 0. This proves migration/schema initialization and five provider configuration records—not provider connectivity or live data.

TradingAgents local PostgreSQL is reported to contain seeded/sample data including Yahoo-derived records. Live Dhan population and end-to-end recorder operation are not verified. Dhan data API activation was deferred. No live Dhan data is assumed.

Development constraints: Windows 11, Python 3.13.14, PostgreSQL 18.6, reported RAM around 5.88 GB. Keep development lightweight and CPU-first. Do not read, print or commit backend/.env or .secrets/dhan_access_token.enc.

## 15. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Seeded data mistaken for live | Explicit source/freshness state and live-recorder verification |
| Duplicate feeds | Capability-gap review and designated owner |
| Copyright/terms breach | Rights registry, permitted processing and retention |
| LLM hallucination | Evidence IDs, schema validators and abstention |
| Look-ahead/leakage | available_at semantics and automated point-in-time tests |
| Overfitting | Walk-forward/OOS/forward, sensitivity and regime tests |
| Uncalibrated confidence | Calibration and score-vs-probability labelling |
| Cost/complexity | Modular monolith, optional services, CPU-first |
| Agent privilege escalation | Gateway allowlists, scopes, budgets and audit |
| Silent fallback | Explicit stale/unavailable status and source lineage |

## 16. Architecture v1.0 completion criteria

The blueprint is ready for implementation planning when ownership/non-goals, module boundaries, entities/time semantics, API/event envelopes, ML validation gates, security/operations, roadmap dependencies and ADRs are accepted. No statement in this document implies live Dhan data, a running recorder, a TLAI paper engine or unimplemented modules.

**Final architecture statement:** TradingAgents remains the independent market/trading system and future provider of governed market evidence and authorized agent capabilities. TLAI independently owns education ingestion, source-linked knowledge, learning/research orchestration, statistical strategy research, ML lifecycle, evaluation and intelligence publication. They communicate only through explicit, authenticated, versioned contracts when both systems are ready.
