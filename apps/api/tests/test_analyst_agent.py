from app.domain.agent_contracts import AnalystReport
from app.domain.enums import AgentExecutionStatus, AgentRole
from app.services.agents.analyst_agent import _build_analyst_system_prompt, analyze_semantic_context


class FakeAnalystLLM:
    enabled = True

    def __init__(self, payload):
        self.payload = payload
        self.prompts: list[str] = []

    def generate_structured_with_policy(self, *, user_prompt, **_kwargs):
        self.prompts.append(str(user_prompt))
        return self.payload, [{"attempt": 1, "model": "fake-analyst", "structured_output_valid": bool(self.payload)}]


def test_analyst_agent_returns_combined_semantic_report():
    llm = FakeAnalystLLM(
        {
            "design_intent": "4-bit counter increments by one every cycle and clears to zero on active-low reset.",
            "behavior_hypotheses": ["counter", "reset"],
            "behavior_contracts": [
                {
                    "kind": "counter_increment",
                    "signal": "count",
                    "source_signal": "count",
                    "guard_signal": "",
                    "trigger_signal": "",
                    "from_state": "",
                    "to_state": "",
                    "window_cycles": "",
                    "expectation": "increment_by_one",
                },
                {
                    "kind": "reset_behavior",
                    "signal": "count",
                    "source_signal": "",
                    "guard_signal": "",
                    "trigger_signal": "rst_n",
                    "from_state": "",
                    "to_state": "",
                    "window_cycles": "",
                    "expectation": "clear_to_zero",
                },
            ],
            "assumptions": [],
            "design_confidence": 0.92,
            "location_candidates": ["count update path"],
            "location_confidence": 0.78,
            "type_candidates": ["counter_update_bug"],
            "type_confidence": 0.74,
            "checker_hints": ["counter_increment", "reset_behavior"],
            "summary": "Counter intent and likely update bug localized.",
        }
    )

    report, contract = analyze_semantic_context(
        source_code="module counter(...); endmodule",
        module_name="counter",
        findings=[],
        run_id="run-analyst-1",
        llm_client=llm,
        user_context="4-bit counter increments by one every rising edge and clears to zero on active-low reset.",
    )

    assert isinstance(report, AnalystReport)
    assert report.design_intent.inferred_spec.startswith("4-bit counter increments")
    assert report.location_ranking.candidates == ["count update path"]
    assert report.bug_type_ranking.candidates == ["counter_update_bug"]
    assert report.checker_hints == ["counter_increment", "reset_behavior"]
    assert contract.role == AgentRole.ANALYST
    assert contract.status == AgentExecutionStatus.SUCCESS


def test_analyst_agent_returns_unavailable_without_llm():
    report, contract = analyze_semantic_context(
        source_code="module m; endmodule",
        module_name="m",
        findings=[],
        run_id="run-analyst-2",
        llm_client=None,
        user_context=None,
    )

    assert report.design_intent.inferred_spec == "unknown"
    assert report.location_ranking.candidates == []
    assert report.bug_type_ranking.candidates == []
    assert contract.role == AgentRole.ANALYST
    assert contract.status == AgentExecutionStatus.UNAVAILABLE


def test_analyst_agent_accepts_legacy_confidence_field_from_provider():
    llm = FakeAnalystLLM(
        {
            "design_intent": "Counter increments by one on each rising edge.",
            "behavior_hypotheses": ["counter"],
            "behavior_contracts": [
                {
                    "kind": "counter_increment",
                    "signal": "count",
                    "source_signal": "count",
                    "guard_signal": "",
                    "trigger_signal": "",
                    "from_state": "",
                    "to_state": "",
                    "window_cycles": "",
                    "expectation": "increment_by_one",
                }
            ],
            "assumptions": [],
            "confidence": 0.88,
            "location_candidates": [],
            "location_confidence": 0.0,
            "type_candidates": [],
            "type_confidence": 0.0,
            "checker_hints": ["counter_increment"],
            "summary": "Legacy-confidence analyst output.",
        }
    )

    report, contract = analyze_semantic_context(
        source_code="module counter(...); endmodule",
        module_name="counter",
        findings=[],
        run_id="run-analyst-3",
        llm_client=llm,
        user_context="Counter increments by one.",
    )

    assert report.design_intent.confidence == 0.88
    assert contract.status == AgentExecutionStatus.SUCCESS


def test_analyst_prompt_avoids_intrusive_force_examples():
    prompt = _build_analyst_system_prompt(
        module_name="counter",
        source_code="module counter; endmodule",
        findings=[],
        user_context="Counter increments by 2.",
    )

    assert "Force the state" not in prompt
    assert "Force the state" not in prompt
    assert "Do not infer 'always increment' intent if it breaks this stability." in prompt
