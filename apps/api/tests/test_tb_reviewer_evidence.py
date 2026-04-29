from app.domain.enums import AgentExecutionStatus
from app.services.agents.simulation_reviewer_agent import summarize_simulation
from app.services.agents.tb_coder_agent import build_minimal_testbench
from app.services.execution_engine import ExecutionResult
from app.services.review.reviewer import review_run_result


class FakeCompletionLLM:
    enabled = True

    def generate_completion(self, **_kwargs):
        return """
```verilog
module tb;
  initial begin
    $display("TB_FUNC_CHECK_PASS");
    $display("TB_PASS");
    $display("TB_DONE");
    $finish;
  end
endmodule
```
"""


def test_tb_coder_reports_unavailable_without_llm_client():
    draft, contract = build_minimal_testbench(
        module_name="dut",
        ports=[{"direction": "input", "name": "a", "width": ""}],
    )

    assert contract.status == AgentExecutionStatus.UNAVAILABLE
    assert contract.failure_reason == "LLM client unavailable for TB generation"
    assert draft.testbench_source == "// TB generation failed.\n"


def test_tb_coder_normalizes_fake_llm_verilog_response():
    draft, contract = build_minimal_testbench(
        module_name="dut",
        ports=[{"direction": "input", "name": "a", "width": ""}],
        llm_client=FakeCompletionLLM(),
    )

    assert contract.status == AgentExecutionStatus.SUCCESS
    assert draft.testbench_source.startswith("`timescale 1ns/1ps")
    assert "module tb" in draft.testbench_source
    assert "TB_PASS" in draft.testbench_source


def test_reviewer_parses_explicit_failure_markers():
    result = ExecutionResult(
        command=["vvp", "out.vvp"],
        exit_code=0,
        stdout="TB_START_ATTEMPT_1\nTB_FAIL: mismatch at t=20 expected=1 got=0\n",
        stderr="",
        timed_out=False,
    )

    findings, evidence, verdict = review_run_result(result)

    assert verdict.value == "dut_bug"
    assert findings
    assert any("TB_FAIL" in item.content for item in evidence if item.kind == "stdout")


def test_reviewer_requires_functional_check_marker_for_clean_pass():
    result = ExecutionResult(
        command=["vvp", "out.vvp"],
        exit_code=0,
        stdout="TB_START\nTB_PASS\nTB_DONE\n",
        stderr="",
        timed_out=False,
    )

    findings, evidence, verdict = review_run_result(result)
    simulation, _contract = summarize_simulation(evidence, run_id="r1", llm_client=None)

    assert verdict.value == "inconclusive"
    assert any(item.id == "tb-functional-check-missing" for item in findings)
    assert simulation.tb_execution_ok is True
    assert simulation.tb_spec_coverage_ok is False
