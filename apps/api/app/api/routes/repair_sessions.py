from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response

from app.domain.models import RepairActionRequest, RepairSession, RepairSessionListItem, RepairSessionRequest, TaskProgress
from app.services.agents.repair_runtime import RepairRuntime
from app.services.task_service import TaskService


router = APIRouter(prefix="/api/repair-sessions", tags=["repair-sessions"])
runtime = RepairRuntime()
task_service = TaskService()


@router.get("", response_model=list[RepairSessionListItem])
def list_repair_sessions(limit: int = Query(default=20, ge=1, le=100)) -> list[RepairSessionListItem]:
    return runtime.list_sessions(limit=limit)


@router.post("", response_model=RepairSession)
def create_repair_session(payload: RepairSessionRequest) -> RepairSession:
    return runtime.create_session(payload)


@router.post("/submit", response_model=str)
async def submit_repair_session(payload: RepairSessionRequest, background_tasks: BackgroundTasks) -> str:
    task_id = task_service.create_task("Initializing repair session...")
    background_tasks.add_task(task_service.run_repair_session_task, task_id, payload)
    return task_id


@router.get("/{session_id}", response_model=RepairSession)
def get_repair_session(session_id: str) -> RepairSession:
    return runtime.get_session(session_id)


@router.post("/{session_id}/approve-and-continue", response_model=RepairSession)
def approve_and_continue(session_id: str, payload: RepairActionRequest) -> RepairSession:
    return runtime.approve_and_continue(session_id, payload)


@router.post("/{session_id}/approve-submit", response_model=str)
async def approve_and_continue_submit(session_id: str, payload: RepairActionRequest, background_tasks: BackgroundTasks) -> str:
    task_id = task_service.create_task("Applying patch...")
    background_tasks.add_task(task_service.run_approve_and_continue_task, task_id, session_id, payload)
    return task_id


@router.post("/{session_id}/reject", response_model=RepairSession)
def reject_repair_proposal(session_id: str, payload: RepairActionRequest) -> RepairSession:
    return runtime.reject(session_id, payload)


@router.post("/{session_id}/manual-edit-and-continue", response_model=RepairSession)
def manual_edit_and_continue(session_id: str, payload: RepairActionRequest) -> RepairSession:
    return runtime.manual_edit_and_continue(session_id, payload)


@router.post("/{session_id}/manual-submit", response_model=str)
async def manual_edit_submit(session_id: str, payload: RepairActionRequest, background_tasks: BackgroundTasks) -> str:
    task_id = task_service.create_task("Processing manual edits...")
    background_tasks.add_task(task_service.run_manual_edit_task, task_id, session_id, payload)
    return task_id


@router.post("/{session_id}/cancel", response_model=RepairSession)
def cancel_repair_session(session_id: str) -> RepairSession:
    return runtime.cancel(session_id)


@router.delete("/{session_id}", status_code=204)
def delete_repair_session(session_id: str) -> Response:
    runtime.delete_session(session_id)
    return Response(status_code=204)
