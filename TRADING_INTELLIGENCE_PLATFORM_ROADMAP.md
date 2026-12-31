# Trading Intelligence Platform
## Combined Architecture, Development Roadmap & Integration Contracts

**Decision:** Hybrid architecture; India-first market scope.  
**Repositories:** `TradingAgents/` and `TradingLearningAI/` remain independently deployable.  
**Operating mode:** Research, analysis and paper trading only. No live broker order execution.  
**Status date:** 2026-11-09.

---

## 1. Product decision

Build one Trading Intelligence Platform with a unified user experience and two independently owned engines:

- **TradingAgents (TA):** market-data source of truth, deterministic market analytics, evidence, multi-agent research, risk enforcement and paper-trading simulation.
- **TradingLearningAI (TLAI):** education ingestion, knowledge extraction, ML datasets, model training/inference/evaluation, strategy research and learning workflows.
- **Integration layer:** versioned APIs and event contracts. Neither repository imports the other's internal Python modules or writes directly into the other's owned tables.

The hybrid choice means separate services and release cycles, but one future dashboard. Do not merge repositories or create a distributed microservice fleet prematurely. Keep each project modular internally.

### Product boundary

| Capability | Owner | Notes |
|---|---|---|
| Provider adapters, market-data ingestion | TA | Dhan first; other providers only after verified need |
| Canonical instruments, contract metadata, exchange calendar | TA | One canonical identity and effective dates |
| Raw candles, ticks, option-chain snapshots | TA | Source, exchange time, receive time, quality and licensing metadata |
| Deterministic indicators, levels, patterns, OI/IV calculations | TA | Versioned algorithms; no LLM pattern detection |
| News/context evidence store and institutional reports | TA | Original source, publication/retrieval times, region and entity |
| TradingAgents graph, Monitor Agent, Expert Panel | TA | Agents explain evidence and ML outputs |
| Deterministic risk rules | TA | Independent of LLM and ML opinions |
| Paper-trading ledger and hypothetical fills | TA | No real orders |
| Education videos/transcripts and educator knowledge | TLAI | Preserve source and extraction provenance |
| ML dataset construction, training and model registry | TLAI | Point-in-time datasets and reproducible runs |
| ML inference: regime, setup/pattern scores, expected-move distributions | TLAI | Predictions are calibrated estimates, not guarantees |
| Strategy research and model evaluation | TLAI | Walk-forward, OOS, robustness and calibration |
| Shared UX | Future unified web app | Calls service APIs; no direct database access |

**Boundary clarification:** TA's existing graph backtest evaluates decision quality; it is not a portfolio simulator. Build the paper-trading engine explicitly in TA. TLAI evaluates and learns from TA's timestamped evidence and outcomes; it does not own broker execution.

---

## 2. Target architecture

```mermaid
flowchart TB
  subgraph TA["TradingAgents — Market & Decision Engine"]
    P["Provider adapters"]
    IM["Canonical instruments / calendar"]
    ING["Historical + live ingestion"]
    DBTA[("TA PostgreSQL: ref / market / analysis / agents / ops")]
    DET["Deterministic features, levels, patterns, derivatives"]
    CTX["Institutional reports, news, macro, sentiment"]
    AG["TradingAgents graph + Monitor + Expert Panel"]
    RISK["Deterministic risk engine"]
    PAPER["Paper-trading ledger / fills / outcomes"]
    API_TA["Versioned TA API"]
    P --> ING --> DBTA
    IM --> DBTA
    DBTA --> DET
    CTX --> DBTA
    DET --> AG
    CTX --> AG
    DBTA --> API_TA
    AG --> RISK --> PAPER
    AG --> API_TA
    PAPER --> API_TA
  end

  subgraph TLAI["TradingLearningAI — Learning & ML Engine"]
    EDU["Education ingestion / knowledge extraction"]
    DATA["Point-in-time dataset pipeline"]
    TRAIN["Training / experiment tracking"]
    REG["Model registry + evaluation"]
    INF["Versioned inference service"]
    LEARN["Strategy research / outcome learning"]
    DBTL[("TLAI PostgreSQL + Redis + Qdrant + Parquet")]
    EDU --> DBTL
    DATA --> DBTL
    DATA --> TRAIN --> REG --> INF
    DBTL --> LEARN
  end

  API_TA -->|"Evidence, features, outcomes"| DATA
  API_TA -->|"Inference request"| INF
  INF -->|"Prediction + model metadata"| API_TA
  PAPER -->|"Realised paper outcomes"| LEARN
  UI["Unified Web App (future)"] --> API_TA
  UI --> INF
```

