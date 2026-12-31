from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints import sources as sources_endpoint
from app.db.session import get_db_session
from app.main import app
from app.models.learning_source import SourceAuditEvent


@pytest.fixture()
def source_api_client(monkeypatch: pytest.MonkeyPatch):
    """Use only the explicitly configured, disposable integration-test database."""
    import os

    database_url = os.getenv("TLAI_TEST_DATABASE_URL")
    if not database_url:
        raise RuntimeError("TLAI_TEST_DATABASE_URL is not configured.")

    engine = create_engine(database_url, pool_pre_ping=True)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    with engine.connect() as connection:
        revision = connection.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one_or_none()
        supported_revisions = {
            "a71c9e2f4b10",
            "c82f14a9d631",
            "e4b7c2a91f60",
        }
        if revision not in supported_revisions:
            engine.dispose()
            raise RuntimeError(
                "Test database must be migrated to P1-A or a later supported revision "
                "before source API tests."
            )

    def override_get_db_session():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    monkeypatch.setattr(
        sources_endpoint,
        "get_settings",
        lambda: SimpleNamespace(
            environment="development",
            source_registry_mutations_enabled=True,
            source_registry_actor_id="integration-test-actor",
        ),
    )

    try:
        with TestClient(app, client=("127.0.0.1", 50000)) as test_client:
            yield test_client, session_factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _source_payload(uri: str | None = None) -> dict:
    return {
        "source_type": "ARTICLE",
        "uri": uri or f"https://example.com/research/{uuid4()}",
        "title": "Integration test source",
        "metadata": {"origin": "pytest"},
    }


def test_register_source_and_idempotent_duplicate(source_api_client):
    client, session_factory = source_api_client
    payload = _source_payload(
        f"https://Example.COM/research/{uuid4()}?utm_source=test"
    )

    first = client.post("/api/v1/sources", json=payload)
    assert first.status_code == 201
    first_data = first.json()
    assert first_data["created"] is True
    assert first_data["status"] == "REVIEW_REQUIRED"
    assert first_data["canonical_uri"].startswith("https://example.com/")

    duplicate_payload = {
        **payload,
        "uri": first_data["canonical_uri"],
    }
    duplicate = client.post("/api/v1/sources", json=duplicate_payload)
    assert duplicate.status_code == 201
    assert duplicate.json()["created"] is False
    assert duplicate.json()["source_id"] == first_data["source_id"]

    with session_factory() as session:
        events = session.execute(
            select(SourceAuditEvent).where(
                SourceAuditEvent.object_id == first_data["source_id"],
                SourceAuditEvent.action == "SOURCE_REGISTERED",
            )
        ).scalars().all()
        assert len(events) == 1


def test_concurrent_duplicate_source_registration_is_idempotent(source_api_client):
    _, _ = source_api_client
    uri = f"https://example.com/concurrent/{uuid4()}"
    payload = _source_payload(uri)

    def register():
        with TestClient(app, client=("127.0.0.1", 50002)) as concurrent_client:
            return concurrent_client.post("/api/v1/sources", json=payload)

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(lambda _: register(), range(2)))

    assert [response.status_code for response in responses] == [201, 201]
    results = [response.json() for response in responses]
    assert len({item["source_id"] for item in results}) == 1
    assert sorted(item["created"] for item in results) == [False, True]


def test_read_source_and_list_sources(source_api_client):
    client, _ = source_api_client
    created = client.post("/api/v1/sources", json=_source_payload())
    assert created.status_code == 201
    source_id = created.json()["source_id"]

    detail = client.get(f"/api/v1/sources/{source_id}")
    assert detail.status_code == 200
    assert detail.json()["id"] == source_id

    listing = client.get("/api/v1/sources", params={"limit": 10})
    assert listing.status_code == 200
    assert any(item["id"] == source_id for item in listing.json()["items"])


