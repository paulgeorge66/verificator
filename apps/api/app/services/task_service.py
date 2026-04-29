from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
import uuid
from typing import Any, Callable

from app.core.config import settings
from app.domain.models import AnalysisRequest, AnalysisResult, RepairSessionRequest, TaskProgress
from app.services.agents.runtime import AnalysisRuntime
from app.services.agents.repair_runtime import RepairRuntime
from app.storage.task_store import TaskStore

logger = logging.getLogger(__name__)

class TaskService:
    def __init__(self) -> None:
        self.task_store = TaskStore(settings.run_db_path)
        self.analysis_runtime = AnalysisRuntime()
        self.repair_runtime = RepairRuntime()

    def create_task(self, summary: str | None = None) -> str:
        task_id = uuid.uuid4().hex
        task = TaskProgress(
            task_id=task_id,
            status="pending",
            progress=0,
            summary=summary or "正在初始化任务...",
            updated_at=datetime.now(timezone.utc),
        )
        self.task_store.save_task(task)
        return task_id

    def get_task(self, task_id: str) -> TaskProgress | None:
        return self.task_store.get_task(task_id)

    async def _safe_run(self, task_id: str, coro_func: Callable, *args, **kwargs) -> None:
        """Helper to run a task safely and ensure status update on failure."""
        try:
            await coro_func(task_id, *args, **kwargs)
        except Exception as e:
            logger.exception(f"Task {task_id} failed with unhandled exception")
            self.task_store.update_status(
                task_id, 
                "failed", 
                error=str(e), 
                summary="任务执行过程中发生意外错误。"
            )

    async def run_analysis_task(self, task_id: str, request: AnalysisRequest) -> None:
        await self._safe_run(task_id, self._do_analysis, request)

    async def _do_analysis(self, task_id: str, request: AnalysisRequest) -> None:
        self.task_store.update_status(task_id, "running", progress=5, summary="正在启动分析流程...")
        result = await asyncio.to_thread(self.analysis_runtime.execute, request, task_id)
        self.task_store.update_status(
            task_id, 
            "completed", 
            progress=100, 
            summary="分析完成。", 
            result_id=result.run_id
        )

    async def run_repair_session_task(self, task_id: str, request: RepairSessionRequest) -> None:
        await self._safe_run(task_id, self._do_repair_session, request)

    async def _do_repair_session(self, task_id: str, request: RepairSessionRequest) -> None:
        self.task_store.update_status(task_id, "running", progress=5, summary="正在初始化修复会话...")
        session = await asyncio.to_thread(self.repair_runtime.create_session, request, task_id)
        self.task_store.update_status(
            task_id, 
            "completed", 
            progress=100, 
            summary="修复会话初始化完成。", 
            result_id=session.session_id
        )

    async def run_approve_and_continue_task(self, task_id: str, session_id: str, payload: Any) -> None:
        await self._safe_run(task_id, self._do_approve_and_continue, session_id, payload)

    async def _do_approve_and_continue(self, task_id: str, session_id: str, payload: Any) -> None:
        self.task_store.update_status(task_id, "running", progress=5, summary="正在应用补丁并重新验证...")
        session = await asyncio.to_thread(self.repair_runtime.approve_and_continue, session_id, payload, task_id)
        self.task_store.update_status(
            task_id, 
            "completed", 
            progress=100, 
            summary="补丁应用及验证完成。", 
            result_id=session.session_id
        )

    async def run_manual_edit_task(self, task_id: str, session_id: str, payload: Any) -> None:
        await self._safe_run(task_id, self._do_manual_edit, session_id, payload)


    async def _do_manual_edit(self, task_id: str, session_id: str, payload: Any) -> None:
        self.task_store.update_status(task_id, "running", progress=5, summary="正在处理手动编辑并重新验证...")
        session = await asyncio.to_thread(self.repair_runtime.manual_edit_and_continue, session_id, payload, task_id)
        self.task_store.update_status(
            task_id, 
            "completed", 
            progress=100, 
            summary="手动编辑处理及验证完成。", 
            result_id=session.session_id
        )