### Deployment evolution

1. **Development:** Windows laptop, local processes, mocked/recorded fixtures and existing local PostgreSQL installations. No cloud dependency for deterministic development.
2. **Integration testing:** run both APIs locally; use test databases and contract fixtures.
3. **Paper-trading pilot:** move the market recorder and services to a stable host only after data coverage, operational cost and token lifecycle are understood.
4. **Unified web app:** one frontend, separate TA and TLAI API boundaries. Reverse proxy/domain is a deployment concern, not a data-provider requirement.

Do not require a domain, static IP, TradeJini or Dhan Data API subscription to build offline components. Dhan's Data API is currently inactive; Dhan live market-data verification remains gated on entitlement. Use permitted public/alternative sources and fixtures only where coverage and licensing are explicit.

---

## 3. Integration contracts

All contracts are JSON over HTTPS REST initially, versioned under `/api/v1`. Use UTC ISO-8601 timestamps with timezone offsets (prefer `Z`), decimal strings for financial values where precision matters, stable IDs, and explicit source/provenance. Never infer missing values.

### 3.1 Common envelope

```json
{
  "schema_version": "1.0",
  "request_id": "uuid",
  "generated_at": "2026-11-09T10:00:00Z",
  "as_of": "2026-11-09T09:59:00Z",
  "source": "tradingagents",
  "data_quality": {
    "status": "OK",
    "is_delayed": false,
    "is_stale": false,
    "missing_fields": []
  }
}
```

The envelope is illustrative. Individual endpoints may omit inapplicable fields; they must not silently omit freshness, source or as-of information.

### 3.2 Contract A — canonical instrument

**Owner:** TA. **Consumer:** TLAI.

Required fields:
- `instrument_id` (stable TA canonical ID)
- `exchange`, `segment`, `instrument_type`
- `symbol`, `underlying_id` where applicable
- `security_id` and `provider` mapping(s)
- `expiry`, `strike`, `option_type`, `lot_size` where applicable
- `valid_from`, `valid_to`, `updated_at`

Never use ticker strings alone as the identity for derivatives. Contract metadata is effective-dated; do not hardcode lot sizes or expiry weekdays.

### 3.3 Contract B — market evidence snapshot

**Owner:** TA. **Consumer:** TLAI dataset pipeline and TA agents.

Endpoint proposal: `GET /api/v1/evidence/market-snapshots/{instrument_id}?as_of=...`

Required content:
- canonical instrument and timeframe
- candle OHLCV/OI observations with interval start/end and `is_complete`
- source per observation, exchange timestamp and receive timestamp
- feature values with `feature_name`, `value`, `feature_version`
- pattern events with `pattern_id`, direction, confirmation time, invalidation, rule version and evidence references
- option-chain/participant/context references only when available
- quality/freshness flags and missing-data reasons

Only closed candles may create confirmed patterns. Index spot volume must not be presented as actual traded volume. Price/OI quadrants are positioning heuristics, not proof of participant intent.

### 3.4 Contract C — ML inference request

**Caller:** TA. **Owner:** TLAI.

Endpoint: `POST /api/v1/models/{model_name}/predict`

```json
{
  "schema_version": "1.0",
  "request_id": "uuid",
  "instrument_id": "ta-instrument-id",
  "as_of": "2026-11-09T09:59:00Z",
  "timeframe": "15m",
  "feature_set": "ta-india-core",
  "feature_version": "1.0.0",
  "features": {
    "ema_20": "..."
  },
  "market_context_ref": "ta-evidence-snapshot-id"
}
```

