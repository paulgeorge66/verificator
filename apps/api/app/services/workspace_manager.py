from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import json
import uuid

from app.core.config import settings
from app.core.errors import ApiDomainError


@dataclass
class RunWorkspace:
    run_id: str
    root: Path
    dut_file: Path
    tb_file: Path
    stdout_log: Path
    stderr_log: Path
    out_file: Path
    meta_file: Path
    include_dirs: list[Path]
    extra_files: list[Path]
    agent_dir: Path


class WorkspaceManager:
    def __init__(self, workspace_root: Path | None = None) -> None:
        self.workspace_root = workspace_root or settings.workspace_root
        self.workspace_root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _safe_relative_path(raw_path: str, *, code: str, label: str) -> Path:
        path = Path(raw_path)
        if path.is_absolute() or any(part == ".." for part in path.parts):
            raise ApiDomainError(
                code=code,
                message=f"{label} must be a workspace-relative path.",
                details={"path": raw_path},
            )
        return path

    def create(
        self,
        source_code: str,
        top_module: str | None,
        include_dirs: list[str] | None = None,
        extra_files: dict[str, str] | None = None,
    ) -> RunWorkspace:
        run_id = uuid.uuid4().hex
        root = self.workspace_root / run_id
        root.mkdir(parents=True, exist_ok=False)

        dut_file = root / "dut.sv"
        tb_file = root / "tb.sv"
        stdout_log = root / "stdout.log"
        stderr_log = root / "stderr.log"
        out_file = root / "out.vvp"
        meta_file = root / "run.json"
        agent_dir = root / "agents"
        agent_dir.mkdir(parents=True, exist_ok=True)

        resolved_extra_files: list[Path] = []
        for relative_name, content in (extra_files or {}).items():
            relative_path = self._safe_relative_path(
                relative_name,
                code="INVALID_EXTRA_FILE",
                label="extra_files entry",
            )
            target = root / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            resolved_extra_files.append(target)

        resolved_include_dirs: list[Path] = []
        for include_dir in include_dirs or []:
            relative_dir = self._safe_relative_path(
                include_dir,
                code="INVALID_INCLUDE_DIR",
                label="include_dirs entry",
            )
            target = root / relative_dir
            if not target.exists() or not target.is_dir():
                raise ApiDomainError(
                    code="INVALID_INCLUDE_DIR",
                    message="include_dirs must reference uploaded workspace-relative directories populated by extra_files.",
                    details={"path": include_dir},
                )
            resolved_include_dirs.append(target)

        dut_file.write_text(source_code, encoding="utf-8")
        tb_file.write_text("", encoding="utf-8")
        stdout_log.write_text("", encoding="utf-8")
        stderr_log.write_text("", encoding="utf-8")
        meta_file.write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "top_module": top_module,
                    "include_dirs": include_dirs or [],
                    "extra_files": list((extra_files or {}).keys()),
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        return RunWorkspace(
            run_id=run_id,
            root=root,
            dut_file=dut_file,
            tb_file=tb_file,
            stdout_log=stdout_log,
            stderr_log=stderr_log,
            out_file=out_file,
            meta_file=meta_file,
            include_dirs=resolved_include_dirs,
            extra_files=resolved_extra_files,
            agent_dir=agent_dir,
        )
