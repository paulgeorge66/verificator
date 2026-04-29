from app.domain.agent_contracts import BugLocationRanking, BugTypeRanking, DesignIntentSpec, SimulationEvidence
from app.domain.agent_contracts import SimulationFailure
from app.domain.enums import AgentExecutionStatus, RepairTarget, Severity, Verdict
from app.domain.models import Finding
from app.services.agents.fix_agent import _source_excerpt_block, propose_patch_with_llm


class CapturingLLM:
    enabled = True

    def __init__(self, response: dict[str, object] | None) -> None:
        self.response = response
        self.prompts: list[str] = []

    def generate_structured_with_policy(self, *, user_prompt, **_kwargs):
        self.prompts.append(str(user_prompt))
        return self.response, [{"attempt": 1, "model": "fake-fix", "structured_output_valid": bool(self.response)}]


def _base_inputs() -> tuple[DesignIntentSpec, BugLocationRanking, BugTypeRanking, SimulationEvidence]:
    return (
        DesignIntentSpec(
            inferred_spec="Stream output must hold valid and payload stable until ready.",
            spec_source="user",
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
        ),
        BugLocationRanking(candidates=["valid/data assignment under !ready"], rationale="contract violation", confidence=0.8),
        BugTypeRanking(candidates=["ready_valid_handshake_bug"], rationale="contract violation", confidence=0.82),
        SimulationEvidence(
            summary="Generated checker observed valid/data changing while ready was low.",
            failures=[],
            pass_fail_markers=["TB_FAIL"],
            confidence=0.91,
        ),
    )