Rules:
- TLAI validates feature-set name/version and instrument identity.
- TLAI must reject unsupported or incomplete feature payloads with a typed error, not guess.
- The request's `as_of` is the information cutoff. No post-cutoff data may enter inference.
- Persist request ID and input hash for reproducibility.

### 3.5 Contract D — ML inference response

```json
{
  "schema_version": "1.0",
  "request_id": "uuid",
  "model": {
    "name": "market-regime-classifier",
    "version": "1.2.0",
    "training_run_id": "run-id"
  },
  "instrument_id": "ta-instrument-id",
  "as_of": "2026-11-09T09:59:00Z",
  "predictions": {
    "regime": {"label": "SIDEWAYS", "probabilities": {"SIDEWAYS": 0.0}},
    "expected_move": {"horizon": "60m", "lower": "...", "upper": "...", "unit": "points"},
    "setup_score": {"label": "breakout_retest", "score": 0.0}
  },
  "calibration": {
    "method": "documented-method",
    "status": "validated"
  },
  "input_hash": "sha256",
  "warnings": []
}
```

All numbers above are placeholders, not live predictions. Every model response must include model/version, training run, feature version, as-of time, horizon, units, calibration status and warnings. Do not call an uncalibrated score a probability. A model may abstain.

### 3.6 Contract E — paper-trading outcome feedback

**Owner:** TA paper engine. **Consumer:** TLAI evaluation/learning.

Endpoint proposal: `POST /api/v1/learning/outcomes` (or an outbox event consumed by TLAI).

Required fields:
- `paper_trade_id`, `signal_id`, `instrument_id`
- signal creation/as-of time, entry/exit timestamps
- hypothetical fill assumptions, quantity/lot, fees and slippage
- exit reason, realised simulated P&L and maximum adverse/favourable excursion
- linked TA evidence snapshot, model prediction ID/version and strategy/rule version
- outcome availability time

Do not train on incomplete outcomes. Label simulated fills distinctly from actual exchange fills. Outcome ingestion must be idempotent.

### 3.7 Contract F — strategy/model evaluation report

**Owner:** TLAI. **Consumer:** TA and unified UI.

Required fields:
- strategy/model/version and evaluation run ID
- train/validation/test date ranges
- anchored/rolling walk-forward folds
- out-of-sample metrics and sample sizes
- fees/slippage assumptions and execution model
- regime slices, parameter sensitivity and calibration metrics
- leakage checks and failed/abstained cases
- dataset/feature hashes and reproducibility metadata

TA must not automatically promote a model because of one aggregate score. Promotion requires documented acceptance gates and human approval.

### 3.8 API operational rules

- Authentication: service-to-service credentials; rotateable secrets; never expose credentials to the browser.
- Authorization: least privilege; TLAI reads TA evidence and posts approved inference/outcome requests only.
- Idempotency: accept `Idempotency-Key` on writes.
- Errors: stable `code`, safe `message`, `request_id`, retryability flag. Never return stack traces or secrets.
- Pagination and bounded date ranges on historical queries.
- Rate limits, request timeouts, retries with backoff only for safe/idempotent operations.
- OpenAPI specs and JSON Schema fixtures are version-controlled in both repos.
- Contract changes are additive within v1; breaking changes require v2 and a migration window.
- Do not share database credentials or let one project write another project's tables.

---

## 4. Combined development roadmap

Work one independently testable feature at a time. Roadmap status is based on the existing project documents reviewed on 2026-11-09; planned work is not claimed as implemented.

### Workstream 0 — baseline and contract freeze

