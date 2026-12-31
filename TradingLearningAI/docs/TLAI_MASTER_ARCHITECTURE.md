# TradingLearningAI — Master Architecture

**Document status:** Architecture baseline v0.1 (proposed; implementation not implied)  
**Project:** TradingLearningAI (TLAI)  
**Primary repository:** `D:\\TradingAgents\\TradingLearningAI`  
**Initial market scope:** Indian markets (NSE, BSE, MCX), with extensibility for other markets  
**Operating mode:** Research, analysis, education, model development and paper-trading intelligence only  
**Live order execution:** Out of scope

---

## 1. Vision and product definition

TradingLearningAI is an **Independent Trading Intelligence and Continuous Learning Platform**. It acquires knowledge from educational and research sources, structures and evaluates that knowledge, conducts independent research on governed market datasets, develops and validates predictive models, and publishes traceable intelligence that other authorized systems (including TradingAgents in the future) can consume.

TLAI is not merely a YouTube transcript store, a chatbot, a vector database, or a single ML model. It is an orchestrated system combining:

- Knowledge acquisition and extraction
- Structured knowledge, provenance and semantic retrieval
- Multi-agent research and evidence-based reasoning
- Statistical analysis and strategy research
- ML dataset, training, inference and evaluation pipelines
- Continuous outcome-based learning and governed intelligence delivery

The system must distinguish what a source **claims**, what market data **observes**, what research **measures**, what a model **predicts**, and what a trading system **decides**.

## 2. Scope and ownership boundaries

### 2.1 TLAI owns

- Educational-source cataloguing and ingestion (videos, transcripts, books/documents where legally available, articles, research papers and other approved sources).
- Content transcription, segmentation, metadata extraction and knowledge extraction.
- Strategy/concept definitions derived from sources, with source attribution.
- Knowledge graph, semantic retrieval and learning memory.
- Research orchestration and independent statistical investigation.
- ML dataset manifests, TLAI-specific feature/label specifications, experiments, training, evaluation, model registry and inference services.
- Research and evaluation workflows over authorized market data and measured outcomes.
- Learning workflows, research reports and intelligence publication contracts.

### 2.2 TradingAgents (separate repository/team) owns

As stated in the TLAI repository README, TradingAgents remains the preferred owner/source for market-data ingestion, canonical instruments, deterministic market features, market/research agents, risk enforcement and paper execution wherever those capabilities exist there.

TLAI must first discover and consume existing TradingAgents data products and capabilities through agreed contracts. It must not create a second Dhan connection, market-data pipeline, instrument master, candle store, indicator engine, news feed or other overlapping capability merely because it is technically possible. If a required capability is absent, unsuitable, unavailable under an agreed service level, or explicitly outside TradingAgents' ownership, document the gap and decide its owner before implementing it.

TLAI may create its own research-specific transformations, labels, analytical snapshots and ML features when those are genuinely TLAI responsibilities. Such derived products must retain lineage to the upstream TradingAgents/provider data and must not be presented as a replacement canonical market-data source.

### 2.3 Shared future relationship

- The two repositories and their databases remain independent.
- No direct cross-database writes.
- Future exchange occurs through documented, versioned APIs or event/data contracts.
- Integration is a later phase and is not a prerequisite for building TLAI's standalone capabilities.
- No changes to the separate TradingAgents repository are authorized by this document.

## 3. Architecture principles

