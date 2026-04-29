from __future__ import annotations

from app.domain.agent_contracts import (
    BugLocationRanking,
    BugTypeRanking,
    DesignIntentSpec,
    SimulationEvidence,
    SimulationFailure,
)
from app.domain.enums import AgentExecutionStatus, RepairStage, RepairTarget, Severity, Verdict
from app.domain.models import Evidence, Finding
from app.services.agents.critic_agent import review_patch_with_llm
from app.services.agents.fix_agent import propose_patch_with_llm
from app.services.agents.judge_agent import judge_with_llm
from app.services.agents.simulation_reviewer_agent import summarize_simulation
from app.services.review.reviewer import review_run_result


class FakeLLM:
    def __init__(self, response: dict) -> None:
        self.enabled = True
        self.response = response
        self.prompts: list[str] = []

    def generate_structured(self, *, system_prompt, user_prompt, schema_name, schema, **_kwargs):
        self.prompts.append(user_prompt)
        return self.response


class NullLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__({})

    def generate_structured(self, *, system_prompt, user_prompt, schema_name, schema, **_kwargs):
        self.prompts.append(user_prompt)
        return None


def test_judge_consumes_representation_guidance_in_prompt():
    llm = FakeLLM(
        {
            "verdict": "dut_bug",
            "summary": "Guided by inferred intent and ranked locations.",
            "confidence": 0.83,
            "blocking_issues": [],
        }
    )
    findings = [
        Finding(
            id="f1",
            stage="simulation",
            severity=Severity.HIGH,
            title="Mismatch",
            detail="count mismatch at line 12",
            evidence_refs=["run-stdout"],
        )
    ]
    evidence = [Evidence(id="run-stdout", kind="stdout", title="Run stdout", content="TB_FAIL: mismatch")]
    inferred_spec = DesignIntentSpec(
        inferred_spec="Counter increments by one every cycle.",
        spec_source="merged",
        behavior_hypotheses=["count wraps at width limit"],
        behavior_contracts=[
            {"kind": "counter_increment", "signal": "count", "expectation": "increment_by_one"},
            {"kind": "reset_behavior", "signal": "count", "expectation": "clear_to_zero"},
        ],
        assumptions=["active-low reset"],
        confidence=0.9,
    )
    locations = BugLocationRanking(candidates=["line 12 count <= count + 2"], rationale="arithmetic mismatch", confidence=0.8)
    bug_types = BugTypeRanking(candidates=["off_by_one_increment"], rationale="observed increment is too large", confidence=0.79)
    simulation = SimulationEvidence(
        pass_fail_markers=["TB_FAIL"],
        failures=[SimulationFailure(kind="mismatch", signal="count", time_ps=20, message="expected 3 got 4")],
        tb_execution_ok=True,
        tb_spec_coverage_ok=True,
        checker_bug_suspected=False,
        dut_failure_evidence_trusted=True,
        summary="Functional mismatch on count output.",
        confidence=0.95,
    )

    verdict, report, _contract = judge_with_llm(
        findings=findings,
        evidence=evidence,
        design_intent=inferred_spec,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=simulation,
        run_id="r1",
        default_verdict=Verdict.INCONCLUSIVE,
        llm_client=llm,
    )

    prompt = llm.prompts[0]
    assert verdict == Verdict.DUT_BUG
    assert report.rationale == "Guided by inferred intent and ranked locations."
    assert "Counter increments by one every cycle." in prompt
    assert "line 12 count <= count + 2" in prompt
    assert "off_by_one_increment" in prompt
    assert "Functional mismatch on count output." in prompt
    assert "counter_increment" in prompt
    assert "clear_to_zero" in prompt
    assert "Interpret early-cycle mismatches carefully" in prompt


