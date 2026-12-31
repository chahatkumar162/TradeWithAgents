from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TLAI_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "TradingLearningAI API"
    app_version: str = "0.1.0"
    environment: str = "development"
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"
    database_url: str | None = Field(default=None, repr=False)
    redis_url: str | None = Field(default=None, repr=False)
    dhan_client_id: str | None = Field(default=None, repr=False)
    dhan_api_key: str | None = Field(default=None, repr=False)
    dhan_api_secret: str | None = Field(default=None, repr=False)
    dhan_redirect_url: str | None = Field(default=None, repr=False)
    dhan_auth_admin_key: str | None = Field(default=None, repr=False)
    dhan_token_encryption_key: str | None = Field(default=None, repr=False)
    source_registry_mutations_enabled: bool = False
    source_registry_actor_id: str = "local-development-service"
    ingestion_worker_id: str | None = Field(default=None, repr=False)
    ingestion_lease_seconds: int = Field(default=60, ge=30, le=300)
    ingestion_heartbeat_seconds: int = Field(default=15, ge=5, le=120)
    ingestion_poll_seconds: float = Field(default=1.5, ge=1.0, le=2.0)
    transcript_fixture_root: str = "data/transcript_fixtures"
    artifact_storage_root: str = "data/artifacts"
    transcript_fixture_max_bytes: int = Field(
        default=10_485_760, ge=1024, le=52_428_800
    )
    transcript_fixture_max_segments: int = Field(default=20_000, ge=1, le=100_000)


@lru_cache
def get_settings() -> Settings:
    return Settings()
