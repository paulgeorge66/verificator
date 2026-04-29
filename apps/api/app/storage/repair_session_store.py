from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import sqlite3

from app.domain.models import RepairSession, RepairSessionListItem


class RepairSessionStore:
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
                CREATE TABLE IF NOT EXISTS repair_sessions (
                    session_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    current_stage TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )

    def save_session(self, session: RepairSession) -> None:
        payload = session.model_dump(mode="json")
        summary = session.latest_stage_result.summary if session.latest_stage_result else f"Session {session.session_id}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO repair_sessions (
                    session_id, created_at, updated_at, status, current_stage, summary, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.session_id,
                    session.created_at.isoformat(),
                    session.updated_at.isoformat(),
                    session.status.value,
                    session.current_stage.value,
                    summary,
                    json.dumps(payload),
                ),
            )

    def get_session(self, session_id: str) -> RepairSession | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM repair_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        payload = json.loads(row["payload_json"])
        return RepairSession.model_validate(payload)

    def list_sessions(self, limit: int = 20) -> list[RepairSessionListItem]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, created_at, updated_at, status, current_stage, summary
                FROM repair_sessions
                ORDER BY datetime(updated_at) DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            RepairSessionListItem(
                session_id=row["session_id"],
                created_at=datetime.fromisoformat(row["created_at"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
                status=row["status"],
                current_stage=row["current_stage"],
                summary=row["summary"],
            )
            for row in rows
        ]

    def delete_session(self, session_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM repair_sessions WHERE session_id = ?", (session_id,))
            return cursor.rowcount > 0