1. **Modular monolith first:** Keep the initial backend operationally simple. Split into services only when scale, deployment isolation or team ownership justifies it.
2. **Evidence before conclusions:** Every important finding must link to the evidence and method that support it.
3. **Provenance by default:** Preserve source identity, content location, retrieval time, publication time (when known), transformation versions and licensing/access constraints.
4. **Point-in-time correctness:** Research and training must use only information available at the simulated decision time.
5. **Separate epistemic categories:** Source claim, observed market fact, measured research result, model inference, agent opinion and execution outcome are different record types.
6. **LLM is not the calculator of record:** Use deterministic/statistical code for indicators, metrics, backtests, sizing and validation. LLMs interpret evidence, plan research and explain results.
7. **No unsupported probability:** A score or LLM confidence is not a probability. Probabilities require calibration and evaluation on suitable unseen data.
8. **Reproducibility:** Version datasets, feature definitions, labels, code/configuration, prompts where material, models and evaluation reports.
9. **Risk separation:** TLAI may publish research and predictive intelligence; deterministic risk controls in the consuming trading system remain authoritative.
10. **Privacy and security:** Secrets stay outside source control; access is scoped; sensitive provider credentials and user data are never exposed in logs or model prompts.
11. **Cost-aware and provider-swappable:** Prefer local/open-source and usage-controlled components where practical; avoid hard dependence on a single LLM, data provider or vector store.
12. **Human-governed promotion:** Candidate knowledge/models do not become trusted production intelligence merely because an agent recommends them.

## 4. Logical architecture

### Layer A — Source Intelligence and Acquisition

This layer primarily handles educational/research content sources. Market data is not automatically acquired independently by this layer; it follows the Market Data Reuse Policy in Section 5.1.

Responsibilities:
- Register approved educational/research sources and source types.
- Track source owner, URL/reference, author/educator, language, publication date, access method, license/usage restrictions and ingestion status.
- Support YouTube metadata/transcripts and approved document/article sources first.
- Record ingestion attempts, failures, retries and content hashes.
- Respect source terms, copyright and access restrictions; store references and permitted excerpts rather than assuming unrestricted full-content redistribution.

Output: immutable source records and content-ingestion events.

### Layer B — Content Processing and Knowledge Extraction

Pipeline:
1. Fetch permitted metadata/content.
2. Transcribe or parse content.
3. Normalize language and timestamps.
4. Segment into traceable chunks.
5. Extract entities, concepts, indicators, setups, strategies, conditions, risk rules, examples and claims.
6. Attach source/time-span references to each extracted item.
7. Resolve duplicates and link related concepts.
8. Mark extraction confidence as an extraction-quality signal, not proof of truth.
9. Queue ambiguous or high-impact claims for review or independent testing.

Output: source-linked knowledge candidates.

### Layer C — Knowledge and Memory Foundation

Use complementary storage patterns rather than forcing every data type into one database:

- **PostgreSQL:** transactional metadata, source registry, extracted knowledge records, experiment metadata, workflow state, permissions and model registry metadata. Do not mirror the full TradingAgents market database by default.
- **Vector store (Qdrant is the current preferred candidate):** semantic retrieval over approved text chunks and knowledge records. It is an index, not the source of truth.
- **Knowledge graph:** explicit relationships among concepts, indicators, setups, conditions, instruments, regimes, educators, claims, evidence and experiments. Initial implementation may use relational edge tables; a separate graph database is not mandatory until justified.
- **Object storage / filesystem:** raw permitted artifacts, derived documents, model artifacts and evaluation outputs, with checksums and retention policy.
- **Parquet:** versioned analytical datasets and feature snapshots.
- **Redis:** cache, queues/short-lived coordination and ephemeral state only; not the durable system of record.

Memory categories:
- Episodic: what was ingested, researched, tested or observed in a particular run.
- Semantic: durable concepts, definitions and relationships.
- Procedural: research recipes, evaluation protocols and approved workflows.
- Performance: measured strategy/model results, limitations and failure cases.

Memory must retain provenance and validity status. Old or contradicted knowledge should be superseded with history, not silently overwritten.

### Layer D — Central Intelligence and Reasoning Engine

The engine coordinates tools and specialist agents. It is not one unrestricted autonomous LLM.

Core capabilities:
- Task planning and decomposition.
- Retrieval-augmented generation (RAG) with source-aware retrieval.
- Evidence comparison and contradiction detection.
- Tool selection and deterministic computation.
- Hypothesis generation and research-plan creation.
- Result synthesis with citations, uncertainty and limitations.
- Memory write proposals subject to validation rules.
- Human approval for sensitive or high-impact state transitions.

