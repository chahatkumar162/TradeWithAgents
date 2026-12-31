import os
import uuid

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
import app.models

from app.models.market_data_source import MarketDataSource
from app.models.market_data_source_health import (
    MarketDataSourceHealth,
    MarketDataSourceHealthLog,
)
from app.services.provider_health_service import record_health_check


def setup_database():
    database_url = os.getenv("TLAI_TEST_DATABASE_URL")

    if not database_url:
        raise RuntimeError("TLAI_TEST_DATABASE_URL is not configured.")

    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False)


def test_healthy_provider_creates_snapshot_and_log():
    SessionLocal = setup_database()

    with SessionLocal() as session:
        source = MarketDataSource(
            provider_code=f"TEST_HEALTHY_{uuid.uuid4().hex[:8]}",
            display_name="Test Healthy Provider",
            provider_type="BROKER",
            market="INDIA",
        )
        session.add(source)
        session.flush()

        health = record_health_check(
            session,
            source_id=source.id,
            health_status="HEALTHY",
            response_latency_ms=120,
            http_status_code=200,
        )
        

        assert health.health_status == "HEALTHY"
        assert health.consecutive_failures == 0

        logs = session.execute(
            select(MarketDataSourceHealthLog).where(
                MarketDataSourceHealthLog.source_id == source.id
            )
        ).scalars().all()

        assert len(logs) == 1
        assert logs[0].http_status_code == 200


def test_failed_provider_increments_failure_counter():
    SessionLocal = setup_database()

    with SessionLocal() as session:
        source = MarketDataSource(
            provider_code=f"TEST_FAILURE_{uuid.uuid4().hex[:8]}",
            display_name="Test Failure Provider",
            provider_type="BROKER",
            market="INDIA",
        )
        session.add(source)
        session.flush()

        first = record_health_check(
            session,
            source_id=source.id,
            health_status="DOWN",
            error_message="Connection timeout",
        )

        second = record_health_check(
            session,
            source_id=source.id,
            health_status="DOWN",
            error_message="Connection timeout",
        )
        

        assert second.consecutive_failures == 2
        assert second.last_error == "Connection timeout"


def test_healthy_check_resets_failure_counter():
    SessionLocal = setup_database()

    with SessionLocal() as session:
        source = MarketDataSource(
            provider_code=f"TEST_RECOVERY_{uuid.uuid4().hex[:8]}",
            display_name="Test Recovery Provider",
            provider_type="BROKER",
            market="INDIA",
        )
        session.add(source)
        session.flush()

        record_health_check(
            session,
            source_id=source.id,
            health_status="DOWN",
        )

        health = record_health_check(
            session,
            source_id=source.id,
            health_status="HEALTHY",
            response_latency_ms=80,
        )
        

        assert health.consecutive_failures == 0
        assert health.last_error is None


def test_invalid_status_is_rejected():
    SessionLocal = setup_database()

    with SessionLocal() as session:
        try:
            record_health_check(
                session,
                source_id=1,
                health_status="INVALID",
            )
        except ValueError as exc:
            assert "Invalid health status" in str(exc)
        else:
            raise AssertionError("Invalid status was accepted")


def test_negative_latency_is_rejected():
    SessionLocal = setup_database()

    with SessionLocal() as session:
        try:
            record_health_check(
                session,
                source_id=1,
                health_status="HEALTHY",
                response_latency_ms=-1,
            )
        except ValueError as exc:
            assert "latency" in str(exc)
        else:
            raise AssertionError("Negative latency was accepted")


def test_invalid_http_status_is_rejected():
    SessionLocal = setup_database()

    with SessionLocal() as session:
        try:
            record_health_check(
                session,
                source_id=1,
                health_status="HEALTHY",
                http_status_code=700,
            )
        except ValueError as exc:
            assert "HTTP status" in str(exc)
        else:
            raise AssertionError("Invalid HTTP status was accepted")


def test_unknown_provider_is_rejected():
    SessionLocal = setup_database()

    with SessionLocal() as session:
        try:
            record_health_check(
                session,
                source_id=999999,
                health_status="HEALTHY",
            )
        except ValueError as exc:
            assert "does not exist" in str(exc)
        else:
            raise AssertionError("Unknown provider was accepted")
