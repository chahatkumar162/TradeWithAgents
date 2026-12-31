from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.learning_source import (
    LearningSource,
    SourceAuditEvent,
    SourcePolicyDecision,
)
from app.schemas.source import PolicyDecisionCreate, SourceCreate

TRACKING_PARAMS = {
    "fbclid", "gclid", "mc_cid", "mc_eid",
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "utm_id", "utm_name", "utm_reader", "utm_referrer", "utm_pubreferrer",
    "utm_sourcetype", "utm_marketing_tactic",
}
OPERATION_FIELDS = {
    "fetch_metadata", "download_content", "transcribe", "store_full_text",
    "store_excerpt", "embed", "use_for_training", "redistribute",
}


def normalize_source_uri(uri: str) -> tuple[str, str]:
    parts = urlsplit(uri.strip())
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError("Source URL must contain a hostname.")
    port = parts.port
    if port not in (None, 80, 443):
        raise ValueError("Non-standard URL ports are not accepted.")
    netloc = host
    if ":" in host and not host.startswith("["):
        netloc = f"[{host}]"
    is_default_http_port = parts.scheme.lower() == "http" and port == 80
    is_default_https_port = parts.scheme.lower() == "https" and port == 443
    if port and not (is_default_http_port or is_default_https_port):
        netloc = f"{netloc}:{port}"
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    sensitive_terms = (
        "token", "secret", "password", "auth", "session", "api_key",
        "signature",
    )
    if any(
        any(term in key.lower() for term in sensitive_terms)
        for key, _ in query_pairs
    ):
        raise ValueError("Credential-bearing URL query parameters are not allowed.")
    query = [
        (key, value)
        for key, value in query_pairs
        if key.lower() not in TRACKING_PARAMS
    ]
    canonical = urlunsplit(
        (
            parts.scheme.lower(),
            netloc,
            parts.path or "/",
            urlencode(query, doseq=True),
            "",
        )
    )
    submitted = urlunsplit(
        (parts.scheme.lower(), netloc, parts.path or "/", parts.query, "")
    )
    return submitted, canonical


def record_audit(
    session: Session, *, actor_id: str, action: str, object_type: str,
    object_id: str, correlation_id: str | None = None,
    policy_decision_id: UUID | None = None, policy_version: int | None = None,
    metadata: dict | None = None,
) -> SourceAuditEvent:
    event = SourceAuditEvent(
        actor_id=actor_id, action=action, object_type=object_type, object_id=object_id,
        correlation_id=correlation_id, policy_decision_id=policy_decision_id,
        policy_version=policy_version, event_metadata=metadata or {},
    )
    session.add(event)
    return event


def register_source(
    session: Session, payload: SourceCreate, *, actor_id: str,
    correlation_id: str | None = None,
) -> tuple[LearningSource, bool]:
    submitted, canonical = normalize_source_uri(payload.uri)
    existing = session.execute(
        select(LearningSource).where(
            LearningSource.source_type == payload.source_type,
            LearningSource.canonical_uri == canonical,
        )
    ).scalar_one_or_none()
    if existing:
        return existing, False

    source = LearningSource(
        source_type=payload.source_type,
        submitted_uri=submitted,
        canonical_uri=canonical,
        title=payload.title,
        author_or_publisher=payload.author_or_publisher,
        language=payload.language,
        published_at=payload.published_at,
        source_status="REVIEW_REQUIRED",
        source_metadata=payload.metadata,
    )
    session.add(source)
    try:
        session.flush()
    except IntegrityError:
        # A concurrent request may have inserted the same unique identity.
        session.rollback()
        existing = session.execute(
            select(LearningSource).where(
                LearningSource.source_type == payload.source_type,
                LearningSource.canonical_uri == canonical,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing, False
        raise

    record_audit(
        session,
        actor_id=actor_id,
        action="SOURCE_REGISTERED",
        object_type="LEARNING_SOURCE",
        object_id=str(source.id),
        correlation_id=correlation_id,
        metadata={"source_type": source.source_type, "canonical_uri": canonical},
    )
    session.commit()
    session.refresh(source)
    return source, True


def create_policy_decision(
    session: Session, source_id: UUID, payload: PolicyDecisionCreate, *,
    actor_id: str, correlation_id: str | None = None,
) -> SourcePolicyDecision:
    # Serialize version allocation per source. The unique constraint remains
    # the final integrity guard if another writer bypasses this service.
    source = session.execute(
        select(LearningSource)
        .where(LearningSource.id == source_id)
        .with_for_update()
    ).scalar_one_or_none()
    if source is None:
        raise LookupError("Source not found.")

    latest_version = session.execute(
        select(func.max(SourcePolicyDecision.policy_version)).where(
            SourcePolicyDecision.source_id == source_id
        )
    ).scalar_one()
    version = (latest_version or 0) + 1

    decision = SourcePolicyDecision(
        source_id=source_id,
        policy_version=version,
        **payload.model_dump(),
        reviewed_by=actor_id,
    )
    session.add(decision)
    session.flush()
    record_audit(
        session, actor_id=actor_id, action="SOURCE_POLICY_DECISION_CREATED",
        object_type="LEARNING_SOURCE", object_id=str(source_id),
        correlation_id=correlation_id, policy_decision_id=decision.id,
        policy_version=version,
        metadata={"decision_status": decision.decision_status},
    )
    session.commit()
    session.refresh(decision)
    return decision


def get_current_policy(
    session: Session, source_id: UUID
) -> SourcePolicyDecision | None:
    return session.execute(
        select(SourcePolicyDecision)
        .where(SourcePolicyDecision.source_id == source_id)
        .order_by(SourcePolicyDecision.policy_version.desc())
        .limit(1)
    ).scalar_one_or_none()


def policy_allows_operation(
    decision: SourcePolicyDecision | None, operation: str, *,
    adapter_capabilities: set[str], now: datetime | None = None,
) -> bool:
    if operation not in OPERATION_FIELDS or decision is None:
        return False
    current_time = now or datetime.now(UTC)
    if decision.decision_status not in {"ALLOWED", "REFERENCE_ONLY"}:
        return False
    if (
        decision.retention_until is not None
        and decision.retention_until <= current_time
    ):
        return False
    if decision.decision_status == "REFERENCE_ONLY" and operation != "fetch_metadata":
        return False
    return bool(
        getattr(decision, operation, False) and operation in adapter_capabilities
    )