def test_fix_consumes_representation_guidance_in_prompt():
    llm = FakeLLM(
        {
            "patched_source": "module m;\nassign y = a;\nendmodule\n",
            "summary": "Fix counter increment according to intent.",
            "confidence": 0.77,
            "blocking_issues": [],
        }
    )
    inferred_spec = DesignIntentSpec(
        inferred_spec="Output should mirror input a.",
        spec_source="inferred",
        behavior_hypotheses=["combinational passthrough"],
        behavior_contracts=[
            {"kind": "passthrough", "signal": "y", "source_signal": "a", "expectation": "mirror_input"},
        ],
        assumptions=[],
        confidence=0.7,
    )
    locations = BugLocationRanking(candidates=["assign y = b;"], rationale="wrong source signal", confidence=0.8)
    bug_types = BugTypeRanking(candidates=["wrong_signal_connection"], rationale="uses b instead of a", confidence=0.8)
    simulation = SimulationEvidence(
        pass_fail_markers=["TB_FAIL"],
        failures=[SimulationFailure(kind="mismatch", signal="y", time_ps=10, message="expected a got b")],
        summary="Output follows wrong signal.",
        confidence=0.9,
    )

    patch, proposal, _contract = propose_patch_with_llm(
        source_code="module m;\nassign y = b;\nendmodule\n",
        run_id="r1",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="Mismatch on y output.",
        design_intent=inferred_spec,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=simulation,
    )

    prompt = llm.prompts[0]
    assert patch.available is True
    assert proposal.summary == "Fix counter increment according to intent."
    assert "Output should mirror input a." in prompt
    assert "assign y = b;" in prompt
    assert "wrong_signal_connection" in prompt
    assert "Output follows wrong signal." in prompt


def test_fix_prompt_includes_contract_specific_guidance_and_retry_history():
    llm = FakeLLM(
        {
            "patched_source": "module stream_loader;\n// repaired\nendmodule\n",
            "summary": "Hold valid/data stable under backpressure.",
            "confidence": 0.79,
            "blocking_issues": [],
        }
    )
    inferred_spec = DesignIntentSpec(
        inferred_spec="Assert valid with data beats and keep both stable until ready rises.",
        spec_source="merged",
        behavior_hypotheses=["ready_valid_hold"],
        behavior_contracts=[
            {
                "kind": "ready_valid_hold",
                "signal": "valid",
                "source_signal": "data",
                "guard_signal": "ready",
                "expectation": "hold_until_ready",
            }
        ],
        assumptions=[],
        confidence=0.91,
    )
    locations = BugLocationRanking(
        candidates=["always @(posedge clk) begin ... end"],
        rationale="payload/control change while stalled",
        confidence=0.76,
    )
    bug_types = BugTypeRanking(
        candidates=["ready_valid_hold_violation"],
        rationale="valid/data do not hold during backpressure",
        confidence=0.81,
    )
    simulation = SimulationEvidence(
        pass_fail_markers=["TB_FAIL"],
        failures=[
            SimulationFailure(
                kind="contract_violation",
                signal="data",
                message="output data changed while waiting for ready",
                contract_kind="ready_valid_hold",
                contract_signal="data",
                expected_behavior="hold_until_ready",
            )
        ],
        summary="Contract violations: ready_valid_hold(data)",
        confidence=0.95,
    )

    patch, _proposal, _contract = propose_patch_with_llm(
        source_code="module stream_loader;\nendmodule\n",
        run_id="r1",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="Generated checker failure on stalled payload stability.",
        design_intent=inferred_spec,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=simulation,
        repair_history=[
            "Attempt 1 changed valid gating but data still toggled while ready stayed low."
        ],
        attempt_index=2,
    )

    prompt = llm.prompts[0]
    assert patch.available is True
    assert "preserve valid asserted and keep payload/data stable while guard ready is low until handshake completes" in prompt
    assert "Previous unsuccessful repair attempts" in prompt
    assert "data still toggled while ready stayed low" in prompt
    assert "Current repair attempt: 2" in prompt


