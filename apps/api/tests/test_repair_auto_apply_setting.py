from app.domain.models import RepairSessionRequest
from app.services.agents.repair_runtime import RepairRuntime


def test_create_session_uses_request_auto_apply_false(monkeypatch):
    monkeypatch.setenv("VERIFICATOR_AUTO_APPLY_PROPOSALS", "1")
    runtime = RepairRuntime()
    runtime.llm_client = type("AlwaysOnLLM", (), {"enabled": False})()

    session = runtime.create_session(
        RepairSessionRequest(
            source_code="module m(input logic a, output logic y); assign y = a; endmodule",
            language="systemverilog",
            simulator="icarus",
            timeout_sec=5,
            auto_apply_proposals=False,
        )
    )

    assert session.auto_apply_proposals is False


def test_create_session_uses_request_auto_apply_true(monkeypatch):
    monkeypatch.setenv("VERIFICATOR_AUTO_APPLY_PROPOSALS", "0")
    runtime = RepairRuntime()
    runtime.llm_client = type("AlwaysOnLLM", (), {"enabled": False})()

    session = runtime.create_session(
        RepairSessionRequest(
            source_code="module m(input logic a, output logic y); assign y = a; endmodule",
            language="systemverilog",
            simulator="icarus",
            timeout_sec=5,
            auto_apply_proposals=True,
        )
    )

    assert session.auto_apply_proposals is True
