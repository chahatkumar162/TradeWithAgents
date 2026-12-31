import ipaddress
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SourceType = Literal[
    "YOUTUBE_VIDEO", "YOUTUBE_CHANNEL", "PDF", "ARTICLE",
    "WEBINAR", "BOOK_REFERENCE", "RESEARCH_PAPER", "OTHER",
]
PolicyStatus = Literal[
    "ALLOWED", "REFERENCE_ONLY", "DENIED", "REVIEW_REQUIRED", "EXPIRED", "REVOKED",
]
BasisType = Literal[
    "USER_PROVIDED", "LICENSE", "PUBLIC_DOMAIN", "OPEN_LICENSE",
    "WRITTEN_PERMISSION", "TERMS_REVIEW", "OTHER",
]


class SourceCreate(BaseModel):
    source_type: SourceType
    uri: str = Field(min_length=8, max_length=2048)
    title: str | None = Field(default=None, max_length=500)
    author_or_publisher: str | None = Field(default=None, max_length=300)
    language: str | None = Field(default=None, max_length=35)
    published_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("uri")
    @classmethod
    def validate_uri(cls, value: str) -> str:
        from urllib.parse import urlsplit

        parts = urlsplit(value.strip())
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            raise ValueError("Only absolute HTTP(S) source URLs are accepted.")
        if parts.username is not None or parts.password is not None:
            raise ValueError("Credentials embedded in a source URL are not allowed.")
        host = parts.hostname.rstrip(".").lower()
        if host == "localhost" or host.endswith(
            (".localhost", ".local", ".internal")
        ):
            raise ValueError("Local or internal source hosts are not accepted.")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and (
            not address.is_global or address.is_multicast or address.is_reserved
        ):
            raise ValueError(
                "Non-public IP addresses are not accepted as source hosts."
            )
        if parts.port not in (None, 80, 443):
            raise ValueError("Non-standard URL ports are not accepted.")
        from urllib.parse import parse_qsl

        sensitive_terms = (
            "token", "secret", "password", "auth", "session", "api_key",
            "signature",
        )
        query_pairs = parse_qsl(parts.query, keep_blank_values=True)
        if any(
            any(term in key.lower() for term in sensitive_terms)
            for key, _ in query_pairs
        ):
            raise ValueError("Credential-bearing URL query parameters are not allowed.")
        if any(ord(char) < 32 for char in value):
            raise ValueError("Control characters are not allowed in source URLs.")
        return value.strip()

    @field_validator("metadata")
    @classmethod
    def reject_sensitive_metadata(cls, value: dict[str, Any]) -> dict[str, Any]:
        forbidden = (
            "token", "authorization", "cookie", "password", "secret", "api_key"
        )

        def inspect(item: Any) -> None:
            if isinstance(item, dict):
                for key, nested in item.items():
                    normalized = str(key).lower()
                    if any(term in normalized for term in forbidden):
                        raise ValueError(
                            "Sensitive credentials are not allowed in source metadata."
                        )
                    inspect(nested)
            elif isinstance(item, list):
                for nested in item:
                    inspect(nested)

        inspect(value)
        return value


class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_type: str
    submitted_uri: str
    canonical_uri: str
    native_source_id: str | None
    title: str | None
    author_or_publisher: str | None
    language: str | None
    published_at: datetime | None
    discovered_at: datetime
    source_status: str
    source_metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class SourceCreateResponse(BaseModel):
    source_id: UUID
    canonical_uri: str
    status: str
    created: bool
    created_at: datetime


class PolicyDecisionCreate(BaseModel):
    decision_status: PolicyStatus
    fetch_metadata: bool = False
    download_content: bool = False
    transcribe: bool = False
    store_full_text: bool = False
    store_excerpt: bool = False
    embed: bool = False
    use_for_training: bool = False
    redistribute: bool = False
    retention_until: datetime | None = None
    attribution_text: str | None = None
    basis_type: BasisType
    basis_reference: str | None = Field(default=None, max_length=2048)
    review_notes: str | None = None

    @model_validator(mode="after")
    def validate_policy_flags(self):
        if self.decision_status in {"DENIED", "REVIEW_REQUIRED", "EXPIRED", "REVOKED"}:
            if any((
                self.fetch_metadata, self.download_content, self.transcribe,
                self.store_full_text, self.store_excerpt, self.embed,
                self.use_for_training, self.redistribute,
            )):
                raise ValueError("Non-permitting decisions cannot enable operations.")
        if self.decision_status == "REFERENCE_ONLY":
            reference_only_flags = (
                self.download_content,
                self.transcribe,
                self.store_full_text,
                self.store_excerpt,
                self.embed,
                self.use_for_training,
                self.redistribute,
            )
            if any(reference_only_flags):
                raise ValueError(
                    "REFERENCE_ONLY decisions may permit metadata retrieval only."
                )
        if self.store_full_text and not self.download_content:
            raise ValueError("Full-text storage requires content-download permission.")
        if self.transcribe and not self.download_content:
            raise ValueError("Transcription requires content-download permission.")
        return self


class PolicyDecisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID
    policy_version: int
    decision_status: str
    fetch_metadata: bool
    download_content: bool
    transcribe: bool
    store_full_text: bool
    store_excerpt: bool
    embed: bool
    use_for_training: bool
    redistribute: bool
    retention_until: datetime | None
    attribution_text: str | None
    basis_type: str
    basis_reference: str | None
    review_notes: str | None
    reviewed_by: str
    reviewed_at: datetime
    created_at: datetime