def test_critic_prompt_includes_context_not_just_diff():
    llm = FakeLLM(
        {
            "summary": "Patch is scoped to the stalled ready/valid logic only.",
            "confidence": 0.84,
            "blocking_issues": [],
        }
    )
    inferred_spec = DesignIntentSpec(
        inferred_spec="Assert valid with data beats and hold them until ready rises.",
        spec_source="merged",
        behavior_hypotheses=["ready_valid_hold"],
        behavior_contracts=[
            {
                "kind": "ready_valid_hold",
                "signal": "valid",
                "source_signal": "data",
                "guard_signal": "ready",
                "expectation": "hold_until_ready",
            }
        ],
        assumptions=[],
        confidence=0.9,
    )
    simulation = SimulationEvidence(
        pass_fail_markers=["TB_FAIL"],
        failures=[
            SimulationFailure(
                kind="contract_violation",
                signal="data",
                message="output data changed while waiting for ready",
                contract_kind="ready_valid_hold",
                contract_signal="data",
                expected_behavior="hold_until_ready",
            )
        ],
        summary="Contract violations: ready_valid_hold(data)",
        confidence=0.93,
    )

    contract = review_patch_with_llm(
        patch=type(
            "PatchLike",
            (),
            {
                "available": True,
                "target_file": "dut.sv",
                "unified_diff": "--- dut.sv\n+++ dut.sv\n@@\n- data <= data + 8'h01;\n+ data <= data;\n",
                "target": "dut",
            },
        )(),
        run_id="r1",
        llm_client=llm,
        target="dut",
        mode="functional_fix",
        design_intent=inferred_spec,
        simulation_evidence=simulation,
        findings_text="Generated checker failure on stalled payload stability.",
    )

    prompt = llm.prompts[0]
    assert contract.status == AgentExecutionStatus.SUCCESS
    assert "Repair target: dut" in prompt
    assert "Repair mode: functional_fix" in prompt
    assert "ready_valid_hold" in prompt
    assert "output data changed while waiting for ready" in prompt


def test_fix_does_not_apply_deterministic_rewrite_when_llm_response_missing():
    llm = NullLLM()
    inferred_spec = DesignIntentSpec(
        inferred_spec="counter should increment by one",
        spec_source="inferred",
        behavior_hypotheses=[],
        behavior_contracts=[],
        assumptions=[],
        confidence=0.6,
    )
    locations = BugLocationRanking(candidates=["line 6"], rationale="arithmetic suspect", confidence=0.6)
    bug_types = BugTypeRanking(candidates=["off_by_one_increment"], rationale="too large increment", confidence=0.6)
    simulation = SimulationEvidence(pass_fail_markers=["TB_FAIL"], failures=[], summary="mismatch", confidence=0.7)

    patch, proposal, _contract = propose_patch_with_llm(
        source_code="module m; always_ff @(posedge clk) q = d; endmodule",
        run_id="r1",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="blocking assignment in sequential block",
        design_intent=inferred_spec,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=simulation,
    )

    assert patch.available is False
    assert "LLM fix generation unavailable" in proposal.summary


def test_reviewer_and_simulation_summary_bind_contract_metadata():
    findings, evidence, verdict = review_run_result(
        result=type(
            "ExecutionResultLike",
            (),
            {
                "command": ["vvp", "out.vvp"],
                "exit_code": 0,
                "stdout": "TB_FAIL: contract_kind=windowed_response contract_signal=ack expected_behavior=assert_within_window expected ack within 3 cycles after req\nTB_DONE\n",
                "stderr": "",
                "timed_out": False,
            },
        )()
    )
    simulation, _contract = summarize_simulation(evidence, run_id="r1", llm_client=None)

    assert verdict == Verdict.INCONCLUSIVE
    assert any(item.metadata.get("contract_kind") == "windowed_response" for item in evidence)
    assert simulation.failures
    assert simulation.failures[0].contract_kind == "windowed_response"
    assert simulation.failures[0].contract_signal == "ack"
    assert simulation.failures[0].expected_behavior == "assert_within_window"
    assert "windowed_response" in simulation.summary


