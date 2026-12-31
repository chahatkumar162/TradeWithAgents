# TradingLearningAI

TradingLearningAI is the learning, machine-learning, research and evaluation platform in the Trading ecosystem.

## Scope

- Initial market focus: Indian markets.
- Operating mode: research, analysis and paper trading only.
- No live order execution.
- TradingAgents remains the owner of market-data ingestion, canonical instruments, deterministic market features, research agents, risk enforcement and paper execution.
- TradingLearningAI owns education ingestion and knowledge extraction, ML datasets and training, model evaluation, strategy research and learning workflows.

## Architecture principles

- Start as a modular monolith; split services only when justified by measured needs.
- Keep ML prediction separate from agent reasoning and deterministic risk enforcement.
- Use explicit, versioned integration contracts between repositories.
- Use PostgreSQL for relational application data, Redis for cache/short-lived state, Qdrant for vector retrieval where justified, and Parquet for bulk analytical datasets.
- Make data lineage, timestamps, point-in-time correctness and reproducibility first-class.
- Validate strategies with historical backtests, anchored and rolling walk-forward tests, unseen forward data and live-market paper trading before any consideration of live deployment.

## Repository layout

- `backend/` — application API and orchestration
- `frontend/` — user interface
- `ml/` — feature pipelines, training, inference and evaluation
- `datasets/` — dataset manifests and local development data (do not commit large/raw licensed datasets)
- `tests/` — cross-module and integration tests
- `docs/` — architecture decisions, contracts and development guides
- `infrastructure/` — local development and deployment configuration

## Development status

Repository foundation created. No application code or production integrations have been implemented yet.
