import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from fastapi import FastAPI
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)
@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    logger.info("Starting %s (%s)", settings.app_name, settings.environment)
    yield
    logger.info("Shutting down %s", settings.app_name)
app = FastAPI(title=settings.app_name, version=settings.app_version, description="Research, ML and trading education API. No live broker order execution.", lifespan=lifespan)
app.include_router(api_router, prefix=settings.api_v1_prefix)
register_exception_handlers(app)
@app.get("/", tags=["root"])
async def root() -> dict[str, str]:
    return {"service": "TradingLearningAI API", "status": "running", "docs": "/docs"}
