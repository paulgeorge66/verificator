from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import JSONResponse

from app.core.errors import ApiDomainError
from app.domain.models import AnalysisRequest, AnalysisResult, TaskProgress
from app.services.analysis_pipeline import run_analysis
from app.services.task_service import TaskService


router = APIRouter(prefix="/api", tags=["analysis"])
task_service = TaskService()


@router.post("/analysis", response_model=AnalysisResult)
def analyze(payload: AnalysisRequest) -> AnalysisResult:
    try:
        return run_analysis(payload)
    except ApiDomainError as err:
        return JSONResponse(
            status_code=422 if err.code in {"UNSUPPORTED_SIMULATOR", "INVALID_INCLUDE_DIR", "INVALID_EXTRA_FILE"} else 409,
            content={"code": err.code, "message": err.message, "details": err.details},
        )


@router.post("/analysis/submit", response_model=str)
async def submit_analysis(payload: AnalysisRequest, background_tasks: BackgroundTasks) -> str:
    task_id = task_service.create_task("Starting analysis...")
    background_tasks.add_task(task_service.run_analysis_task, task_id, payload)
    return task_id


@router.get("/tasks/{task_id}", response_model=TaskProgress)
async def get_task_status(task_id: str) -> TaskProgress:
    task = task_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task