def test_judge_prompt_includes_contract_violation_summary():
    llm = FakeLLM(
        {
            "verdict": "dut_bug",
            "summary": "Contract violation confirms DUT bug.",
            "confidence": 0.88,
            "blocking_issues": [],
        }
    )
    findings = [
        Finding(
            id="f1",
            stage="simulation",
            severity=Severity.HIGH,
            title="Contract violation",
            detail="ack missed response window",
            evidence_refs=["run-contract-window"],
        )
    ]
    evidence = [
        Evidence(
            id="run-contract-window",
            kind="stdout",
            title="Run stdout",
            content="TB_FAIL: contract_kind=windowed_response",
            metadata={
                "contract_kind": "windowed_response",
                "contract_signal": "ack",
                "expected_behavior": "assert_within_window",
            },
        )
    ]
    inferred_spec = DesignIntentSpec(
        inferred_spec="ack responds within 3 cycles after req.",
        spec_source="merged",
        behavior_hypotheses=[],
        behavior_contracts=[
            {
                "kind": "windowed_response",
                "signal": "ack",
                "trigger_signal": "req",
                "window_cycles": "3",
                "expectation": "assert_within_window",
            }
        ],
        assumptions=[],
        confidence=0.9,
    )
    locations = BugLocationRanking(candidates=["ack generation block"], rationale="response missed window", confidence=0.8)
    bug_types = BugTypeRanking(candidates=["late_response"], rationale="ack is late", confidence=0.8)
    simulation = SimulationEvidence(
        pass_fail_markers=["TB_FAIL"],
        failures=[
            SimulationFailure(
                kind="contract_violation",
                signal="ack",
                message="expected ack within 3 cycles after req",
                contract_kind="windowed_response",
                contract_signal="ack",
                expected_behavior="assert_within_window",
            )
        ],
        summary="Contract violation on ack response window.",
        confidence=0.94,
    )

    _verdict, _report, _contract = judge_with_llm(
        findings=findings,
        evidence=evidence,
        design_intent=inferred_spec,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=simulation,
        run_id="r1",
        default_verdict=Verdict.INCONCLUSIVE,
        llm_client=llm,
    )

    prompt = llm.prompts[0]
    assert "contract-to-evidence" in prompt.lower()
    assert "windowed_response" in prompt
    assert "assert_within_window" in prompt


def test_judge_routes_to_tb_repair_when_tb_passed_without_spec_coverage():
    llm = FakeLLM(
        {
            "verdict": "dut_bug",
            "summary": "LLM overreached and called this a DUT bug.",
            "confidence": 0.9,
            "blocking_issues": [],
            "next_stage": "functional_repair",
            "patch_target": "dut",
            "repair_scope": "rtl_function",
        }
    )
    verdict, report, _contract = judge_with_llm(
        findings=[],
        evidence=[],
        design_intent=DesignIntentSpec(
            inferred_spec="counter",
            spec_source="inferred",
            behavior_hypotheses=[],
            behavior_contracts=[],
            assumptions=[],
            confidence=0.5,
        ),
        location_ranking=BugLocationRanking(candidates=[], rationale="none", confidence=0.2),
        bug_type_ranking=BugTypeRanking(candidates=[], rationale="none", confidence=0.2),
        simulation_evidence=SimulationEvidence(
            pass_fail_markers=["TB_PASS", "TB_DONE"],
            failures=[],
            tb_execution_ok=True,
            tb_spec_coverage_ok=False,
            checker_bug_suspected=False,
            dut_failure_evidence_trusted=False,
            failure_mode="missing_spec_coverage",
            coverage_gaps=["tb_passed_without_functional_spec_checks"],
            summary="TB passed without real spec checks.",
            confidence=0.8,
        ),
        run_id="r-no-spec",
        default_verdict=Verdict.INCONCLUSIVE,
        llm_client=llm,
    )

    assert verdict == Verdict.INCONCLUSIVE
    assert report.next_stage == RepairStage.TB_REPAIR
    assert report.patch_target == RepairTarget.TB


