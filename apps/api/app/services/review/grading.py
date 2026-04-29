from __future__ import annotations

from app.domain.enums import (
    ExecutionStatus,
    FunctionalStatus,
    OverallLabel,
    QualityLevel,
    RootCause,
    Severity,
    Verdict,
)
from app.domain.models import Finding


def _has_failure_token(text: str) -> bool:
    lower = text.lower()
    return any(token in lower for token in ["assert", "mismatch", "tb_error", "fatal", "error:", "failed"])


def is_actionable_nit_finding(finding: Finding) -> bool:
    if finding.stage == "compile" and finding.id.startswith("compile-warning-"):
        return True
    if finding.id.startswith("static-blocking-seq-"):
        return True
    if finding.id in {"top-module-fallback", "multiple-modules-detected"}:
        return True
    return finding.stage == "static" and finding.id.startswith("style-")


def is_advisory_finding(finding: Finding) -> bool:
    if finding.id == "static-case-default":
        return True
    if finding.id == "static-handshake-comb-intent":
        return True
    if finding.id.startswith("static-incomplete-comb-") and finding.severity == Severity.LOW:
        return True
    return False


def compute_grade(
    *,
    verdict: Verdict,
    findings: list[Finding],
    compile_exit_code: int,
    run_exit_code: int | None,
    run_stdout: str,
    run_stderr: str,
) -> tuple[ExecutionStatus, FunctionalStatus, QualityLevel, RootCause, OverallLabel]:
    if compile_exit_code != 0:
        return (
            ExecutionStatus.COMPILE_FAILED,
            FunctionalStatus.UNKNOWN,
            QualityLevel.BLOCKING_DEFECT,
            RootCause.INCONCLUSIVE,
            OverallLabel.FAIL_COMPILE,
        )

    if run_exit_code is None:
        return (
            ExecutionStatus.SIM_FAILED,
            FunctionalStatus.UNKNOWN,
            QualityLevel.BLOCKING_DEFECT,
            RootCause.INCONCLUSIVE,
            OverallLabel.INCONCLUSIVE,
        )

    if run_exit_code != 0:
        return (
            ExecutionStatus.SIM_FAILED,
            FunctionalStatus.UNKNOWN,
            QualityLevel.BLOCKING_DEFECT,
            RootCause.INCONCLUSIVE,
            OverallLabel.INCONCLUSIVE,
        )

    has_tb_done = "TB_DONE" in run_stdout
    has_tb_pass = "TB_PASS" in run_stdout
    has_tb_func_check_pass = "TB_FUNC_CHECK_PASS" in run_stdout
    has_failure = _has_failure_token(run_stdout) or _has_failure_token(run_stderr)
    if verdict in {Verdict.DUT_BUG, Verdict.TB_ERROR} or has_failure:
        functional_status = FunctionalStatus.FAILED
    elif has_tb_done and has_tb_pass and has_tb_func_check_pass and not has_failure:
        functional_status = FunctionalStatus.PASSED
    else:
        functional_status = FunctionalStatus.UNKNOWN

    if verdict == Verdict.DUT_BUG:
        return (
            ExecutionStatus.SIM_PASSED,
            FunctionalStatus.FAILED,
            QualityLevel.BLOCKING_DEFECT,
            RootCause.DUT_BUG,
            OverallLabel.FAIL_DUT,
        )

    if verdict == Verdict.TB_ERROR:
        return (
            ExecutionStatus.SIM_PASSED,
            FunctionalStatus.FAILED,
            QualityLevel.BLOCKING_DEFECT,
            RootCause.TB_BUG,
            OverallLabel.FAIL_TB,
        )

    severities = {f.severity for f in findings}
    actionable_nits = [finding for finding in findings if is_actionable_nit_finding(finding)]
    advisory_findings = [finding for finding in findings if is_advisory_finding(finding)]

    if Severity.HIGH in severities or Severity.CRITICAL in severities:
        quality = QualityLevel.MAJOR_RISK
        root = RootCause.SPEC_GAP if functional_status == FunctionalStatus.PASSED else RootCause.INCONCLUSIVE
        label = OverallLabel.PASS_WITH_RISK if functional_status != FunctionalStatus.FAILED else OverallLabel.INCONCLUSIVE
        return (ExecutionStatus.SIM_PASSED, functional_status, quality, root, label)

    # low/medium findings but runnable
    if functional_status in {FunctionalStatus.PASSED, FunctionalStatus.UNKNOWN} and actionable_nits and len(actionable_nits) == len(findings):
        quality = QualityLevel.MINOR_NIT
        if verdict == Verdict.TB_ERROR:
            root = RootCause.STYLE_NIT
        elif verdict == Verdict.DUT_BUG:
            root = RootCause.STYLE_NIT
        else:
            root = RootCause.LINT_NIT if findings else RootCause.NO_ISSUE
        return (
            ExecutionStatus.SIM_PASSED,
            functional_status,
            quality,
            root,
            OverallLabel.PASS_WITH_NITS,
        )

    if functional_status == FunctionalStatus.PASSED:
        return (
            ExecutionStatus.SIM_PASSED,
            functional_status,
            QualityLevel.CLEAN,
            RootCause.NO_ISSUE,
            OverallLabel.PASS_CLEAN,
        )

    # fallback
    return (
        ExecutionStatus.SIM_PASSED,
        FunctionalStatus.UNKNOWN,
        QualityLevel.MAJOR_RISK,
        RootCause.INCONCLUSIVE,
        OverallLabel.INCONCLUSIVE,
    )
