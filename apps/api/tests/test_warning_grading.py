from app.services.execution_engine import ExecutionResult
from app.services.review.reviewer import review_run_result


def test_compile_failure_in_testbench_context_is_reported_as_tb_error():
    result = ExecutionResult(
        command=["iverilog", "-o", "out.vvp", "dut.sv", "tb.sv"],
        exit_code=1,
        stdout="",
        stderr="dut.sv:1: syntax error\n",
        timed_out=False,
    )

    findings, _evidence, verdict = review_run_result(result)

    assert verdict.value == "tb_error"
    assert any(item.id.startswith("compile-") or item.id.startswith("tb-") for item in findings)


def test_checker_bug_marker_is_reported_as_tb_error():
    result = ExecutionResult(
        command=["vvp", "out.vvp"],
        exit_code=0,
        stdout="TB_FAIL: checker bug in generated scoreboard\nTB_DONE\n",
        stderr="",
        timed_out=False,
    )

    findings, _evidence, verdict = review_run_result(result)

    assert verdict.value == "tb_error"
    assert findings
