from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.market_data_source import MarketDataSource
from app.models.market_data_source_health import (
    HEALTH_STATUSES,
    MarketDataSourceHealth,
    MarketDataSourceHealthLog,
)


def record_health_check(
    session: Session,
    *,
    source_id: int,
    health_status: str,
    response_latency_ms: int | None = None,
    http_status_code: int | None = None,
    error_message: str | None = None,
) -> MarketDataSourceHealth:

    if health_status not in HEALTH_STATUSES:
        raise ValueError(f"Invalid health status: {health_status}")

    if response_latency_ms is not None and response_latency_ms < 0:
        raise ValueError("Response latency cannot be negative.")

    if http_status_code is not None and not 100 <= http_status_code <= 599:
        raise ValueError("HTTP status code must be between 100 and 599.")

    checked_at = datetime.now(timezone.utc)

    source = session.get(MarketDataSource, source_id)
    if source is None:
        raise ValueError(f"Market data source {source_id} does not exist.")

    health = session.execute(
        select(MarketDataSourceHealth).where(
            MarketDataSourceHealth.source_id == source_id
        )
    ).scalar_one_or_none()

    if health is None:
        health = MarketDataSourceHealth(source_id=source_id)
        session.add(health)

    health.health_status = health_status
    health.last_checked_at = checked_at
    health.response_latency_ms = response_latency_ms

    if health_status == "HEALTHY":
        health.last_success_at = checked_at
        health.consecutive_failures = 0
        health.last_error = None
    elif health_status in ("DEGRADED", "DOWN"):
        health.last_failure_at = checked_at
        health.consecutive_failures = (health.consecutive_failures or 0) + 1
        health.last_error = error_message
    else:
        health.last_error = error_message

    session.add(
        MarketDataSourceHealthLog(
            source_id=source_id,
            health_status=health_status,
            checked_at=checked_at,
            response_latency_ms=response_latency_ms,
            http_status_code=http_status_code,
            error_message=error_message,
        )
    )

    session.flush()
    return health
