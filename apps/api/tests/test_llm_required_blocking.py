from app.domain.enums import RepairSessionStatus, RepairStage, Verdict
from app.domain.models import AnalysisRequest, RepairSessionRequest
from app.services.agents.repair_runtime import RepairRuntime
from app.services.agents.runtime import AnalysisRuntime


def test_analysis_runtime_blocks_when_llm_unavailable():
    runtime = AnalysisRuntime()
    assert runtime.llm_client.enabled is False

    result = runtime.execute(
        AnalysisRequest(
            source_code="module m(input logic a, output logic y); assign y = a; endmodule",
            language="systemverilog",
            simulator="icarus",
            timeout_sec=5,
        )
    )

    assert result.verdict == Verdict.INCONCLUSIVE
    assert result.overall_label.value == "INCONCLUSIVE"
    assert "llm_required_blocked" in " ".join(result.timeline)
    assert "LLM" in (result.summary or "")


def test_repair_runtime_blocks_session_creation_when_llm_unavailable():
    runtime = RepairRuntime()
    assert runtime.llm_client.enabled is False

    session = runtime.create_session(
        RepairSessionRequest(
            source_code="module m(input logic a, output logic y); assign y = a; endmodule",
            language="systemverilog",
            simulator="icarus",
            timeout_sec=5,
        )
    )

    assert session.status == RepairSessionStatus.BLOCKED
    assert session.current_stage == RepairStage.BLOCKED
    assert session.latest_stage_result is not None
    assert session.latest_stage_result.proposal_withheld_reason == "semantic_service_unavailable"
