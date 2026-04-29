from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Literal

from app.domain.models import TaskProgress


class TaskStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    progress INTEGER NOT NULL,
                    current_stage TEXT,
                    summary TEXT,
                    result_id TEXT,
                    error TEXT,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def save_task(self, task: TaskProgress) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO tasks (
                    task_id, status, progress, current_stage, summary, result_id, error, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task.task_id,
                    task.status,
                    task.progress,
                    task.current_stage,
                    task.summary,
                    task.result_id,
                    task.error,
                    task.updated_at.isoformat(),
                ),
            )

    def get_task(self, task_id: str) -> TaskProgress | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            return None
        return TaskProgress(
            task_id=row["task_id"],
            status=row["status"],
            progress=row["progress"],
            current_stage=row["current_stage"],
            summary=row["summary"],
            result_id=row["result_id"],
            error=row["error"],
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def update_status(
        self,
        task_id: str,
        status: Literal["pending", "running", "completed", "failed"],
        progress: int | None = None,
        current_stage: str | None = None,
        summary: str | None = None,
        result_id: str | None = None,
        error: str | None = None,
    ) -> None:
        with self._connect() as conn:
            updates = ["status = ?", "updated_at = ?"]
            params = [status, datetime.now(timezone.utc).isoformat()]
            if progress is not None:
                updates.append("progress = ?")
                params.append(progress)
            if current_stage is not None:
                updates.append("current_stage = ?")
                params.append(current_stage)
            if summary is not None:
                updates.append("summary = ?")
                params.append(summary)
            if result_id is not None:
                updates.append("result_id = ?")
                params.append(result_id)
            if error is not None:
                updates.append("error = ?")
                params.append(error)
            
            params.append(task_id)
            conn.execute(f"UPDATE tasks SET {', '.join(updates)} WHERE task_id = ?", params)