def test_judge_routes_checker_bug_suspicion_to_tb_repair():
    llm = FakeLLM(
        {
            "verdict": "dut_bug",
            "summary": "LLM overreached and called this a DUT bug.",
            "confidence": 0.9,
            "blocking_issues": [],
            "next_stage": "functional_repair",
            "patch_target": "dut",
            "repair_scope": "rtl_function",
        }
    )
    verdict, report, _contract = judge_with_llm(
        findings=[],
        evidence=[],
        design_intent=DesignIntentSpec(
            inferred_spec="counter",
            spec_source="inferred",
            behavior_hypotheses=[],
            behavior_contracts=[],
            assumptions=[],
            confidence=0.5,
        ),
        location_ranking=BugLocationRanking(candidates=[], rationale="none", confidence=0.2),
        bug_type_ranking=BugTypeRanking(candidates=[], rationale="none", confidence=0.2),
        simulation_evidence=SimulationEvidence(
            pass_fail_markers=["TB_FAIL", "TB_DONE", "TB_FUNC_CHECK_PASS"],
            failures=[],
            tb_execution_ok=True,
            tb_spec_coverage_ok=True,
            checker_bug_suspected=True,
            dut_failure_evidence_trusted=False,
            failure_mode="checker_failure",
            coverage_gaps=[],
            summary="Failure appears checker-related.",
            confidence=0.8,
        ),
        run_id="r-checker",
        default_verdict=Verdict.INCONCLUSIVE,
        llm_client=llm,
    )

    assert verdict == Verdict.TB_ERROR
    assert report.next_stage == RepairStage.TB_REPAIR
    assert report.patch_target == RepairTarget.TB


def test_judge_routes_temporal_sampling_ambiguity_to_tb_repair():
    llm = FakeLLM(
        {
            "verdict": "dut_bug",
            "summary": "LLM overreached and called this a DUT bug.",
            "confidence": 0.9,
            "blocking_issues": [],
            "next_stage": "functional_repair",
            "patch_target": "dut",
            "repair_scope": "rtl_function",
        }
    )
    verdict, report, _contract = judge_with_llm(
        findings=[],
        evidence=[],
        design_intent=DesignIntentSpec(
            inferred_spec="counter",
            spec_source="inferred",
            behavior_hypotheses=[],
            behavior_contracts=[],
            assumptions=[],
            confidence=0.5,
        ),
        location_ranking=BugLocationRanking(candidates=[], rationale="none", confidence=0.2),
        bug_type_ranking=BugTypeRanking(candidates=[], rationale="none", confidence=0.2),
        simulation_evidence=SimulationEvidence(
            pass_fail_markers=["TB_FAIL", "TB_DONE", "TB_START"],
            failures=[SimulationFailure(kind="tb_fail", message="Error at index 0: Expected 0, Got 2 after reset release")],
            tb_execution_ok=True,
            tb_spec_coverage_ok=True,
            checker_bug_suspected=False,
            temporal_ambiguity_suspected=True,
            reset_release_sampling_ambiguity=True,
            dut_failure_evidence_trusted=False,
            failure_mode="reset_release_sampling_ambiguity",
            coverage_gaps=["temporal_sampling_ambiguity", "reset_release_sampling_ambiguity"],
            summary="First-sample failure after reset release is temporally ambiguous.",
            confidence=0.86,
        ),
        run_id="r-temporal",
        default_verdict=Verdict.INCONCLUSIVE,
        llm_client=llm,
    )

    assert verdict == Verdict.INCONCLUSIVE
    assert report.next_stage == RepairStage.TB_REPAIR
    assert report.patch_target == RepairTarget.TB
    assert "reset-release sampling ambiguity" in report.rationale.lower()


