from typing import Literal
from fastapi import APIRouter
from pydantic import BaseModel


router = APIRouter(prefix="/health", tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "tradinglearningai-api"

@router.get("/live", response_model=HealthResponse)
async def liveness() -> HealthResponse:
    return HealthResponse()

@router.get("/ready", response_model=HealthResponse)
async def readiness() -> HealthResponse:
    # Process-only readiness until dependency checks are implemented.
    return HealthResponse()
