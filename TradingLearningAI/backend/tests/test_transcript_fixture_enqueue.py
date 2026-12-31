from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.schemas.ingestion import IngestionCreate
from app.services import ingestion_job_service, transcript_fixture_service


def _policy(**overrides):
    values = {
        "decision_status": "ALLOWED",
        "retention_until": datetime.now(UTC) + timedelta(days=30),
        "transcribe": True,
        "store_full_text": True,
        "store_excerpt": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _payload(**overrides):
    values = {
        "job_type": "TRANSCRIPT_IMPORT",
        "adapter_name": "transcript_fixture",
        "adapter_version": "1",
        "options": {"fixture_path": "sample.json"},
    }
    values.update(overrides)
    return IngestionCreate(**values)


def test_transcript_adapter_requires_transcribe_and_full_text_permission():
    capabilities = set(
        ingestion_job_service.ADAPTER_REGISTRY[("transcript_fixture", "1")]
    )
    assert ingestion_job_service._policy_allows_job(
        _policy(), "TRANSCRIPT_IMPORT", capabilities
    )
    assert not ingestion_job_service._policy_allows_job(
        _policy(transcribe=False), "TRANSCRIPT_IMPORT", capabilities
    )
    assert not ingestion_job_service._policy_allows_job(
        _policy(store_full_text=False), "TRANSCRIPT_IMPORT", capabilities
    )


def test_excerpt_permission_is_independent_of_full_transcript_permission():
    capabilities = set(
        ingestion_job_service.ADAPTER_REGISTRY[("transcript_fixture", "1")]
    )
    assert ingestion_job_service._policy_allows_job(
        _policy(store_excerpt=False), "TRANSCRIPT_IMPORT", capabilities
    )


def test_transcript_import_requires_registered_adapter_and_exact_options(
    tmp_path, monkeypatch
):
    fixture_root = tmp_path / "fixtures"
    fixture_root.mkdir()
    (fixture_root / "sample.json").write_text("{}", encoding="utf-8")
    settings = SimpleNamespace(
        transcript_fixture_root=str(fixture_root),
    )
    monkeypatch.setattr(transcript_fixture_service, "get_settings", lambda: settings)

    ingestion_job_service._validate_transcript_request(_payload())

    with pytest.raises(ingestion_job_service.IngestionError) as exc:
        ingestion_job_service._validate_transcript_request(
            _payload(adapter_name="arbitrary_adapter")
        )
    assert exc.value.code == "ADAPTER_UNAVAILABLE"

    with pytest.raises(ingestion_job_service.IngestionError) as exc:
        ingestion_job_service._validate_transcript_request(
            _payload(options={"fixture_path": "sample.json", "url": "https://example.com"})
        )
    assert exc.value.code == "INVALID_FIXTURE_OPTIONS"


@pytest.mark.parametrize("fixture_path", ["../outside.json", "/tmp/outside.json"])
def test_transcript_import_rejects_unsafe_fixture_paths(
    tmp_path, monkeypatch, fixture_path
):
    fixture_root = tmp_path / "fixtures"
    fixture_root.mkdir()
    monkeypatch.setattr(
        transcript_fixture_service,
        "get_settings",
        lambda: SimpleNamespace(transcript_fixture_root=str(fixture_root)),
    )
    with pytest.raises(ingestion_job_service.IngestionError) as exc:
        ingestion_job_service._validate_transcript_request(
            _payload(options={"fixture_path": fixture_path})
        )
    assert exc.value.code == "INVALID_FIXTURE_PATH"