Reasoning must return structured outputs: question, evidence references, assumptions, method, result, uncertainty, counter-evidence, limitations and recommended next experiment.

### Layer E — Research and Discovery

TLAI research works on authorized, versioned datasets. It does not become the owner of TradingAgents' canonical live market feed. Before connecting to any external market-data provider directly, TLAI must check whether TradingAgents already supplies the required data product.

Capabilities:
- Translate extracted educational ideas into testable hypotheses.
- Define strategy/setup rules precisely.
- Discover candidate patterns in historical data.
- Compare strategies across instruments, timeframes and market regimes.
- Measure conditional outcomes, expectancy, drawdown, adverse/favourable excursion, turnover and costs.
- Run ablations, parameter sensitivity and robustness checks.
- Produce reproducible research reports.

A source-derived strategy is a hypothesis until independently evaluated. An observed association is not automatically causal or tradable.

### Layer F — ML Intelligence

Responsibilities:
- Dataset and label specifications.
- Point-in-time feature generation or consumption of approved feature products.
- Train/validation/test split governance.
- Baseline models and experiment tracking.
- Hyperparameter search where justified.
- Probability calibration and uncertainty estimation.
- Model packaging, registry and inference.
- Drift and performance monitoring.

Potential model tasks (to be prioritized by evidence and data availability):
- Market-regime classification.
- Setup/pattern classification.
- Expected-move or volatility estimation.
- Conditional outcome distributions.
- Probability of target/stop events within a defined horizon.

ML output must include model version, dataset/feature versions, prediction timestamp, input as-of timestamp, horizon, target definition, probability/calibration metadata and known limitations.

### Layer G — Evaluation, Validation and Governance

Required validation lifecycle:
1. Unit/integration tests for data and feature logic.
2. Historical backtesting with realistic costs and execution assumptions.
3. Anchored and rolling walk-forward evaluation.
4. Strict out-of-sample evaluation on unseen periods.
5. Forward testing on data not used for model selection.
6. Live-market paper evaluation when data and paper workflow are available.
7. Regime-specific, sensitivity, stability and ablation tests.
8. Leakage, survivorship, timestamp and data-quality audits.
9. Calibration, coverage and uncertainty checks for probabilistic outputs.
10. Promotion review and rollback readiness.

Model lifecycle:
`DRAFT → RESEARCH → TRAINED → VALIDATION → SHADOW/CHALLENGER → APPROVED → DEPRECATED/ROLLED_BACK`

Only approved, versioned artifacts are eligible for trusted intelligence delivery. Promotion thresholds must be defined per use case; no universal accuracy threshold is assumed.

### Layer H — Intelligence Registry and Delivery

Publish versioned intelligence products, not unstructured chat messages alone.

Examples:
- Knowledge brief with source references.
- Strategy hypothesis and exact rule definition.
- Validated strategy report with evaluation windows and costs.
- Market-regime inference.
- Setup classification and calibrated probability (only if validated).
- Historical analogue set with similarity method.
- Model metadata, applicability and warnings.
- Research disagreement/counter-evidence report.

Delivery mechanisms may include TLAI internal APIs first, followed later by external versioned contracts for TradingAgents. Every response must include timestamps, provenance, versions, validity and freshness.

### Layer I — Feedback and Continuous Learning

Collect authorized outcomes such as:
- Predictions and their eventual measured outcomes.
- Research hypotheses and experiment results.
- Paper-trade fills, costs and exits from the system that owns paper execution.
- Agent decisions and disagreement records, clearly labelled as opinions/decisions.
- Data-quality and model-drift events.

Feedback is not automatically a training label. Labels must be derived from explicit outcome definitions and point-in-time rules. Agent opinions can be studied as features or qualitative evidence, but must not be treated as ground truth.

## 5. Specialist agents and responsibilities

Agents are bounded roles with explicit tools, permissions and output schemas. They may be implemented as workflows before becoming autonomous agents.