def test_policy_decision_history_and_audit_event(source_api_client):
    client, session_factory = source_api_client
    created = client.post("/api/v1/sources", json=_source_payload())
    assert created.status_code == 201
    source_id = created.json()["source_id"]

    payload = {
        "decision_status": "ALLOWED",
        "fetch_metadata": True,
        "basis_type": "USER_PROVIDED",
        "review_notes": "Integration test approval",
    }
    decision = client.post(
        f"/api/v1/sources/{source_id}/policy-decisions",
        json=payload,
        headers={"X-Correlation-ID": "source-api-integration-test"},
    )
    assert decision.status_code == 201
    decision_data = decision.json()
    assert decision_data["policy_version"] == 1
    assert decision_data["reviewed_by"] == "integration-test-actor"

    history = client.get(f"/api/v1/sources/{source_id}/policy-decisions")
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["id"] == decision_data["id"]

    with session_factory() as session:
        audit = session.execute(
            select(SourceAuditEvent).where(
                SourceAuditEvent.policy_decision_id == decision_data["id"]
            )
        ).scalar_one()
        assert audit.action == "SOURCE_POLICY_DECISION_CREATED"
        assert audit.correlation_id == "source-api-integration-test"
        assert audit.policy_version == 1


def test_concurrent_policy_decisions_receive_sequential_versions(source_api_client):
    client, _ = source_api_client
    created = client.post("/api/v1/sources", json=_source_payload())
    assert created.status_code == 201
    source_id = created.json()["source_id"]
    payload = {
        "decision_status": "ALLOWED",
        "fetch_metadata": True,
        "basis_type": "USER_PROVIDED",
    }

    def submit_decision():
        with TestClient(app, client=("127.0.0.1", 50001)) as concurrent_client:
            return concurrent_client.post(
                f"/api/v1/sources/{source_id}/policy-decisions",
                json=payload,
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(lambda _: submit_decision(), range(2)))

    assert [response.status_code for response in responses] == [201, 201]
    versions = [response.json()["policy_version"] for response in responses]
    assert sorted(versions) == [1, 2]


def test_source_endpoint_rejects_unsafe_url(source_api_client):
    client, _ = source_api_client
    response = client.post(
        "/api/v1/sources",
        json=_source_payload("file:///C:/Windows/win.ini"),
    )
    assert response.status_code == 422

    private_host = client.post(
        "/api/v1/sources",
        json=_source_payload("http://127.0.0.1/internal"),
    )
    assert private_host.status_code == 422


def test_source_read_endpoints_reject_non_loopback_clients(source_api_client):
    client, _ = source_api_client
    created = client.post("/api/v1/sources", json=_source_payload())
    assert created.status_code == 201
    source_id = created.json()["source_id"]

    with TestClient(app, client=("192.0.2.11", 50003)) as remote_client:
        listing = remote_client.get("/api/v1/sources")
        detail = remote_client.get(f"/api/v1/sources/{source_id}")
        history = remote_client.get(
            f"/api/v1/sources/{source_id}/policy-decisions"
        )

    assert listing.status_code == 403
    assert detail.status_code == 403
    assert history.status_code == 403


def test_mutation_endpoints_reject_non_loopback_clients(source_api_client):
    _, _ = source_api_client
    with TestClient(app, client=("192.0.2.10", 50000)) as remote_client:
        response = remote_client.post(
            "/api/v1/sources",
            json=_source_payload(),
        )
    assert response.status_code == 403


def test_unknown_source_returns_404(source_api_client):
    client, _ = source_api_client
    missing_id = str(uuid4())

    detail = client.get(f"/api/v1/sources/{missing_id}")
    assert detail.status_code == 404

    history = client.get(f"/api/v1/sources/{missing_id}/policy-decisions")
    assert history.status_code == 404

    decision = client.post(
        f"/api/v1/sources/{missing_id}/policy-decisions",
        json={
            "decision_status": "DENIED",
            "basis_type": "TERMS_REVIEW",
        },
    )
    assert decision.status_code == 404


def test_mutations_are_forbidden_when_disabled(
    source_api_client,
    monkeypatch: pytest.MonkeyPatch,
):
    client, _ = source_api_client
    monkeypatch.setattr(
        sources_endpoint,
        "get_settings",
        lambda: SimpleNamespace(
            environment="development",
            source_registry_mutations_enabled=False,
            source_registry_actor_id="integration-test-actor",
        ),
    )

    response = client.post("/api/v1/sources", json=_source_payload())
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("params", "expected_status"),
    [
        ({"limit": 0}, 422),
        ({"limit": 101}, 422),
        ({"cursor": "not-a-valid-cursor"}, 422),
    ],
)
def test_source_list_rejects_invalid_pagination(
    source_api_client,
    params: dict,
    expected_status: int,
):
    client, _ = source_api_client
    response = client.get("/api/v1/sources", params=params)
    assert response.status_code == expected_status
