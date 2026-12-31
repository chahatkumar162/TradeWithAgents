from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.services.ingestion_job_service import (
    ADAPTER_REGISTRY,
    CONTENT_JOB_TYPES,
    JOB_OPERATIONS,
)
from app.services.source_registry_service import policy_allows_operation


def test_all_four_job_types_have_explicit_operation_mapping():
    assert set(JOB_OPERATIONS) == {
        "METADATA_ONLY",
        "CONTENT_IMPORT",
        "TRANSCRIPT_IMPORT",
        "DOCUMENT_PARSE",
    }
    assert CONTENT_JOB_TYPES == {
        "CONTENT_IMPORT",
        "TRANSCRIPT_IMPORT",
        "DOCUMENT_PARSE",
    }


def test_adapter_allowlist_is_static_and_contains_only_implemented_adapters():
    assert ADAPTER_REGISTRY[("metadata_noop", "1")] == frozenset({"fetch_metadata"})
    assert ADAPTER_REGISTRY[("transcript_fixture", "1")] == frozenset(
        {"transcribe", "store_full_text", "store_excerpt"}
    )
    assert set(ADAPTER_REGISTRY) == {
        ("metadata_noop", "1"),
        ("transcript_fixture", "1"),
    }


def test_reference_only_policy_allows_metadata_only():
    policy = SimpleNamespace(
        decision_status="REFERENCE_ONLY",
        retention_until=None,
        fetch_metadata=True,
        download_content=True,
    )
    assert policy_allows_operation(
        policy,
        "fetch_metadata",
        adapter_capabilities={"fetch_metadata"},
    )
    assert not policy_allows_operation(
        policy,
        "download_content",
        adapter_capabilities={"download_content"},
    )


def test_expired_policy_is_denied():
    policy = SimpleNamespace(
        decision_status="ALLOWED",
        retention_until=datetime.now(UTC) - timedelta(seconds=1),
        fetch_metadata=True,
    )
    assert not policy_allows_operation(
        policy,
        "fetch_metadata",
        adapter_capabilities={"fetch_metadata"},
    )