| Agent / role | Responsibility | Must not do |
|---|---|---|
| Source Discovery Agent | Find/register candidate learning sources | Assume a source is reliable or licensed |
| Content Understanding Agent | Summarize, segment and extract concepts | Convert claims into verified facts |
| Knowledge Curator Agent | Deduplicate, link and maintain source-backed knowledge | Erase provenance or contradictions |
| Strategy Research Agent | Convert ideas into testable hypotheses and plans | Declare profitability without testing |
| Market Discovery Agent | Investigate patterns in approved datasets | Ingest/own canonical live feed by assumption |
| Statistical Research Agent | Compute metrics, significance and robustness | Delegate exact calculations to free-form LLM text |
| ML Research Agent | Propose/train/compare models | Promote its own candidate without gates |
| Evaluation Agent | Run validation protocols and inspect leakage | Change evaluation rules after seeing test outcomes |
| Knowledge Reasoner | Retrieve and compare evidence; explain contradictions | Treat semantic similarity as truth |
| Learning Coordinator | Schedule, route and synthesize workflows | Bypass permissions or approval gates |
| Memory Manager | Propose durable memory updates with lineage | Store unverified claims as trusted knowledge |

The Learning Coordinator orchestrates these roles. A single agent may initially perform multiple roles through explicit workflow stages; separate deployment is not required.

## 5.1 Market Data Reuse Policy

This policy applies to every market-data type and provider, not only Dhan.

**Default source priority:**
1. Reuse an existing TradingAgents-owned data product or module when it meets the use case's coverage, granularity, freshness, quality, licensing and availability requirements.
2. If TradingAgents does not provide the required product, document the exact gap (fields, instruments, timeframe, history depth, latency/freshness, reliability and rights) and agree which system should own the missing capability.
3. Only then consider a direct provider integration in TLAI. Prefer a shared provider adapter owned by the designated data owner over a second independent ingestion pipeline.
4. If a temporary TLAI-side adapter is necessary for standalone development, testing, or an explicitly approved gap, keep it isolated behind a provider-neutral interface and label its data lineage clearly. It must not silently become a competing source of truth.

This rule covers broker feeds (including Dhan), exchange/vendor feeds, candles, ticks, instruments/contracts, option chains, OI/IV/Greeks, news, sentiment, calendars, corporate actions, macro data and derived market features. The provider is not the architecture: the required data product and its authoritative owner are.

**Reuse does not mean blindly trust.** TLAI must validate schema, timestamps, completeness, revisions, licensing, freshness and quality. Preserve producer identity, source references, ingestion/availability times and transformation versions. If the upstream product is stale or unavailable, follow an explicit fallback policy; do not silently switch sources or mix feeds without recording it.

**No duplicate capability by default:** Before building a TLAI market-data module, create a capability-gap record containing: required output, existing TradingAgents capability, gap evidence, proposed owner, reuse/API approach, fallback and approval. Only implement after that review.

## 6. Core canonical entities

Canonical identifiers and schemas must be agreed before cross-system integration. Initial TLAI entities:

- `Source`: source identity, author, type, URL/reference, publication metadata, rights/access metadata.
- `ContentArtifact`: transcript/document/article, language, hash, parser/transcriber version.
- `ContentSegment`: timestamp/page/section-bounded segment with source reference.
- `KnowledgeItem`: concept, claim, rule, strategy idea, indicator definition or observation.
- `KnowledgeRelation`: typed, directed relationship between knowledge items.
- `EvidenceRecord`: observed fact or supporting/counter evidence with provenance and as-of time.
- `StrategyHypothesis`: formal testable hypothesis and rule version.
- `ExperimentRun`: code/config/data/feature/label versions, parameters and status.
- `DatasetManifest`: source snapshots, date range, universe, filters, splits, schema and checksums.
- `FeatureDefinition` / `LabelDefinition`: precise calculation/target semantics and versions.
- `ModelArtifact`: model version, task, training lineage, metrics, calibration and lifecycle status.
- `PredictionRecord`: model version, input as-of time, prediction time, horizon, output and eventual outcome link.
- `ResearchFinding`: result, method, evidence, uncertainty, counter-evidence and limitations.
- `IntelligencePublication`: versioned package made available to consumers.
- `FeedbackEvent`: decision/outcome/agent-opinion event with explicit event type and source owner.

