# TradingLearningAI Backend

FastAPI backend foundation.

## Requirements
- Python 3.11+
- PostgreSQL optional for initial health-check milestone

## Windows setup (PowerShell)
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
Copy-Item .env.example .env
uvicorn app.main:app --reload
```

Docs: http://127.0.0.1:8000/docs

Health endpoints: `/`, `/api/v1/health/live`, `/api/v1/health/ready`.

Run tests: `pytest`; lint: `ruff check .`.

Configuration uses the `TLAI_` environment prefix. Do not commit secrets. Readiness currently checks the API process only, not external dependencies.

This service supports research, analysis, education and paper-trading workflows. It must not submit live broker orders.