def test_fix_agent_prompt_includes_contract_guidance_and_history():
    llm = CapturingLLM(
        {
            "patched_source": "module dut; endmodule\n// patch",
            "summary": "Repair handshake hold behavior.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    _patch, proposal, contract = propose_patch_with_llm(
        source_code="module dut; endmodule\n",
        run_id="run-1",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: valid/data changed while ready low",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
        repair_history=["Attempt 1 changed wrong branch."],
        attempt_index=2,
    )

    assert proposal.patch_available is True
    assert contract.status == AgentExecutionStatus.SUCCESS
    prompt = llm.prompts[0]
    assert "Repair target: dut" in prompt
    assert "Current repair attempt: 2" in prompt
    assert "Previous unsuccessful repair attempts:" in prompt
    assert "preserve valid asserted and keep payload/data stable while guard ready is low" in prompt
    assert proposal.repair_mechanism is not None
    assert proposal.repair_mechanism.failure_mechanism
    assert proposal.repair_mechanism.proposed_mechanism_change
    assert _patch.repair_mechanism_summary is not None
    assert _patch.expected_effect_on_evidence


def test_fix_agent_returns_no_patch_when_llm_produces_unchanged_source():
    llm = CapturingLLM(
        {
            "patched_source": "module dut; endmodule\n",
            "summary": "No safe patch.",
            "confidence": 0.2,
            "blocking_issues": ["insufficient evidence"],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    patch, proposal, contract = propose_patch_with_llm(
        source_code="module dut; endmodule\n",
        run_id="run-2",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    assert patch.available is False
    assert proposal.patch_available is False
    assert contract.status == AgentExecutionStatus.INSUFFICIENT_EVIDENCE
    assert proposal.repair_mechanism is not None


def test_fix_agent_rejects_whitespace_only_patch():
    llm = CapturingLLM(
        {
            "patched_source": "module dut; endmodule\n\n",
            "summary": "format tweak only",
            "confidence": 0.2,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    patch, proposal, contract = propose_patch_with_llm(
        source_code="module dut; endmodule\n",
        run_id="run-whitespace-only",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    assert patch.available is False
    assert proposal.patch_available is False
    assert contract.status == AgentExecutionStatus.INSUFFICIENT_EVIDENCE
    assert "whitespace" in proposal.summary.lower()


def test_fix_agent_counter_prompt_rejects_first_post_reset_hold_hacks():
    llm = CapturingLLM(
        {
            "patched_source": "module counter;\nendmodule\n",
            "summary": "No safe RTL patch.",
            "confidence": 0.2,
            "blocking_issues": ["checker likely starts too early"],
        }
    )
    design_intent = DesignIntentSpec(
        inferred_spec="4-bit counter increments by one every cycle and wraps to zero.",
        spec_source="user",
        behavior_hypotheses=["counter"],
        behavior_contracts=[
            {"kind": "reset_behavior", "signal": "count", "expectation": "clear_to_zero"},
            {"kind": "counter_increment", "signal": "count", "expectation": "increment_by_one"},
        ],
        assumptions=[],
        confidence=0.9,
    )
    locations = BugLocationRanking(candidates=["always @(posedge clk or negedge rst_n)"], rationale="cycle-0 mismatch", confidence=0.7)
    bug_types = BugTypeRanking(candidates=["reset_release_sampling_mismatch"], rationale="first checked edge likely off-by-one", confidence=0.76)
    sim = SimulationEvidence(
        summary="Mismatch appears on the first checked cycle after reset release.",
        failures=[
            SimulationFailure(
                kind="tb_fail",
                signal="count",
                message="Error at cycle 0: Expected 0, Got 1 after reset release",
                contract_kind="unspecified",
            )
        ],
        pass_fail_markers=["TB_FAIL"],
        temporal_ambiguity_suspected=True,
        reset_release_sampling_ambiguity=True,
        confidence=0.88,
    )
    patch, proposal, contract = propose_patch_with_llm(
        source_code="module counter;\nendmodule\n",
        run_id="run-reset-cycle0",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="cycle-0 mismatch after reset release",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0]
    assert patch.available is False
    assert proposal.patch_available is False
    assert contract.status == AgentExecutionStatus.INSUFFICIENT_EVIDENCE
    assert "Do not reinterpret a mismatch on the first checked cycle after reset release as a reset bug" in prompt
    assert "prefer no RTL patch over adding helper state that delays normal DUT progression" in prompt


def test_fix_agent_tb_recovery_mode_uses_deterministic_protocol_activity_fallback_when_llm_returns_no_output():
    llm = CapturingLLM(None)
    design_intent, locations, bug_types, sim = _base_inputs()
    tb_source = """`timescale 1ns/1ps
module tb;
  reg clk;
  reg rst_n;
  reg ready;
  wire valid;
  wire [7:0] data;

  reg tb_seen_protocol_activity;
  reg tb_prev_valid;
  reg tb_prev_ready;
  reg [7:0] tb_prev_data;

  dut dut (
    .clk(clk),
    .rst_n(rst_n),
    .ready(ready),
    .valid(valid),
    .data(data)
  );

  task automatic tb_fail(input string msg);
    begin
      $display("TB_FAIL: %s", msg);
      $display("TB_DONE");
      $finish;
    end
  endtask

  always #5 clk = ~clk;

  always @(posedge clk) begin
    #1;
    if (!rst_n) begin
      tb_seen_protocol_activity = 1'b0;
      tb_prev_valid = 1'b0;
      tb_prev_ready = 1'b0;
      tb_prev_data = '0;
    end else begin
      if (valid === 1'b1) tb_seen_protocol_activity = 1'b1;
      if (tb_prev_valid === 1'b1 && tb_prev_ready === 1'b0) begin
        if (valid !== 1'b1) tb_fail("contract_kind=ready_valid_hold contract_signal=valid expected_behavior=hold_until_ready valid dropped while backpressure");
        if (data !== tb_prev_data) tb_fail("contract_kind=ready_valid_hold contract_signal=data expected_behavior=hold_until_ready output data changed while waiting for ready");
      end
      tb_prev_valid = valid;
      tb_prev_ready = ready;
      tb_prev_data = data;
    end
  end

  initial begin
    $dumpfile("wave.vcd");
    $dumpvars(0, tb);
    $display("TB_START_ATTEMPT_1");
    clk = 1'b0;
    rst_n = 1'b0;
    ready = '0;
    #2 rst_n = 1'b1;
    #10;
    ready = 1'b1;
    @(posedge clk);
    #1;
    ready = 1'b0;
    @(posedge clk);
    #1;
    ready = 1'b1;
    @(posedge clk);
    #1;
    if (tb_seen_protocol_activity !== 1'b1) tb_fail("checker bug protocol activity not observed for valid under generated ready/valid stimulus");
    $display("TB_FUNC_CHECK_PASS");
    $display("TB_PASS");
    $display("TB_DONE");
    $finish;
  end
endmodule
"""
    patch, proposal, contract = propose_patch_with_llm(
        source_code=tb_source,
        run_id="run-tb-fallback",
        verdict=Verdict.TB_ERROR,
        llm_client=llm,
        findings_text="checker bug protocol activity not observed for valid under generated ready/valid stimulus",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.TB,
        mode="tb_fix_recovery",
        target_file="tb.sv",
    )

    assert patch.available is True
    assert proposal.patch_available is True
    assert contract.status == AgentExecutionStatus.SUCCESS
    assert "recovery stimulus: extra ready/valid observation window" in patch.proposed_source.lower()
    assert "stronger ready/valid observation window" in proposal.summary.lower()
    assert patch.repair_mechanism_summary is not None


def test_fix_agent_repair_mechanism_focuses_on_failure_and_target_region():
    llm = CapturingLLM(
        {
            "patched_source": "module dut; endmodule\n// patch",
            "summary": "Repair handshake hold behavior.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    _patch, proposal, _contract = propose_patch_with_llm(
        source_code="module dut; endmodule\n",
        run_id="run-mech-1",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: valid/data changed while ready low",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    mechanism = proposal.repair_mechanism
    assert mechanism is not None
    assert "ready_valid_hold" in mechanism.failure_mechanism or "hold" in mechanism.failure_mechanism.lower()
    assert mechanism.target_region
    assert mechanism.expected_effect_on_evidence


def test_fix_agent_retry_prompt_requires_materially_different_strategy():
    llm = CapturingLLM(
        {
            "patched_source": "module dut; endmodule\n// patch",
            "summary": "Retry with a different approach.",
            "confidence": 0.72,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    propose_patch_with_llm(
        source_code="module dut; endmodule\n",
        run_id="run-3",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
        repair_history=["Attempt 1 only toggled data-hold logic and still failed."],
        attempt_index=2,
    )

    prompt = llm.prompts[0].lower()
    assert "do not repeat the same ineffective edit" in prompt
    assert "choose a materially different repair strategy" in prompt


def test_fix_agent_retry_prompt_includes_unchanged_failure_signature_context():
    llm = CapturingLLM(
        {
            "patched_source": "module dut; endmodule\n// patch",
            "summary": "Retry with a different mechanism.",
            "confidence": 0.72,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    propose_patch_with_llm(
        source_code="module dut; endmodule\n",
        run_id="run-3b",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
        repair_history=[
            "functional_repair/dut [strategies=add_pending_flag,hold_valid] summary=Attempt 1. Failure before=ready_valid_hold|valid|hold_until_ready. Outcome=same failure signature persisted after apply."
        ],
        attempt_index=2,
    )

    prompt = llm.prompts[0].lower()
    assert "same failure signature persisted after apply" in prompt
    assert "do not repeat the same ineffective edit" in prompt
    assert "choose a materially different repair strategy" in prompt


def test_source_excerpt_block_falls_back_to_contract_signal_identifiers():
    source = """module stream_loader(
input clk,
input rst_n,
input ready,
output reg valid,
output reg [7:0] data
);
always @(posedge clk or negedge rst_n) begin
  if (!rst_n) begin
    valid <= 1'b0;
    data <= 8'h00;
  end else if (ready) begin
    valid <= 1'b0;
    data <= data + 8'h01;
  end else begin
    valid <= 1'b1;
    data <= data + 8'h01;
  end
end
endmodule
"""
    excerpts = _source_excerpt_block(
        source_code=source,
        location_ranking=BugLocationRanking(
            candidates=["ready_valid_handshake_bug on valid/data while ready is low"],
            rationale="contract violation",
            confidence=0.8,
        ),
        findings=None,
    )

    combined = "\n".join(excerpts).lower()
    assert "valid <= 1'b0" in combined or "valid <= 1'b1" in combined
    assert "data <= data + 8'h01" in combined


def test_fix_agent_retry_prompt_mentions_unchanged_failure_signature_and_strategy_tags():
    llm = CapturingLLM(
        {
            "patched_source": "module dut; endmodule\n// patch",
            "summary": "Retry with a new mechanism.",
            "confidence": 0.73,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    propose_patch_with_llm(
        source_code="module dut; endmodule\n",
        run_id="run-3b",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
        repair_history=[
            (
                "functional_repair/dut: Hold valid/data under stall. "
                "Strategy tags: pending_flag, payload_staging. "
                "Failure signature before: ready_valid_hold|TB_FAIL|sim-contract-failure. "
                "The same failure signature persisted after this attempt."
            )
        ],
        attempt_index=2,
    )

    prompt = llm.prompts[0].lower()
    assert "same failure signature persisted after this attempt" in prompt
    assert "strategy tags: pending_flag, payload_staging" in prompt
    assert "do not reuse a previously failed repair mechanism" in prompt


def test_fix_agent_counter_guidance_mentions_transition_threshold_consistency():
    llm = CapturingLLM(
        {
            "patched_source": "module controller_buggy; endmodule\n// patch",
            "summary": "Repair counter and transition logic.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent = DesignIntentSpec(
        inferred_spec="Counter increments by one in RUN and FSM transitions safely.",
        spec_source="user",
        behavior_hypotheses=["fsm", "counter"],
        behavior_contracts=[
            {"kind": "counter_increment", "signal": "count", "source_signal": "count", "expectation": "increment_by_one"},
            {
                "kind": "fsm_transition",
                "signal": "state",
                "guard_signal": "start",
                "from_state": "0",
                "to_state": "1",
                "window_cycles": "1",
                "expectation": "transition_within_window",
            },
        ],
        assumptions=[],
        confidence=0.88,
    )
    locations = BugLocationRanking(candidates=["state/counter logic"], rationale="mixed bug", confidence=0.8)
    bug_types = BugTypeRanking(candidates=["counter_increment_bug", "fsm_transition_bug"], rationale="mixed bug", confidence=0.78)
    sim = SimulationEvidence(summary="Counter increment checker failed.", failures=[], pass_fail_markers=["TB_FAIL"], confidence=0.9)
    propose_patch_with_llm(
        source_code="module controller_buggy; endmodule\n",
        run_id="run-4",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure; static-case-default; static-blocking-seq-10",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0].lower()
    assert "re-evaluate transition thresholds or terminal-state conditions" in prompt
    assert "use non-blocking assignments in edge-triggered sequential logic" in prompt
    assert "cover unspecified fsm states safely" in prompt


def test_fix_agent_ready_valid_guidance_mentions_handshake_cycle_stability():
    llm = CapturingLLM(
        {
            "patched_source": "module stream_loader; endmodule\n// patch",
            "summary": "Repair ready/valid source behavior.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    propose_patch_with_llm(
        source_code="module stream_loader; endmodule\n",
        run_id="run-5",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: output data changed while waiting for ready",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0].lower()
    assert "only advance or replace payload when a real handshake occurs" in prompt
    assert "handshake-release cycle" in prompt
    assert "pending flag" in prompt
    assert "separate the active beat from the next beat" in prompt


def test_fix_agent_counter_guidance_mentions_nba_threshold_boundary():
    llm = CapturingLLM(
        {
            "patched_source": "module controller_buggy; endmodule\n// patch",
            "summary": "Repair sequential threshold logic.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent = DesignIntentSpec(
        inferred_spec="Counter increments by one and transitions after the terminal count.",
        spec_source="user",
        behavior_hypotheses=["counter", "fsm"],
        behavior_contracts=[{"kind": "counter_increment", "signal": "count", "source_signal": "count", "expectation": "increment_by_one"}],
        assumptions=[],
        confidence=0.85,
    )
    propose_patch_with_llm(
        source_code="module controller_buggy; endmodule\n",
        run_id="run-6",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: expected counter increment by one",
        design_intent=design_intent,
        location_ranking=BugLocationRanking(candidates=["count update"], rationale="counter", confidence=0.7),
        bug_type_ranking=BugTypeRanking(candidates=["counter_increment_bug"], rationale="counter", confidence=0.7),
        simulation_evidence=SimulationEvidence(summary="counter checker failed", failures=[], pass_fail_markers=["TB_FAIL"], confidence=0.9),
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0].lower()
    assert "because sequential logic uses pre-update values" in prompt
    assert "compare against the last pre-increment value or restructure the update" in prompt


def test_fix_agent_ready_valid_guidance_mentions_internal_phase_for_self_driven_sources():
    llm = CapturingLLM(
        {
            "patched_source": "module stream_loader; endmodule\n// patch",
            "summary": "Repair self-driven source.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    propose_patch_with_llm(
        source_code="""
module stream_loader(
  input wire clk,
  input wire rst_n,
  input wire ready,
  output reg valid,
  output reg [7:0] data
);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      valid <= 1'b0;
      data <= 8'h00;
    end else if (ready) begin
      valid <= 1'b0;
      data <= data + 8'h01;
    end else begin
      valid <= 1'b1;
      data <= data + 8'h01;
    end
  end
endmodule
""",
        run_id="run-7",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: output data changed while waiting for ready",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0].lower()
    assert "introduce an internal next/pending register or a one-bit phase flag" in prompt
    assert "instead of recomputing payload directly from the visible output during stall or handshake release" in prompt


def test_fix_agent_protocol_hold_mode_requests_active_beat_rewrite():
    llm = CapturingLLM(
        {
            "patched_source": "module stream_loader; endmodule\n// patch",
            "summary": "Rewrite active beat management.",
            "confidence": 0.81,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    propose_patch_with_llm(
        source_code="module stream_loader; endmodule\n",
        run_id="run-7b",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: valid/data changed while ready low",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="protocol_hold_fix",
        attempt_index=2,
        repair_history=[
            "functional_repair/dut: prior patch. Strategy tags: pending_flag, payload_staging. Outcome=same failure signature persisted after apply."
        ],
    )

    prompt = llm.prompts[0].lower()
    assert "rewrite the active beat management" in prompt
    assert "self-driven ready/valid-style source" in prompt


def test_fix_agent_protocol_hold_mode_uses_deterministic_fallback_when_llm_returns_no_output():
    llm = CapturingLLM(None)
    design_intent, locations, bug_types, sim = _base_inputs()
    patch, proposal, contract = propose_patch_with_llm(
        source_code="""
module stream_loader(
  input wire clk,
  input wire rst_n,
  input wire ready,
  output reg valid,
  output reg [7:0] data
);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      valid <= 1'b0;
      data <= 8'h00;
    end else if (ready) begin
      valid <= 1'b0;
      data <= data + 8'h01;
    end else begin
      valid <= 1'b1;
      data <= data + 8'h01;
    end
  end
endmodule
""",
        run_id="run-7c",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: valid/data changed while ready low",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="protocol_hold_fix",
    )

    assert patch.available is True
    assert proposal.patch_available is True
    assert contract.status == AgentExecutionStatus.SUCCESS
    assert "deterministic protocol-hold repair" in proposal.summary.lower()
    assert "repair_hold_release" in patch.proposed_source
    assert patch.repair_mechanism_summary is not None


def test_fix_agent_prompt_embeds_repair_examples_for_protocol_and_counter_cases():
    llm = CapturingLLM(
        {
            "patched_source": "module dut; endmodule\n// patch",
            "summary": "Example-aware repair.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    propose_patch_with_llm(
        source_code="module dut; endmodule\n",
        run_id="run-8",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )
    prompt = llm.prompts[0].lower()
    assert "ready/valid-style source" in prompt
    assert "ready/valid-style source" in prompt


def test_fix_agent_source_excerpts_fall_back_to_signal_search_without_line_numbers():
    llm = CapturingLLM(
        {
            "patched_source": "module stream_loader; endmodule\n// patch",
            "summary": "Repair using identifier-focused context.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent, _locations, bug_types, _sim = _base_inputs()
    sim = SimulationEvidence(
        summary="Generated checker observed valid changing while ready was low.",
        failures=[
            SimulationFailure(
                kind="contract_violation",
                message="valid dropped before ready",
                contract_kind="ready_valid_hold",
                contract_signal="valid",
                expected_behavior="hold_until_ready",
            )
        ],
        pass_fail_markers=["TB_FAIL"],
        confidence=0.91,
    )
    locations = BugLocationRanking(
        candidates=["valid/data assignment under !ready branch"],
        rationale="contract violation",
        confidence=0.8,
    )
    propose_patch_with_llm(
        source_code="""
module stream_loader(
  input wire clk,
  input wire rst_n,
  input wire ready,
  output reg valid,
  output reg [7:0] data
);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      valid <= 1'b0;
      data <= 8'h00;
    end else if (ready) begin
      valid <= 1'b0;
      data <= data + 8'h01;
    end else begin
      valid <= 1'b1;
      data <= data + 8'h01;
    end
  end
endmodule
""",
        run_id="run-identifier-excerpts",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: valid dropped before ready",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0]
    assert "Relevant source excerpts:" in prompt
    assert "valid <= 1'b0;" in prompt
    assert "valid <= 1'b1;" in prompt


def test_fix_agent_ready_valid_prompt_lists_protocol_anti_patterns():
    llm = CapturingLLM(
        {
            "patched_source": "module stream_loader; endmodule\n// patch",
            "summary": "Repair protocol source.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    propose_patch_with_llm(
        source_code="module stream_loader; endmodule\n",
        run_id="run-8",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: valid dropped while backpressure",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0].lower()
    assert "anti-pattern to avoid: do not overwrite the current visible payload on the cycle that releases backpressure" in prompt
    assert "anti-pattern to avoid: do not derive both the active beat and the next beat from the same visible output register" in prompt
    assert "do not reuse the visible payload register as both the currently advertised beat and the next beat value" in prompt
    assert "a localized repair may add one staging register and/or one sent/pending flag" in prompt


def test_fix_agent_ready_valid_failure_specific_guidance_mentions_payload_stability():
    llm = CapturingLLM(
        {
            "patched_source": "module stream_loader; endmodule\n// patch",
            "summary": "Repair payload stability.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    sim = sim.model_copy(
        update={
            "failures": [
                SimulationFailure(
                    kind="contract_violation",
                    signal="data",
                    message="output data changed while waiting for ready",
                    contract_kind="ready_valid_hold",
                    contract_signal="data",
                    expected_behavior="hold_until_ready",
                )
            ]
        }
    )
    propose_patch_with_llm(
        source_code="module stream_loader; endmodule\n",
        run_id="run-9",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: output data changed while waiting for ready",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0].lower()
    assert "current remaining failure is payload stability" in prompt
    assert "keep the visible payload unchanged on both stall cycles and the handshake-release cycle" in prompt


def test_fix_agent_ready_valid_failure_specific_guidance_mentions_control_stability():
    llm = CapturingLLM(
        {
            "patched_source": "module stream_loader; endmodule\n// patch",
            "summary": "Repair valid stability.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    sim = sim.model_copy(
        update={
            "failures": [
                SimulationFailure(
                    kind="contract_violation",
                    signal="valid",
                    message="valid dropped while backpressure",
                    contract_kind="ready_valid_hold",
                    contract_signal="valid",
                    expected_behavior="hold_until_ready",
                )
            ]
        }
    )
    propose_patch_with_llm(
        source_code="module stream_loader; endmodule\n",
        run_id="run-10",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: valid dropped while backpressure",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0].lower()
    assert "current remaining failure is control/valid stability" in prompt
    assert "keep the valid/control signal asserted until the stalled beat is actually accepted" in prompt
    assert "after the accepted handshake deassert or re-arm on a later idle branch" in prompt
    assert "highest-priority repair constraint: the current failure is control/valid stability" in prompt
    assert "do not deassert valid/control from a broad ready branch while a beat may still be outstanding" in prompt


def test_fix_agent_stability_window_guidance_prefers_minimal_hold_behavior():
    llm = CapturingLLM(
        {
            "patched_source": "module stable_bus_unit; endmodule\n// patch",
            "summary": "Repair stability window.",
            "confidence": 0.8,
            "blocking_issues": [],
        }
    )
    design_intent = DesignIntentSpec(
        inferred_spec="data_out must remain stable while hold is asserted.",
        spec_source="user",
        behavior_hypotheses=["stability_window"],
        behavior_contracts=[
            {
                "kind": "stability_window",
                "signal": "data_out",
                "guard_signal": "hold",
                "window_cycles": "2",
                "expectation": "stable_while_guard_high",
            }
        ],
        assumptions=[],
        confidence=0.9,
    )
    locations = BugLocationRanking(candidates=["data_out update under hold"], rationale="contract violation", confidence=0.8)
    bug_types = BugTypeRanking(candidates=["stability_window_violation"], rationale="contract violation", confidence=0.8)
    sim = SimulationEvidence(
        summary="data_out changed while hold remained high",
        failures=[
            SimulationFailure(
                kind="contract_violation",
                signal="data_out",
                message="data_out changed while hold remained high",
                contract_kind="stability_window",
                contract_signal="data_out",
                expected_behavior="stable_while_guard_high",
            )
        ],
        pass_fail_markers=["TB_FAIL"],
        confidence=0.9,
    )
    propose_patch_with_llm(
        source_code="module stable_bus_unit; endmodule\n",
        run_id="run-11",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: data_out changed while hold remained high",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0].lower()
    assert "current remaining failure is a stability-window violation" in prompt
    assert "prefer the smallest repair: hold the visible signal unchanged for the whole guarded window" in prompt


def test_fix_agent_prompt_includes_structured_failure_focus_and_source_excerpt():
    llm = CapturingLLM(
        {
            "patched_source": "module stream_loader; endmodule\n// patch",
            "summary": "Repair ready/valid control stability.",
            "confidence": 0.82,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    sim = sim.model_copy(
        update={
            "failures": [
                SimulationFailure(
                    kind="contract_violation",
                    signal="valid",
                    message="valid dropped while backpressure",
                    contract_kind="ready_valid_hold",
                    contract_signal="valid",
                    expected_behavior="hold_until_ready",
                )
            ]
        }
    )
    source = """module stream_loader (
  input wire clk,
  input wire rst_n,
  input wire ready,
  output reg valid,
  output reg [7:0] data
);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      valid <= 1'b0;
      data <= 8'h00;
    end else if (ready) begin
      valid <= 1'b0;
      data <= data + 8'h01;
    end else begin
      valid <= 1'b1;
      data <= data + 8'h01;
    end
  end
endmodule
"""
    propose_patch_with_llm(
        source_code=source,
        run_id="run-12",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: valid dropped while backpressure",
        design_intent=design_intent,
        location_ranking=BugLocationRanking(
            candidates=["line 12: valid <= 1'b0;", "line 15: data <= data + 8'h01;"],
            rationale="dynamic evidence",
            confidence=0.85,
        ),
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        findings=[
            Finding(
                id="sim-contract-failure",
                stage="simulation",
                severity=Severity.HIGH,
                title="Contract failure",
                detail="valid dropped while backpressure",
                line=12,
                module="stream_loader",
                evidence_refs=[],
            )
        ],
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0]
    assert "Failure-focused repair context:" in prompt
    assert "Primary failing contract: ready_valid_hold on valid expects hold_until_ready." in prompt
    assert "Top bug-type hints: ready_valid_handshake_bug" in prompt
    assert "Relevant source excerpts:" in prompt
    assert "line 12" in prompt.lower()
    assert "valid <= 1'b0;" in prompt


def test_fix_agent_counter_prompt_rejects_started_style_post_reset_hold_hacks():
    llm = CapturingLLM(
        {
            "patched_source": "module counter; endmodule\n// patch",
            "summary": "avoid synthetic post-reset hold",
            "confidence": 0.71,
            "blocking_issues": [],
        }
    )
    design_intent = DesignIntentSpec(
        inferred_spec="Counter increments by one every cycle after reset is released.",
        spec_source="user",
        behavior_hypotheses=["counter"],
        behavior_contracts=[
            {"kind": "counter_increment", "signal": "count", "source_signal": "count", "expectation": "increment_by_one"}
        ],
        assumptions=[],
        confidence=0.87,
    )
    propose_patch_with_llm(
        source_code="module counter; endmodule\n",
        run_id="run-counter-reset-guard",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="tb failure at index 0 after reset release",
        design_intent=design_intent,
        location_ranking=BugLocationRanking(candidates=["count update"], rationale="counter timing", confidence=0.7),
        bug_type_ranking=BugTypeRanking(candidates=["counter_increment_bug"], rationale="counter timing", confidence=0.7),
        simulation_evidence=SimulationEvidence(
            summary="First-sample failure after reset release is temporally ambiguous.",
            failures=[
                SimulationFailure(
                    kind="tb_fail",
                    message="Error at index 0: Expected 0, Got 1 after reset release",
                    contract_kind="counter_increment",
                    contract_signal="count",
                    expected_behavior="increment_by_one",
                )
            ],
            pass_fail_markers=["TB_FAIL"],
            confidence=0.84,
            temporal_ambiguity_suspected=True,
            reset_release_sampling_ambiguity=True,
        ),
        target=RepairTarget.DUT,
        mode="functional_fix",
    )

    prompt = llm.prompts[0].lower()
    assert "do not add helper state such as started, init_done, first_cycle_seen, or post_reset_hold" in prompt
    assert "do not insert a synthetic post-reset hold cycle into dut logic" in prompt
    assert "prefer fixing tb/checker observation timing over adding first-cycle exceptions in dut rtl" in prompt


def test_protocol_hold_fix_uses_llm_before_any_deterministic_fallback():
    llm = CapturingLLM(
        {
            "patched_source": "module dut; endmodule\n// llm patch",
            "summary": "LLM protocol repair.",
            "confidence": 0.84,
            "blocking_issues": [],
        }
    )
    design_intent, locations, bug_types, sim = _base_inputs()
    patch, proposal, contract = propose_patch_with_llm(
        source_code="module dut; endmodule\n",
        run_id="run-protocol-llm",
        verdict=Verdict.DUT_BUG,
        llm_client=llm,
        findings_text="sim-contract-failure: valid/data changed while ready low",
        design_intent=design_intent,
        location_ranking=locations,
        bug_type_ranking=bug_types,
        simulation_evidence=sim,
        target=RepairTarget.DUT,
        mode="protocol_hold_fix",
    )

    assert patch.available is True
    assert proposal.patch_available is True
    assert contract.status == AgentExecutionStatus.SUCCESS
    assert llm.prompts
    assert "// llm patch" in patch.proposed_source
