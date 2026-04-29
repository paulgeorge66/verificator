from app.domain.enums import RepairSessionStatus, RepairStage
from app.domain.models import RepairSessionRequest
from app.services.agents.repair_runtime import RepairRuntime


def test_repair_runtime_blocks_session_creation_when_llm_disabled_in_tests():
    runtime = RepairRuntime()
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
