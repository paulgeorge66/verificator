from datetime import datetime, timezone

from app.domain.agent_contracts import BugLocationRanking, BugTypeRanking, DesignIntentSpec, SimulationEvidence
from app.domain.enums import AgentExecutionStatus, AgentRole, OverallLabel, RepairSessionStatus, RepairStage, RepairTarget, Verdict
from app.domain.models import AgentContract, AnalysisResult, PatchPreview, RepairSession
from app.services.agents.fix_agent import propose_patch_with_llm
from app.services.agents.repair_runtime import RepairRuntime


class _FakeFixLLM:
    enabled = True

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.last_prompt = ""

    def generate_structured_with_policy(self, **_kwargs):
        self.last_prompt = str(_kwargs.get("user_prompt", ""))
        return self.payload, [{"attempt": 1, "model": "fake", "structured_output_valid": True}]


def test_tb_fix_normalizes_missing_timescale_backtick():
    llm = _FakeFixLLM(
        {
            "patched_source": "timescale 1ns/1ps\nmodule tb;\nendmodule\n",
            "summary": "tb tweak",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent = DesignIntentSpec(
        inferred_spec="tb repair",
        spec_source="merged",
        behavior_hypotheses=[],
        behavior_contracts=[],
        assumptions=[],
        confidence=0.6,
    )
    locations = BugLocationRanking(candidates=["tb line 1"], rationale="syntax", confidence=0.6)
    bug_types = BugTypeRanking(candidates=["tb_syntax"], rationale="timescale", confidence=0.6)
    sim = SimulationEvidence(summary="tb compile error", failures=[], pass_fail_markers=[], confidence=0.5)
    patch, _proposal, _contract = propose_patch_with_llm(
        source_code="`timescale 1ns/1ps\nmodule tb;\nendmodule\n",
        run_id="r1",
        verdict=Verdict.TB_ERROR,
        llm_client=llm,
        findings_text="tb compile error",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.TB,
        mode="tb_fix",
        target_file="tb.sv",
    )
    assert patch.available is False
    assert patch.proposed_source.startswith("`timescale 1ns/1ps")


def test_tb_candidate_compile_failure_is_not_auto_accepted(monkeypatch):
    runtime = RepairRuntime()
    session = RepairSession(
        session_id="sess-compile-guard",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
        status=RepairSessionStatus.ACTIVE,
        current_stage=RepairStage.TB_REPAIR,
        current_source_code="module dut; endmodule\n",
        current_tb_source="`timescale 1ns/1ps\nmodule tb; endmodule\n",
        source_hash="h",
        simulator="icarus",
        timeout_sec=10,
    )
    patch_preview = PatchPreview(
        available=True,
        original_source=session.current_tb_source or "",
        proposed_source="timescale 1ns/1ps\nmodule tb; endmodule\n",
        target=RepairTarget.TB,
        target_file="tb.sv",
    )
    compile_fail_result = AnalysisResult(
        run_id="run1",
        created_at=datetime.now(timezone.utc),
        status="completed",
        verdict=Verdict.INCONCLUSIVE,
        simulator_used="icarus",
        summary="compile failed",
        execution_status="sim_failed",
        functional_status="unknown",
        quality_level="major_risk",
        root_cause="inconclusive",
        overall_label=OverallLabel.FAIL_COMPILE,
        findings=[],
        evidence=[],
        patch_preview=PatchPreview(available=False, original_source="a", proposed_source="a"),
        agent_handoffs=[
            AgentContract(
                role=AgentRole.COORDINATOR,
                run_id="run1",
                input_refs=[],
                output_ref="coordinator/plan",
                assumptions=[],
                confidence=0.5,
                blocking_issues=[],
                output_summary="",
                status=AgentExecutionStatus.SUCCESS,
            )
        ],
        timeline=[],
    )
    monkeypatch.setattr(runtime.analysis_runtime, "execute", lambda *args, **kwargs: compile_fail_result)
    accepted, feedback, _sig = runtime._evaluate_patch_candidate(
        session=session,
        stage=RepairStage.TB_REPAIR,
        target=RepairTarget.TB,
        patch_preview=patch_preview,
        current_failure_signature="sim-fail",
    )
    assert accepted is False
    assert "compile failure" in feedback


def test_tb_fix_prompt_discourages_intrusive_force_release_patch():
    llm = _FakeFixLLM(
        {
            "patched_source": (
                "`timescale 1ns/1ps\n"
                "module tb;\n"
                "  logic clk;\n"
                "  logic [3:0] count;\n"
                "  initial begin\n"
                "    force count = 4'd9;\n"
                "    #1;\n"
                "    release count;\n"
                "  end\n"
                "endmodule\n"
            ),
            "summary": "try forced checker",
            "confidence": 0.72,
            "blocking_issues": [],
        }
    )
    design_intent = DesignIntentSpec(
        inferred_spec="counter increments by 2 and wraps after 8",
        spec_source="merged",
        behavior_hypotheses=[],
        behavior_contracts=[],
        assumptions=[],
        confidence=0.7,
    )
    locations = BugLocationRanking(candidates=["tb checker"], rationale="checker issue", confidence=0.5)
    bug_types = BugTypeRanking(candidates=["checker_bug"], rationale="intrusive forcing", confidence=0.5)
    sim = SimulationEvidence(summary="tb should repair checker timing", failures=[], pass_fail_markers=[], confidence=0.4)
    patch, _proposal, contract = propose_patch_with_llm(
        source_code="`timescale 1ns/1ps\nmodule tb;\nendmodule\n",
        run_id="tb-force-guard",
        verdict=Verdict.TB_ERROR,
        llm_client=llm,
        findings_text="tb checker issue",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.TB,
        mode="tb_fix",
        target_file="tb.sv",
    )
    assert patch.available is True
    prompt = llm.last_prompt
    assert "Do NOT use force/release" in prompt
    assert "overwrite DUT internal state from the TB" in prompt
    assert "Do NOT encode a hidden post-reset hold-cycle assumption unless the spec explicitly requires it." in prompt
    assert "If the first sample after reset release is ambiguous, move the first checker later and keep reset validation separate from post-reset progression checks." in prompt
