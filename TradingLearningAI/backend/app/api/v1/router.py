from fastapi import APIRouter

from app.api.v1.endpoints import dhan_auth, health, ingestions, providers, sources

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(providers.router)
api_router.include_router(dhan_auth.router)
api_router.include_router(sources.router)
api_router.include_router(ingestions.router)