def test_judge_without_llm_returns_unavailable_inconclusive():
    findings = [
        Finding(
            id="sim-generated-checker-failure",
            stage="simulation",
            severity=Severity.HIGH,
            title="Generated checker/testbench failure",
            detail="checker bug in generated scoreboard",
            evidence_refs=["run-stdout"],
        )
    ]
    evidence = [Evidence(id="run-stdout", kind="stdout", title="Run stdout", content="TB_FAIL: checker bug in generated scoreboard")]
    inferred_spec = DesignIntentSpec(
        inferred_spec="Output should follow input.",
        spec_source="inferred",
        behavior_hypotheses=[],
        behavior_contracts=[],
        assumptions=[],
        confidence=0.5,
    )
    locations = BugLocationRanking(candidates=["scoreboard block"], rationale="checker failed", confidence=0.4)
    bug_types = BugTypeRanking(candidates=["checker_bug"], rationale="generated checker failed", confidence=0.4)
    simulation = SimulationEvidence(
        pass_fail_markers=["TB_FAIL"],
        failures=[SimulationFailure(kind="tb_fail", message="checker bug in generated scoreboard")],
        summary="Generated checker/testbench failure.",
        confidence=0.8,
    )

    verdict, report, _contract = judge_with_llm(
        findings=findings,
        evidence=evidence,
        design_intent=inferred_spec,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=simulation,
        run_id="r1",
        default_verdict=Verdict.TB_ERROR,
        llm_client=None,
    )

    assert verdict == Verdict.INCONCLUSIVE
    assert "unavailable" in report.rationale.lower()


def test_judge_with_llm_can_preserve_tb_error_for_checker_failure():
    llm = FakeLLM(
        {
            "verdict": "tb_error",
            "summary": "Generated checker failure should remain a TB issue.",
            "confidence": 0.88,
            "blocking_issues": [],
        }
    )
    findings = [
        Finding(
            id="sim-generated-checker-failure",
            stage="simulation",
            severity=Severity.HIGH,
            title="Generated checker/testbench failure",
            detail="checker bug in generated scoreboard",
            evidence_refs=["run-stdout"],
        )
    ]
    evidence = [Evidence(id="run-stdout", kind="stdout", title="Run stdout", content="TB_FAIL: checker bug in generated scoreboard")]
    inferred_spec = DesignIntentSpec(
        inferred_spec="Output should follow input.",
        spec_source="inferred",
        behavior_hypotheses=[],
        behavior_contracts=[],
        assumptions=[],
        confidence=0.5,
    )
    locations = BugLocationRanking(candidates=["scoreboard block"], rationale="checker failed", confidence=0.4)
    bug_types = BugTypeRanking(candidates=["checker_bug"], rationale="generated checker failed", confidence=0.4)
    simulation = SimulationEvidence(
        pass_fail_markers=["TB_FAIL"],
        failures=[SimulationFailure(kind="tb_fail", message="checker bug in generated scoreboard")],
        summary="Generated checker/testbench failure.",
        confidence=0.8,
    )

    verdict, report, _contract = judge_with_llm(
        findings=findings,
        evidence=evidence,
        design_intent=inferred_spec,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=simulation,
        run_id="r1",
        default_verdict=Verdict.TB_ERROR,
        llm_client=llm,
    )

    assert verdict == Verdict.TB_ERROR
    assert "TB issue" in report.rationale


