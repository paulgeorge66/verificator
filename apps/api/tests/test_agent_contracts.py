from app.domain.agent_contracts import (
    BugLocationRanking,
    BugTypeRanking,
    CriticReview,
    DesignIntentSpec,
    FixProposal,
    JudgementReport,
    SimulationEvidence,
    StaticAnalysisReport,
    TestbenchDraft,
)


def test_agent_output_models_validate_and_serialize():
    static_report = StaticAnalysisReport(
        findings=[{"id": "f1", "stage": "static", "severity": "low", "title": "t", "detail": "d"}],
        summary="ok",
    )
    intent = DesignIntentSpec(
        inferred_spec="Counter with async reset",
        spec_source="inferred",
        behavior_hypotheses=["increments by one each clk"],
    )
    locations = BugLocationRanking(candidates=["line 10"], rationale="suspicious arithmetic")
    bug_types = BugTypeRanking(candidates=["overflow"], rationale="width mismatch")
    tb = TestbenchDraft(testbench_source="module tb; endmodule", expected_probes=["count"])
    sim = SimulationEvidence(
        pass_fail_markers=["TB_PASS"],
        failures=[],
        summary="pass",
    )
    judge = JudgementReport(verdict="inconclusive", rationale="no deterministic failure evidence")
    fix = FixProposal(summary="no-op", patch_available=False)
    critic = CriticReview(approved=True, concerns=[])

    payload = {
        "static": static_report.model_dump(),
        "intent": intent.model_dump(),
        "locations": locations.model_dump(),
        "types": bug_types.model_dump(),
        "tb": tb.model_dump(),
        "simulation": sim.model_dump(),
        "judge": judge.model_dump(),
        "fix": fix.model_dump(),
        "critic": critic.model_dump(),
    }

    assert payload["intent"]["spec_source"] == "inferred"
    assert payload["simulation"]["pass_fail_markers"] == ["TB_PASS"]
