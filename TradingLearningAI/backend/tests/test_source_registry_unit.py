from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.source import PolicyDecisionCreate, SourceCreate
from app.services.source_registry_service import (
    normalize_source_uri,
    policy_allows_operation,
)


def test_source_uri_normalizes_host_and_tracking_parameters():
    submitted, canonical = normalize_source_uri(
        "HTTPS://Example.COM/research?id=42&utm_source=newsletter#section"
    )

    assert submitted == "https://example.com/research?id=42&utm_source=newsletter"
    assert canonical == "https://example.com/research?id=42"


@pytest.mark.parametrize(
    "uri",
    [
        "file:///C:/Windows/win.ini",
        "ftp://example.com/file.pdf",
        "https://user:password@example.com/private",
        "https://example.com/?access_token=secret",
        "https://example.com:8443/private",
        "http://localhost/resource",
        "https://127.0.0.1/private",
        "https://10.0.0.8/private",
        "https://[::1]/private",
        "https://192.168.1.10/private",
    ],
)
def test_source_registration_schema_rejects_unsafe_uri(uri):
    with pytest.raises(ValidationError):
        SourceCreate(source_type="ARTICLE", uri=uri)


def test_source_metadata_rejects_nested_secret_keys():
    with pytest.raises(ValidationError):
        SourceCreate(
            source_type="ARTICLE",
            uri="https://example.com/article",
            metadata={"provider": {"access_token": "do-not-store"}},
        )


def test_reference_only_policy_requires_explicit_operation_and_adapter_support():
    policy = SimpleNamespace(
        decision_status="REFERENCE_ONLY",
        retention_until=None,
        fetch_metadata=True,
        download_content=False,
        store_excerpt=False,
    )

    assert policy_allows_operation(
        policy, "fetch_metadata", adapter_capabilities={"fetch_metadata"}
    )
    assert not policy_allows_operation(
        policy, "download_content", adapter_capabilities={"download_content"}
    )
    assert not policy_allows_operation(
        policy, "fetch_metadata", adapter_capabilities=set()
    )
    # Even a malformed/legacy REFERENCE_ONLY row cannot authorize content use.
    policy.download_content = True
    assert not policy_allows_operation(
        policy, "download_content", adapter_capabilities={"download_content"}
    )


def test_expired_policy_denies_operation():
    policy = SimpleNamespace(
        decision_status="ALLOWED",
        retention_until=datetime.now(UTC) - timedelta(seconds=1),
        fetch_metadata=True,
    )

    assert not policy_allows_operation(
        policy, "fetch_metadata", adapter_capabilities={"fetch_metadata"}
    )


def test_reference_only_policy_cannot_enable_content_operations():
    with pytest.raises(ValidationError):
        PolicyDecisionCreate(
            decision_status="REFERENCE_ONLY",
            download_content=True,
            basis_type="TERMS_REVIEW",
        )


def test_non_permitting_policy_cannot_enable_operations():
    with pytest.raises(ValidationError):
        PolicyDecisionCreate(
            decision_status="DENIED",
            fetch_metadata=True,
            basis_type="TERMS_REVIEW",
        )
