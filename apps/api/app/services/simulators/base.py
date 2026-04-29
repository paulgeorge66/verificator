from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.services.execution_engine import ExecutionResult


@dataclass
class SimulationArtifacts:
    dut_file: Path
    tb_file: Path
    out_file: Path
    extra_files: list[Path] | None = None
    include_dirs: list[Path] | None = None


class SimulatorAdapter(Protocol):
    name: str

    def check_available(self) -> bool: ...

    def compile(self, artifacts: SimulationArtifacts, timeout_sec: int) -> ExecutionResult: ...

    def run(self, artifacts: SimulationArtifacts, timeout_sec: int) -> ExecutionResult: ...
