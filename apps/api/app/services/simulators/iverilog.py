from __future__ import annotations

from pathlib import Path
import shutil

from app.core.config import settings
from app.services.execution_engine import ExecutionEngine, ExecutionResult
from app.services.simulators.base import SimulationArtifacts


class IcarusAdapter:
    name = "icarus"

    def __init__(self, engine: ExecutionEngine | None = None) -> None:
        self.engine = engine or ExecutionEngine()

    def check_available(self) -> bool:
        return shutil.which(settings.iverilog_cmd) is not None and shutil.which(settings.vvp_cmd) is not None

    def compile(self, artifacts: SimulationArtifacts, timeout_sec: int) -> ExecutionResult:
        command = [
            settings.iverilog_cmd,
            "-g2012",
            "-o",
            artifacts.out_file.name,
        ]
        for include_dir in artifacts.include_dirs or []:
            command.extend(["-I", include_dir.name])
        command.extend([artifacts.dut_file.name, artifacts.tb_file.name])
        command.extend([path.name for path in (artifacts.extra_files or [])])
        return self.engine.run(command=command, cwd=artifacts.out_file.parent, timeout_sec=timeout_sec)

    def run(self, artifacts: SimulationArtifacts, timeout_sec: int) -> ExecutionResult:
        command = [settings.vvp_cmd, artifacts.out_file.name]
        return self.engine.run(command=command, cwd=artifacts.out_file.parent, timeout_sec=timeout_sec)