1. Record current commit, working-tree state and test results in each repository.
2. Verify TA phases 1–8 against the current checkout; phase 6 Dhan live check remains gated by inactive Data API entitlement.
3. Verify TLAI backend migrations, provider-health and Dhan-auth tests; keep the current encrypted local token workflow and do not expose secrets.
4. Add this combined architecture as the parent-level reference; add API schemas and contract tests to both repositories.
5. Agree instrument IDs, timestamps, decimal encoding, freshness semantics and error vocabulary before cross-project code.

**Exit:** both repositories can run their own tests; a contract fixture can be validated by both.

### Workstream 1 — complete TA's offline evidence foundation

- Re-verify phases 3–8: PostgreSQL schemas, provider protocol, calendar, validation, backfill, aggregation and Postgres-backed vendor.
- Improve source metadata, gap/freshness reporting and point-in-time query guarantees.
- Use Yahoo or permitted public/recorded fixtures for the data that is actually available; label limits clearly.
- Do not purchase Dhan Data API until offline implementation is ready and a live verification window is useful.

**Exit:** TA can provide deterministic, reproducible historical evidence for supported instruments/timeframes without live Dhan entitlement.

### Workstream 2 — deterministic analysis and derivatives foundation (TA phases 13–22)

1. Technical feature snapshots: EMA, RSI, ATR and valid VWAP.
2. Causal support/resistance with confirmation timestamps.
3. Versioned pattern registry; breakout/retest first, then pattern library.
4. Futures basis and price/OI context.
5. Option-chain snapshot storage, contract shortlist and option-premium patterns.
6. Lot-aware risk/scenario calculator and OI/IV context.

**Exit:** synthetic and historical tests prove causal calculations, units, contract identity, no lookahead and explicit missing-data behavior.

### Workstream 3 — TLAI dataset and ML foundation

1. Consume TA canonical instrument and evidence contracts; persist external IDs and source references, not copied untraceable facts.
2. Build point-in-time feature extraction and label generation.
3. Create immutable dataset manifests with source IDs, as-of cutoffs, feature versions, target definitions and hashes.
4. Train baseline market-regime and setup models before complex architectures.
5. Track experiments, model artifacts, training data and evaluation runs.
6. Build inference API with abstention and typed validation.

**Exit:** a baseline model can be reproduced from a dataset manifest and serve a versioned prediction to TA using contract tests.

### Workstream 4 — India context and evidence (TA phases 23–27)

- Effective-date index constituents/weights and breadth.
- NSE participant reports: FII/FPI, DII, PRO and CLIENT, keeping cash/futures/options buckets distinct.
- India and global news collection with original URLs, publication/retrieval times, deduplication and entity tagging.
- News scope resolver and entity-level sentiment; keep India/global evidence separate.
- Cross-market/macro context with verified coverage and stale/delayed labels.

**Exit:** every context item is traceable and point-in-time; participant positioning is described as aggregate positioning inference, not actual signed buying/selling.

### Workstream 5 — connect intelligence (TA phases 28–34 + TLAI inference)

- Add TA Derivatives and Pattern analysts and adapt News, Sentiment and Fundamentals analysts for India.
- Feed TLAI model outputs into TA as structured evidence with model provenance.
- Agents compare ML outputs against technical, derivatives, news and institutional evidence; explicitly discuss disagreement.
- Deterministic risk engine owns hard limits and may reject a setup regardless of agent/model view.
- Build Monitor Agent, Expert Panel, pattern scoreboard and watchlist alerts with cooldowns, budgets and abstention.

**Exit:** batch and event-driven analysis consume the same evidence and model versions; all decisions cite evidence and prediction IDs.

### Workstream 6 — evaluation and paper simulation

- Extend TA decision-quality backtests with evidence and model-version replay.
- Build TA paper-trading ledger, hypothetical execution, fees, slippage, lot sizing, partial fills policy and exit handling.
- Send completed outcomes to TLAI with full provenance.
- TLAI evaluates strategy/model performance and returns evaluation reports; no automatic live deployment.
- Run historical backtests, anchored and rolling walk-forward, unseen forward tests, live-market paper tests, regime/sensitivity tests, leakage checks and probability calibration.

