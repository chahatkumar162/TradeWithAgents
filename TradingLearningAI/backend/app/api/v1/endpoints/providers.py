from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.models.market_data_source import MarketDataSource
from app.models.market_data_source_health import (
    MarketDataSourceHealth,
    MarketDataSourceHealthLog,
)
from app.schemas.provider import (
    ProviderHealthHistoryResponse,
    ProviderHealthLogResponse,
    ProviderHealthResponse,
    ProviderResponse,
    ProviderWithHealthResponse,
)

router = APIRouter(prefix="/providers", tags=["providers"])


def _get_provider_with_health(
    session: Session,
) -> list[ProviderWithHealthResponse]:
    statement = (
        select(MarketDataSource, MarketDataSourceHealth)
        .outerjoin(
            MarketDataSourceHealth,
            MarketDataSourceHealth.source_id == MarketDataSource.id,
        )
        .order_by(MarketDataSource.priority, MarketDataSource.provider_code)
    )

    rows = session.execute(statement).all()
    results: list[ProviderWithHealthResponse] = []

    for source, health in rows:
        provider_data = ProviderResponse.model_validate(source).model_dump()
        health_data = (
            ProviderHealthResponse.model_validate(health).model_dump()
            if health is not None
            else None
        )
        results.append(
            ProviderWithHealthResponse(**provider_data, health=health_data)
        )

    return results


@router.get("", response_model=list[ProviderResponse])
def list_providers(
    session: Session = Depends(get_db_session),
) -> list[ProviderResponse]:
    statement = select(MarketDataSource).order_by(
        MarketDataSource.priority,
        MarketDataSource.provider_code,
    )
    sources = session.scalars(statement).all()
    return [ProviderResponse.model_validate(source) for source in sources]


@router.get("/health", response_model=list[ProviderWithHealthResponse])
def list_provider_health(
    session: Session = Depends(get_db_session),
) -> list[ProviderWithHealthResponse]:
    return _get_provider_with_health(session)


@router.get(
    "/{provider_code}/health",
    response_model=ProviderWithHealthResponse,
)
def get_provider_health(
    provider_code: str,
    session: Session = Depends(get_db_session),
) -> ProviderWithHealthResponse:
    normalized_code = provider_code.strip().upper()
    statement = (
        select(MarketDataSource, MarketDataSourceHealth)
        .outerjoin(
            MarketDataSourceHealth,
            MarketDataSourceHealth.source_id == MarketDataSource.id,
        )
        .where(MarketDataSource.provider_code == normalized_code)
    )
    row = session.execute(statement).one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="Provider not found.")

    source, health = row
    provider_data = ProviderResponse.model_validate(source).model_dump()
    health_data = (
        ProviderHealthResponse.model_validate(health).model_dump()
        if health is not None
        else None
    )
    return ProviderWithHealthResponse(**provider_data, health=health_data)


@router.get(
    "/{provider_code}/health/history",
    response_model=ProviderHealthHistoryResponse,
)
def get_provider_health_history(
    provider_code: str,
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_db_session),
) -> ProviderHealthHistoryResponse:
    normalized_code = provider_code.strip().upper()
    source = session.scalar(
        select(MarketDataSource).where(
            MarketDataSource.provider_code == normalized_code
        )
    )

    if source is None:
        raise HTTPException(status_code=404, detail="Provider not found.")

    statement = (
        select(MarketDataSourceHealthLog)
        .where(MarketDataSourceHealthLog.source_id == source.id)
        .order_by(MarketDataSourceHealthLog.checked_at.desc())
        .limit(limit)
    )
    logs = session.scalars(statement).all()

    return ProviderHealthHistoryResponse(
        provider_code=source.provider_code,
        items=[
            ProviderHealthLogResponse.model_validate(log) for log in logs
        ],
        limit=limit,
    )
