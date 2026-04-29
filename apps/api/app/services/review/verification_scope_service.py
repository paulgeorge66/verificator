from __future__ import annotations

from app.domain.enums import OverallLabel, Verdict


def verification_outcome_from_result(
    *,
    overall_label: OverallLabel,
    verdict: Verdict,
) -> str:
    if overall_label == OverallLabel.FAIL_COMPILE:
        return "compile_blocked"
    if overall_label == OverallLabel.FAIL_TB or verdict == Verdict.TB_ERROR:
        return "tb_issue"
    if overall_label in {OverallLabel.FAIL_DUT, OverallLabel.PASS_WITH_RISK} or verdict == Verdict.DUT_BUG:
        return "risk_detected"
    if overall_label in {OverallLabel.PASS_CLEAN, OverallLabel.PASS_WITH_NITS}:
        return "clean_verified"
    return "inconclusive"