def test_judge_normalizes_invalid_stage_and_target_values_from_model():
    llm = FakeLLM(
        {
            "verdict": "dut_bug",
            "summary": "Functional bug detected.",
            "confidence": 0.81,
            "blocking_issues": [],
            "next_stage": "dut_bug",
            "patch_target": "functional_repair",
            "repair_scope": "rtl_function",
        }
    )
    findings = [
        Finding(
            id="f1",
            stage="simulation",
            severity=Severity.HIGH,
            title="Mismatch",
            detail="count mismatch",
            evidence_refs=["run-stdout"],
        )
    ]
    evidence = [Evidence(id="run-stdout", kind="stdout", title="Run stdout", content="TB_FAIL: mismatch")]
    inferred_spec = DesignIntentSpec(
        inferred_spec="Counter increments by one every cycle.",
        spec_source="merged",
        behavior_hypotheses=[],
        behavior_contracts=[{"kind": "counter_increment", "signal": "count", "expectation": "increment_by_one"}],
        assumptions=[],
        confidence=0.9,
    )
    locations = BugLocationRanking(candidates=["line 12"], rationale="arithmetic mismatch", confidence=0.8)
    bug_types = BugTypeRanking(candidates=["off_by_one_increment"], rationale="increment is too large", confidence=0.8)
    simulation = SimulationEvidence(
        pass_fail_markers=["TB_FAIL"],
        failures=[SimulationFailure(kind="mismatch", signal="count", message="expected 3 got 4")],
        tb_execution_ok=True,
        tb_spec_coverage_ok=True,
        checker_bug_suspected=False,
        dut_failure_evidence_trusted=True,
        summary="Functional mismatch on count output.",
        confidence=0.95,
    )

    verdict, report, _contract = judge_with_llm(
        findings=findings,
        evidence=evidence,
        design_intent=inferred_spec,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=simulation,
        run_id="r1",
        default_verdict=Verdict.INCONCLUSIVE,
        llm_client=llm,
    )

    assert verdict == Verdict.DUT_BUG
    assert report.next_stage == "functional_repair"
    assert report.patch_target == "dut"


def test_judge_prompt_keeps_reviewer_gate_and_long_evidence_context():
    llm = FakeLLM(
        {
            "verdict": "inconclusive",
            "summary": "Need TB repair due to missing trustworthy coverage.",
            "confidence": 0.7,
            "blocking_issues": [],
            "next_stage": "tb_repair",
            "patch_target": "tb",
            "repair_scope": "functional_checker",
        }
    )
    long_content = "HEAD-" + ("X" * 900) + "-MID-" + ("Y" * 900) + "-TAIL"
    findings = [
        Finding(
            id="f-rev",
            stage="simulation",
            severity=Severity.HIGH,
            title="Coverage missing",
            detail="TB passed without authoritative spec checks",
            evidence_refs=["run-stdout"],
        )
    ]
    evidence = [
        Evidence(
            id="run-stdout",
            kind="stdout",
            title="Run stdout",
            content=long_content,
            metadata={"contract_kind": "counter_increment", "contract_signal": "count"},
        )
    ]
    inferred_spec = DesignIntentSpec(
        inferred_spec="Counter increments by one each cycle.",
        spec_source="merged",
        behavior_hypotheses=["counter behavior"],
        behavior_contracts=[{"kind": "counter_increment", "signal": "count", "expectation": "increment_by_one"}],
        assumptions=[],
        confidence=0.9,
    )
    locations = BugLocationRanking(candidates=["count <= count + 1"], rationale="expected behavior", confidence=0.8)
    bug_types = BugTypeRanking(candidates=["tb_missing_checker"], rationale="coverage gap", confidence=0.75)
    simulation = SimulationEvidence(
        pass_fail_markers=["TB_PASS", "TB_DONE", "TB_FUNC_CHECK_SKIPPED"],
        failures=[],
        tb_execution_ok=True,
        tb_spec_coverage_ok=False,
        checker_bug_suspected=False,
        dut_failure_evidence_trusted=False,
        failure_mode="missing_spec_coverage",
        coverage_gaps=["tb_reported_functional_checks_skipped", "no_spec_contract_evidence"],
        summary="TB ran but did not complete authoritative spec coverage.",
        confidence=0.92,
    )

    verdict, _report, _contract = judge_with_llm(
        findings=findings,
        evidence=evidence,
        design_intent=inferred_spec,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=simulation,
        run_id="r1",
        default_verdict=Verdict.INCONCLUSIVE,
        llm_client=llm,
    )

    prompt = llm.prompts[0]
    assert verdict == Verdict.INCONCLUSIVE
    assert "TB gate input:" in prompt
    assert "missing_spec_coverage" in prompt
    assert "tb_reported_functional_checks_skipped" in prompt
    assert "HEAD-" in prompt
    assert "-TAIL" in prompt
