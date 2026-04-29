from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from app.core.config import settings
from app.domain.models import AnalysisResult
from app.storage.session_store import SessionStore


router = APIRouter(prefix="/api/runs", tags=["runs"])
store = SessionStore(settings.run_db_path)


@router.get("")
def list_runs(limit: int = Query(default=20, ge=1, le=100)) -> list[dict[str, str]]:
    return store.list_runs(limit=limit)


@router.get("/{run_id}", response_model=AnalysisResult)
def get_run(run_id: str) -> AnalysisResult:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.delete("/{run_id}", status_code=204)
def delete_run(run_id: str) -> Response:
    deleted = store.delete_run(run_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Run not found")
    return Response(status_code=204)
