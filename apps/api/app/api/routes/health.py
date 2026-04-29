from fastapi import APIRouter, Query

from app.services.llm_client import LLMClient


router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/semantic-health")
def semantic_health(probe: bool = Query(default=False)) -> dict[str, object]:
    client = LLMClient()
    return client.semantic_health_snapshot(probe=probe)
