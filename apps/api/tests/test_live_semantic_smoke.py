from __future__ import annotations

import os

from fastapi.testclient import TestClient
import pytest

from app.main import app


def _live_llm_enabled() -> bool:
    return os.getenv("VERIFICATOR_LLM_ALLOW_IN_TESTS") == "1" and bool(
        os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENAI_API_KEY") or os.getenv("VERIFICATOR_OPENROUTER_API_KEY")
    )


pytestmark = pytest.mark.skipif(not _live_llm_enabled(), reason="live LLM smoke probes require explicit opt-in and API key")


def test_live_semantic_smoke_neutral_counter_with_user_spec_generates_checker():
    client = TestClient(app)
    response = client.post(
        "/api/analysis",
        json={
            "source_code": """
module m(input c, input r, output reg [3:0] q);
  always @(posedge c or negedge r) begin
    if (!r) q <= 4'd0;
    else q <= q + 4'd1;
  end
endmodule
""",
            "language": "verilog",
            "simulator": "icarus",
            "timeout_sec": 8,
            "user_context": "4-bit counter increments by one every rising edge and clears to zero on active-low reset.",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert {item["kind"] for item in body["inferred_spec"]["behavior_contracts"]} >= {"counter_increment", "reset_behavior"}
    assert "TB_FUNC_CHECK_PASS" in body["simulation_result"]["pass_fail_markers"]
    assert body["overall_label"] == "PASS_CLEAN"


def test_live_semantic_smoke_neutral_ready_valid_with_user_spec_generates_functional_check():
    client = TestClient(app)
    response = client.post(
        "/api/analysis",
        json={
            "source_code": """
module m(input x, input z, input b, output reg a, output reg [7:0] d);
  always @(posedge x or negedge z) begin
    if (!z) begin
      a <= 1'b0;
      d <= 8'h00;
    end else if (b) begin
      a <= 1'b0;
      d <= d + 8'h01;
    end else begin
      a <= 1'b1;
      d <= d + 8'h01;
    end
  end
endmodule
""",
            "language": "verilog",
            "simulator": "icarus",
            "timeout_sec": 8,
            "user_context": "Signal a is valid, b is ready, d is payload. Once a is asserted while b is low, a must stay high and d must remain stable until b goes high.",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert any(item["kind"] == "ready_valid_hold" for item in body["inferred_spec"]["behavior_contracts"])
    assert "TB_FUNC_CHECK_SKIPPED" not in body["simulation_result"]["pass_fail_markers"]
    assert "tb-functional-check-missing" not in {item["id"] for item in body["findings"]}


def test_live_semantic_smoke_neutral_fsm_with_user_spec_generates_transition_checker():
    client = TestClient(app)
    response = client.post(
        "/api/analysis",
        json={
            "source_code": """
module m(input c, input r, input t, output reg [1:0] s);
  always @(posedge c or negedge r) begin
    if (!r) s <= 2'd0;
    else if (t) s <= 2'd0;
  end
endmodule
""",
            "language": "verilog",
            "simulator": "icarus",
            "timeout_sec": 8,
            "user_context": "A 2-bit state machine. On trigger t, state s should transition from 0 to 1 within one cycle after reset is released.",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert any(item["kind"] == "fsm_transition" for item in body["inferred_spec"]["behavior_contracts"])
    assert "TB_FUNC_CHECK_SKIPPED" not in body["simulation_result"]["pass_fail_markers"]
    assert "tb-functional-check-missing" not in {item["id"] for item in body["findings"]}
