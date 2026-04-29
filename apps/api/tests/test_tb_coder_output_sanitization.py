from app.services.agents.tb_coder_agent import build_minimal_testbench


class _FakeLLM:
    enabled = True

    def __init__(self, response: str) -> None:
        self._response = response
        self.last_prompt = ""

    def generate_completion(self, **_kwargs) -> str:
        self.last_prompt = str(_kwargs.get("prompt", ""))
        return self._response


def test_tb_coder_normalizes_missing_timescale_backtick():
    llm = _FakeLLM(
        "timescale 1ns/1ps\nmodule tb;\ninitial begin $display(\"TB_DONE\"); end\nendmodule\n"
    )
    draft, _ = build_minimal_testbench(
        module_name="dut",
        ports=[{"direction": "input", "name": "clk", "width": ""}],
        attempt=1,
        llm_client=llm,
    )
    assert draft.testbench_source.startswith("`timescale 1ns/1ps")
    assert "module tb;" in draft.testbench_source


def test_tb_coder_extracts_code_block_and_drops_prose():
    llm = _FakeLLM(
        "Here is the testbench:\n```verilog\n`timescale 1ns/1ps\nmodule tb;\nendmodule\n```\nThis should help."
    )
    draft, _ = build_minimal_testbench(
        module_name="dut",
        ports=[{"direction": "input", "name": "clk", "width": ""}],
        attempt=1,
        llm_client=llm,
    )
    source = draft.testbench_source
    assert source.startswith("`timescale 1ns/1ps")
    assert "module tb;" in source
    assert "This should help." not in source


def test_tb_coder_extracts_module_tb_from_mixed_text():
    llm = _FakeLLM(
        "note\n`timescale 1ns/1ps\nmodule helper;\nendmodule\nmodule tb;\ninitial begin end\nendmodule\npost"
    )
    draft, _ = build_minimal_testbench(
        module_name="dut",
        ports=[{"direction": "input", "name": "clk", "width": ""}],
        attempt=1,
        llm_client=llm,
    )
    source = draft.testbench_source
    assert "module tb;" in source
    assert "module helper;" not in source


def test_tb_coder_prompt_prefers_conservative_spec_first_policy():
    llm = _FakeLLM("`timescale 1ns/1ps\nmodule tb;\nendmodule\n")
    _draft, _ = build_minimal_testbench(
        module_name="dut",
        ports=[{"direction": "input", "name": "clk", "width": ""}],
        attempt=1,
        llm_client=llm,
    )
    prompt = llm.last_prompt
    assert "SPEC-FIRST" in prompt
    assert "Do NOT over-test beyond stated requirements" in prompt
    assert "Do not fail on assumptions not grounded in the provided requirements." in prompt
    assert "Add 1-3 core functional checkers maximum" in prompt


def test_tb_coder_rejects_intrusive_force_release_testbench():
    llm = _FakeLLM("`timescale 1ns/1ps\nmodule tb;\nendmodule\n")
    _draft, _contract = build_minimal_testbench(
        module_name="dut",
        ports=[
            {"direction": "input", "name": "clk", "width": ""},
            {"direction": "output", "name": "count", "width": "[3:0]"},
        ],
        attempt=1,
        llm_client=llm,
    )
    prompt = llm.last_prompt
    assert "`force`/`release`" in prompt
    assert "overwrite DUT internal state from the TB" in prompt
    assert "Do NOT add illegal-value, recovery, or robustness tests" in prompt
    assert "Focus on nominal and explicitly required behavior only." in prompt


def test_tb_coder_prompt_rejects_hidden_post_reset_hold_assumptions():
    llm = _FakeLLM("`timescale 1ns/1ps\nmodule tb;\nendmodule\n")
    _draft, _contract = build_minimal_testbench(
        module_name="counter",
        ports=[
            {"direction": "input", "name": "clk", "width": ""},
            {"direction": "input", "name": "rst_n", "width": ""},
            {"direction": "output", "name": "count", "width": "[3:0]"},
        ],
        attempt=1,
        llm_client=llm,
    )
    prompt = llm.last_prompt
    assert "Do NOT assume that the first functional sample after reset release must still equal the reset value" in prompt
    assert 'Keep reset checks and post-reset functional progression as separate checks.' in prompt
    assert "If timing is ambiguous, delay the first functional checker or print `TB_FUNC_CHECK_SKIPPED` instead of inventing a strict failure." in prompt
    assert "the first checked `posedge clk` should usually compare against the first post-reset functional result" in prompt
    assert "align index 0 / first loop iteration with the first intended functional observation after reset release" in prompt
    assert 'Do NOT write a checker or comment like "after reset release, expect the counter to be 0 and increment on the next posedge"' in prompt


def test_tb_coder_prompt_requires_string_based_tb_fail_task():
    llm = _FakeLLM("`timescale 1ns/1ps\nmodule tb;\nendmodule\n")
    _draft, _contract = build_minimal_testbench(
        module_name="counter",
        ports=[
            {"direction": "input", "name": "clk", "width": ""},
            {"direction": "input", "name": "rst_n", "width": ""},
            {"direction": "output", "name": "count", "width": "[3:0]"},
        ],
        attempt=1,
        llm_client=llm,
    )
    prompt = llm.last_prompt
    assert "task tb_fail(input string msg)" in prompt