Future shared market entities (instrument, contract, timeframe, candle, option contract, trade and paper-trade) must use the owning market system's canonical identifiers or an agreed mapping. TLAI must not create conflicting canonical instrument identities.

### Time semantics

All time-bearing records should distinguish:
- `event_time`: when the event happened in the market/source.
- `published_at`: when the source made it available, if known.
- `ingested_at`: when TLAI received it.
- `available_at`: when it could first have been used by a decision process.
- `as_of_time`: the information cutoff for a calculation/prediction.

Store timezone-aware timestamps (UTC internally) and preserve the exchange/source timezone and original timestamp where needed. India market sessions use the appropriate exchange calendar; do not infer sessions from generic weekdays.

## 7. Educational knowledge lifecycle

Example: an educator explains a VWAP reclaim setup.

1. Register the source and permitted content reference.
2. Transcribe/parse and retain segment timestamps.
3. Extract setup components: market, timeframe, context, trigger, confirmation, invalidation, stop, target, exclusions.
4. Store the educator's statement as a **source claim**, not a proven result.
5. Normalize the setup into a versioned hypothesis.
6. Identify ambiguities and request clarification/review where needed.
7. Test on a governed historical dataset with point-in-time correctness and costs.
8. Compare regimes and out-of-sample windows.
9. Publish the measured result, limitations and counterexamples.
10. Make it retrievable by TLAI reasoning and eligible consumers according to its validation status.

Conflicting educators should remain represented as competing claims until evidence resolves, narrows or contextualizes the disagreement.

## 8. Future TradingAgents intelligence exchange

This is a future contract design, not a current integration implementation.

### 8.1 TradingAgents → TLAI

Potential data products:
- Versioned market observations and feature snapshots.
- Regime and pattern observations.
- News/sentiment evidence references.
- Agent analysis outputs and disagreements (labelled as opinions).
- Strategy/setup decisions and their timestamps.
- Paper-trade lifecycle and measured outcomes from the paper-execution owner.
- Data-quality, freshness and monitoring events.

### 8.2 TLAI → TradingAgents

Potential intelligence products:
- Source-backed knowledge briefs and strategy definitions.
- Validated research findings and historical analogues.
- Regime/setup/pattern model outputs.
- Expected-move distributions and calibrated probabilities where justified.
- Applicability conditions, warnings, stale-data flags and model limitations.
- Research counter-evidence and uncertainty.

### 8.3 Agent-specific access

Do not broadcast every TLAI artifact to every agent. Define consumer scopes:
- Market Analyst: regime, pattern and historical market context.
- News/Sentiment Analyst: source-backed event knowledge and historical event analogues.
- Bull/Bear Researchers: supporting and contradicting evidence.
- Research Manager: evidence quality, disagreements and research summaries.
- Trader: validated setup context, expected-move distribution and invalidation conditions.
- Risk Analysts: volatility, drawdown and tail-risk research.
- Portfolio Manager: validated strategy performance and correlation/exposure research.
- Monitor Agent: freshness, drift and setup invalidation signals.

TradingAgents remains responsible for its decisions and deterministic risk enforcement.

### 8.4 Contract envelope

Every future API/event should carry at least:
- `contract_name`, `contract_version`, `event_id`
- `producer`, `consumer_scope`
- `created_at`, `event_time`, `available_at`, `as_of_time`
- `instrument_key` / agreed canonical reference, timeframe and market session where relevant
- `payload`
- `source_refs`, `dataset_version`, `feature_version`, `model_version` as applicable
- `quality_status`, `freshness_status`, `validation_status`
- `limitations` and `correlation_id`

