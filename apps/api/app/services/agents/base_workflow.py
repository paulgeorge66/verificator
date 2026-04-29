from __future__ import annotations

import json
import hashlib
from pathlib import Path
from typing import Any, Callable

from app.core.config import settings
from app.domain.models import AgentContract
from app.services.llm_client import LLMClient
from app.services.workspace_manager import RunWorkspace, WorkspaceManager


class BaseWorkflow:
    _TRUSTED_DUT_CONTRACT_KINDS = {
        "ready_valid_hold",
        "counter_increment",
        "fsm_transition",
        "signal_stability",
        "pulse_width",
        "data_integrity",
    }

    def __init__(self) -> None:
        self.manager = WorkspaceManager()
        self.llm_client = LLMClient()

    def _hash_text(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _dedupe(values: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for item in values:
            if not item or item in seen:
                continue
            seen.add(item)
            out.append(item)
        return out

    def _record_handoff(self, ws: RunWorkspace, idx: int, contract: AgentContract, output_payload: Any) -> None:
        payload = {
            "contract": contract.model_dump() if hasattr(contract, "model_dump") else {},
            "output": output_payload.model_dump() if hasattr(output_payload, "model_dump") else output_payload,
        }
        (ws.agent_dir / f"{idx:02d}-{contract.role.value}.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def _ensure_unique_output_ref(self, handoffs: list[AgentContract], output_ref: str) -> str:
        existing = {h.output_ref for h in handoffs if h.output_ref}
        if output_ref not in existing:
            return output_ref
        suffix = 2
        while f"{output_ref}#{suffix}" in existing:
            suffix += 1
        return f"{output_ref}#{suffix}"

    def _append_handoff(
        self,
        ws: RunWorkspace,
        handoffs: list[AgentContract],
        contract: AgentContract,
        output_payload: Any,
        upstream_refs: list[str] | None = None,
    ) -> None:
        if not contract.run_id:
            contract.run_id = ws.run_id
        
        base_output_ref = contract.output_ref or f"{contract.role.value}/output"
        contract.output_ref = self._ensure_unique_output_ref(handoffs, base_output_ref)
        
        refs = list(contract.input_refs or [])
        if upstream_refs:
            refs.extend(upstream_refs)
        elif handoffs:
            prev = handoffs[-1].output_ref
            if prev:
                refs.append(prev)
        contract.input_refs = self._dedupe(refs)
        
        handoffs.append(contract)
        self._record_handoff(ws, len(handoffs), contract, output_payload)

    def _update_task_progress(
        self, 
        task_id: str | None, 
        progress: int, 
        stage: str, 
        summary: str
    ) -> None:
        if not task_id:
            return
        from app.storage.task_store import TaskStore
        # Use a fresh store instance to avoid thread-safety issues in background tasks
        store = TaskStore(settings.run_db_path)
        store.update_status(task_id, "running", progress=progress, current_stage=stage, summary=summary)