**Exit:** no model/strategy is promoted on in-sample results alone; paper outcomes can be reproduced and reconciled.

### Workstream 7 — operational API, cloud and unified UX

- Complete TA API/WebSocket and TLAI inference/management API.
- Add job scheduling, feed health, token lifecycle, backups, retention and alerts.
- Deploy only after provider entitlements, cost and secret handling are settled.
- Build one frontend with Market, Derivatives, Institutional Activity, News, AI Research, ML Insights, Paper Portfolio, Model Scoreboard and Operations modules.
- UI reads through APIs only; no direct database connections.

**Exit:** one authenticated dashboard presents both engines, with independent service health and clear source/freshness labels.

---

## 5. Test and validation gates

These are release gates, not optional final QA:

1. **Unit:** deterministic calculations, parsers, contract validation and error handling.
2. **Data quality:** freshness, missingness, duplicates, schema drift, instrument mapping and source provenance.
3. **Point-in-time/leakage:** as-of cutoff, publication time, candle close and causal pattern confirmation.
4. **Historical backtest:** realistic fees, slippage, lot sizes and market sessions.
5. **Walk-forward:** both anchored and rolling windows; tune only on training/validation folds.
6. **Forward/OOS:** unseen periods untouched by feature/model/parameter selection.
7. **Robustness:** parameter sensitivity, market-regime slices, different volatility conditions and missing-data stress.
8. **Calibration:** reliability, Brier/log loss or suitable task-specific metrics; report sample size and uncertainty.
9. **Paper trading:** live market data, hypothetical fills, stale-feed guards, risk limits and outcome reconciliation.
10. **Integration:** schema compatibility, idempotency, retries, auth, timeouts and service-unavailable behavior.

Never represent a backtest, ML probability or paper result as guaranteed future performance.

---

## 6. Milestones and dependency order

| Milestone | Main outcome | Dependency |
|---|---|---|
| M0 | Baseline + frozen contracts | Current repo state |
| M1 | TA evidence foundation validated | Existing TA phases 1–8 |
| M2 | Deterministic technical/derivatives engine | Historical evidence |
| M3 | TLAI reproducible ML pipeline | TA evidence contract |
| M4 | India institutional/news/macro context | Official source coverage |
| M5 | Integrated agents + ML inference | M2, M3, M4 |
| M6 | Paper engine + full validation | Integrated signals and risk |
| M7 | Cloud operations + unified dashboard | Stable APIs and paper pilot |

Parallel work is allowed only where contracts and dependencies are stable. Example: TLAI can build dataset infrastructure and baseline experiments using frozen historical fixtures while TA develops the live provider path.

---

## 7. Explicit constraints and decisions

- India first: NSE, BSE and MCX; spot, futures and options according to verified source coverage.
- Global markets are a later expansion, not part of the initial delivery gate.
- Dhan Data API is inactive; do not assume live Dhan candles, option chains or WebSocket are accessible.
- TradeJini is skipped for now; provider interface remains extensible.
- No paid data plan, domain, static IP or cloud deployment is a prerequisite for offline phases.
- Existing Dhan authentication is separate from Data API entitlement.
- Keep raw licensed market data private; do not redistribute it.
- Do not store broker PIN/TOTP or other high-risk credentials without explicit consent and a secure secret-store design.
- No live order placement or broker execution code in this roadmap.
- No automatic model promotion or autonomous strategy deployment.
- Preserve the current user preference: one small, testable implementation step at a time.

---

## 8. First implementation ticket

**Ticket:** M0.1 — Baseline repository and integration-contract audit.

Tasks:
1. Inspect git status and current commits in both repositories.
2. Run the existing focused test suites without changing source files.
3. Confirm actual current migrations and API routes.
4. Add contract schema files and fixture tests only after the audit.
5. Report mismatches between this roadmap and implementation; do not silently change code.

**Acceptance:** a short baseline report with commit IDs, dirty files, tests run/results, current API endpoints, and any contract blockers. No source behavior changes in this ticket.