Use idempotency keys, schema compatibility rules, explicit deprecation policy, authentication, authorization, audit logging and retry/dead-letter handling for asynchronous delivery.

## 9. LLM, retrieval and model routing

Use provider-neutral interfaces for:
- LLM generation/reasoning
- Embeddings
- Speech-to-text/transcription
- Reranking
- ML training/inference

Routing policy should consider task quality, structured-output reliability, latency, privacy, context length and cost. Cheap/small models may handle classification or extraction drafts; stronger models may handle difficult synthesis and research planning. Deterministic validators must check structured outputs before persistence.

No provider/model is permanently hard-coded into business logic. Record model/provider/version and relevant prompt/template version for reproducibility. Do not send broker credentials, secrets or unnecessary personal data to external models.

## 10. Security, governance and operations

- Keep secrets in environment/secret management; never commit `.env`, tokens or encrypted token material.
- Apply least-privilege access to sources, datasets, experiments and APIs.
- Separate read, write, approve and publish permissions.
- Encrypt network traffic and sensitive stored data.
- Redact secrets and sensitive values from logs.
- Record audit events for ingestion, knowledge promotion, model promotion and publication.
- Apply retention/deletion rules consistent with source rights and applicable law.
- Monitor API health, ingestion failures, queue depth, data freshness, model latency, drift and evaluation failures.
- Back up relational metadata and artifacts; test restore procedures.
- Make jobs retryable and idempotent; isolate long-running ingestion/training from request-response API workers.

## 11. Testing and quality gates

Testing is part of implementation from the beginning.

- Unit tests: parsers, normalizers, feature/label logic, contract validators.
- Integration tests: database repositories, queues, vector retrieval and provider adapters.
- Golden-set tests: extraction quality, source attribution and structured reasoning outputs.
- Data quality tests: missingness, duplicates, schema drift, outliers and timestamp consistency.
- Leakage tests: future data, target leakage, survivorship and split contamination.
- Research tests: historical, anchored/rolling walk-forward, out-of-sample and forward validation.
- Model tests: calibration, robustness, regime slices, sensitivity and drift.
- Contract tests: version compatibility, idempotency, authorization and stale-data behavior.
- Operational tests: retry, recovery, backup/restore and observability.

A green unit-test suite alone does not establish strategy profitability or model readiness.

## 12. Deployment and technology direction

Existing provider/authentication code in the TLAI backend is not, by itself, authorization to duplicate TradingAgents market-data ingestion. Its future role must be reviewed against the Market Data Reuse Policy: it may support an explicitly approved standalone/gap adapter, provider health diagnostics or a future shared contract, but TradingAgents remains the preferred market-data source when it already provides the required capability.

Current repository README proposes a modular monolith and the following candidate stack:

- FastAPI backend (existing foundation).
- PostgreSQL for relational/source-of-truth application data.
- Redis for cache and ephemeral coordination.
- Qdrant as the preferred vector retrieval candidate, introduced when retrieval use cases are ready.
- Parquet for bulk analytical datasets.
- Object storage/filesystem for artifacts and permitted raw/derived files.
- Separate ML package/workflows under `ml/`, initially callable by backend orchestration.
- Frontend and infrastructure added when core workflows are stable.

These are architectural directions, not proof that all components are currently installed or implemented. Start with the smallest operationally justified set.

## 13. Current implementation baseline (verified from repository inspection)

At the time this document was created:

- Root repository contains `backend/`, `datasets/`, `docs/`, `frontend/`, `infrastructure/`, `ml/` and `tests/`.
- The root `README.md` defines TLAI scope and ownership boundaries.
- Backend contains a FastAPI application, configuration, SQLAlchemy database foundation, Alembic migrations, instrument/provider registry models, Dhan authentication/provider-health services and API/test scaffolding.
- Root `docs/`, `ml/`, `datasets/`, `frontend/`, `infrastructure/` and root `tests/` were empty at the inspected tree depth.
- No education-ingestion, knowledge graph, RAG, strategy-research, ML training or model-registry implementation was found in the inspected tree.
- This document records intended architecture; it does not claim those planned capabilities are implemented.

