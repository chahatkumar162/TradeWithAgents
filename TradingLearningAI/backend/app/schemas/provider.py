from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProviderHealthResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    health_status: str
    last_checked_at: datetime | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    response_latency_ms: int | None = None
    consecutive_failures: int = 0
    last_error: str | None = None
    updated_at: datetime | None = None


class ProviderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    provider_code: str
    display_name: str
    provider_type: str
    market: str
    capabilities: list[str]
    priority: int
    is_enabled: bool


class ProviderWithHealthResponse(ProviderResponse):
    health: ProviderHealthResponse | None = None


class ProviderHealthLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    health_status: str
    checked_at: datetime
    response_latency_ms: int | None = None
    http_status_code: int | None = None
    error_message: str | None = None


class ProviderHealthHistoryResponse(BaseModel):
    provider_code: str
    items: list[ProviderHealthLogResponse]
    limit: int = Field(ge=1, le=200)
