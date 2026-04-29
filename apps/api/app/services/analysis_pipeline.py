from __future__ import annotations

from app.domain.models import AnalysisRequest, AnalysisResult
from app.services.agents.runtime import AnalysisRuntime


def run_analysis(request: AnalysisRequest) -> AnalysisResult:
    runtime = AnalysisRuntime()
    return runtime.execute(request)
