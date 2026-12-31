from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

JobType = Literal[
    "METADATA_ONLY", "CONTENT_IMPORT", "TRANSCRIPT_IMPORT", "DOCUMENT_PARSE"
]


class IngestionCreate(BaseModel):
    job_type: JobType
    adapter_name: str = Field(
        min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_-]*$"
    )
    adapter_version: str = Field(min_length=1, max_length=40)
    options: dict[str, Any] = Field(default_factory=dict)

    @field_validator("options")
    @classmethod
    def validate_options(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(str(value)) > 4000:
            raise ValueError("Ingestion options exceed the 4 KB limit.")
        forbidden = (
            "token",
            "secret",
            "password",
            "authorization",
            "cookie",
            "api_key",
        )

        def inspect(item: Any) -> None:
            if isinstance(item, dict):
                for key, nested in item.items():
                    if any(term in str(key).lower() for term in forbidden):
                        raise ValueError("Sensitive values are not allowed in options.")
                    inspect(nested)
            elif isinstance(item, list):
                for nested in item:
                    inspect(nested)

        inspect(value)
        return value


class IngestionAttemptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    attempt_number: int
    worker_id: str
    status: str
    started_at: datetime
    heartbeat_at: datetime | None
    finished_at: datetime | None
    error_code: str | None
    error_summary: str | None
    retryable: bool | None
    retry_decision: str | None


class IngestionRead(BaseModel):
    id: UUID
    source_id: UUID
    job_type: str
    adapter_name: str
    adapter_version: str
    policy_decision_id: UUID
    policy_version: int
    status: str
    attempt_count: int
    max_attempts: int
    next_retry_at: datetime | None
    requested_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime
    error_code: str | None
    error_summary: str | None
    correlation_id: str | None
    result_summary: dict[str, Any]
    attempts: list[IngestionAttemptRead] = Field(default_factory=list)


class IngestionAccepted(BaseModel):
    id: UUID
    status: str
    replayed: bool
    status_url: str