Existing backend functionality must be inspected and tested before any refactor or extension. Preserve working migrations and provider/authentication foundations.

## 14. Proposed implementation sequence

### Phase 0 — Architecture and engineering contracts
- Approve this master architecture.
- Create architecture decision records (ADRs) for consequential technology choices.
- Define module boundaries, data ownership, canonical schemas and quality gates.
- Record explicit non-goals and security constraints.

### Phase 1 — Knowledge foundation
- Source registry and source lifecycle.
- Content artifact and segment storage.
- Ingestion job framework and provenance.
- Transcript/document parsing and extraction pipeline.
- Knowledge-item schema and review workflow.

### Phase 2 — Retrieval and memory
- Embedding and vector indexing adapter.
- Source-aware retrieval and citations.
- Knowledge relations and graph queries.
- Episodic/semantic/procedural memory with promotion rules.

### Phase 3 — Reasoning and research orchestration
- Typed agent/tool interfaces.
- Research coordinator and task state machine.
- Evidence comparison, contradiction handling and structured reports.
- Human review and audit trail.

### Phase 4 — Strategy research and market datasets
- Dataset manifests and data-quality framework.
- Strategy hypothesis schema and rule definitions.
- Research metrics, cost model and reproducible backtest interface.
- Regime/pattern discovery on authorized datasets.

### Phase 5 — ML lifecycle
- Feature and label registry.
- Dataset versioning and split governance.
- Baselines, training and experiment tracking.
- Calibration, evaluation and model registry.
- Controlled inference API.

### Phase 6 — Continuous evaluation and learning
- Prediction/outcome linkage.
- Paper-outcome ingestion from the system that owns paper execution.
- Drift, degradation and failure analysis.
- Candidate-to-approved promotion workflow.

### Phase 7 — Future intelligence exchange
- Versioned API/event contracts.
- Agent-specific scopes and access.
- Contract tests and shadow consumption.
- Only then consider live integration with the separate TradingAgents team.

Phases may be refined after the first vertical slice. Do not build every infrastructure component in advance.

## 15. First vertical slice recommendation

Build one end-to-end educational knowledge workflow before attempting a broad autonomous agent network:

1. Register one permitted YouTube educational source.
2. Store source metadata and transcript with timestamps.
3. Extract one strategy concept into a structured, source-linked record.
4. Retrieve the concept with its source reference.
5. Generate a testable hypothesis specification.
6. Mark it as **untested** until an approved dataset and evaluation workflow exist.

This validates source ingestion, provenance, extraction, structured knowledge and retrieval with a small scope. It must not claim the strategy works.

## 16. Open architecture decisions

Resolve these through focused ADRs when the relevant phase begins:

- Which transcript/document ingestion adapters are permitted and maintainable?
- Which embedding model and language strategy best support English/Hinglish and Indian trading terminology?
- Whether graph relationships initially use PostgreSQL tables or a dedicated graph database.
- Which orchestration framework is justified versus a lightweight internal workflow engine.
- Which experiment tracker/model registry is appropriate for the actual scale.
- Where permitted content and model artifacts will be stored and backed up.
- What dataset licensing, retention and redistribution rules apply to each source.
- What objective promotion thresholds apply to each prediction task.

Do not select technologies solely because they are popular. Evaluate them against cost, Windows development constraints, deployment complexity, reproducibility and actual workload.

---

**Architecture baseline conclusion:** TLAI should learn from educational sources, independently investigate market evidence, distinguish claims from measured facts, use ML for validated predictive tasks, and deliver traceable intelligence to authorized agents. Its Learning Coordinator orchestrates the process; deterministic/statistical systems validate calculations; model and knowledge promotion are governed. TradingAgents remains independent and may consume TLAI intelligence through versioned contracts in a later phase.
