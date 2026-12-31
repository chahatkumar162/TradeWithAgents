import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import get_db_session
from app.main import app
from app.models.market_data_source import MarketDataSource
from scripts.seed_market_data_sources import PROVIDERS


@pytest.fixture()
def client():
    database_url = os.getenv("TLAI_TEST_DATABASE_URL")
    if not database_url:
        raise RuntimeError("TLAI_TEST_DATABASE_URL is not configured.")

    engine = create_engine(database_url, pool_pre_ping=True)
    test_session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    def override_get_db_session():
        with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session

    # API tests use a separate test database, so seed the provider registry there.
    with test_session_factory() as session:
        for provider in PROVIDERS:
            exists = (
                session.query(MarketDataSource)
                .filter(MarketDataSource.provider_code == provider["provider_code"])
                .one_or_none()
            )
            if exists is None:
                session.add(MarketDataSource(**provider))
        session.commit()

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_list_providers(client: TestClient) -> None:
    response = client.get("/api/v1/providers")

    assert response.status_code == 200
    providers = response.json()
    assert isinstance(providers, list)
    assert any(item["provider_code"] == "DHAN" for item in providers)


def test_list_provider_health(client: TestClient) -> None:
    response = client.get("/api/v1/providers/health")

    assert response.status_code == 200
    providers = response.json()
    assert isinstance(providers, list)
    assert any(item["provider_code"] == "DHAN" for item in providers)


def test_get_individual_provider_health(client: TestClient) -> None:
    response = client.get("/api/v1/providers/DHAN/health")

    assert response.status_code == 200
    assert response.json()["provider_code"] == "DHAN"


def test_unknown_provider_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/providers/UNKNOWN_PROVIDER/health")

    assert response.status_code == 404
    assert response.json()["detail"] == "Provider not found."


def test_provider_health_history(client: TestClient) -> None:
    response = client.get("/api/v1/providers/DHAN/health/history?limit=10")

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider_code"] == "DHAN"
    assert payload["limit"] == 10
    assert isinstance(payload["items"], list)


def test_provider_health_history_rejects_invalid_limit(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/providers/DHAN/health/history?limit=500")

    assert response.status_code == 422
