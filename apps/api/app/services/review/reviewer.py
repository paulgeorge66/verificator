from __future__ import annotations

import re

from app.domain.enums import Severity, Verdict
from app.domain.models import Evidence, Finding
from app.services.execution_engine import ExecutionResult

WARNING_RE = re.compile(r"^(.*warning:.*)$", re.IGNORECASE | re.MULTILINE)
UNKNOWN_MODULE_RE = re.compile(r"Unknown module type:\s*([a-zA-Z_][a-zA-Z0-9_]*)", re.IGNORECASE)
SYNTAX_ERROR_RE = re.compile(r"syntax error", re.IGNORECASE)
MISSING_FILE_RE = re.compile(r"(No such file or directory|Unable to open input file)", re.IGNORECASE)
INCLUDE_MISSING_RE = re.compile(r"(Include file .* not found|cannot open include file)", re.IGNORECASE)
PORT_MISMATCH_RE = re.compile(r"(is not a port of|expects \d+ bits, got \d+|port .* mismatch)", re.IGNORECASE)
FAIL_MARKER_RE = re.compile(r"TB_FAIL:\s*([\s\S]+?)(?=\n|$)", re.IGNORECASE)
TIME_RE = re.compile(r"t(?:ime)?\s*=\s*(\d+)", re.IGNORECASE)
CONTRACT_KIND_RE = re.compile(r"contract_kind=([a-zA-Z0-9_]+)")
CONTRACT_SIGNAL_RE = re.compile(r"contract_signal=([a-zA-Z0-9_]+)")
EXPECTED_BEHAVIOR_RE = re.compile(r"expected_behavior=([a-zA-Z0-9_]+)")


def _classify_explicit_failure(detail: str, has_contract_violation: bool) -> tuple[str, str, Verdict]:
    lowered = detail.lower()
    if has_contract_violation:
        return (
            "sim-contract-failure",
            "Generated contract/checker failure",
            Verdict.INCONCLUSIVE,
        )
    if any(token in lowered for token in ["checker bug", "scoreboard bug", "testbench bug", "harness bug", "generated checker", "generated tb"]):
        return (
            "sim-generated-checker-failure",
            "Generated checker/testbench failure",
            Verdict.TB_ERROR,
        )
    if "mismatch" in lowered or ("expected" in lowered and "got" in lowered):
        return (
            "sim-explicit-dut-failure",
            "Simulation explicit DUT failure",
            Verdict.DUT_BUG,
        )
    if any(
        token in lowered
        for token in [
            "functional consistency failed",
            "consistency failed",
            "stability failed",
            "failed on state",
            "failed on output",
        ]
    ):
        return (
            "sim-explicit-dut-failure",
            "Simulation explicit DUT failure",
            Verdict.DUT_BUG,
        )
    return (
        "sim-explicit-failure-inconclusive",
        "Simulation explicit failure",
        Verdict.INCONCLUSIVE,
    )


def review_compile_result(result: ExecutionResult) -> tuple[list[Finding], list[Evidence], Verdict | None]:
    evidence = [
        Evidence(
            id="compile-command",
            kind="command",
            title="Compile command",
            content=" ".join(result.command),
            metadata={"exit_code": result.exit_code},
        ),
        Evidence(id="compile-stdout", kind="stdout", title="Compile stdout", content=result.stdout),
        Evidence(id="compile-stderr", kind="stderr", title="Compile stderr", content=result.stderr),
    ]
    if result.exit_code != 0:
        findings: list[Finding] = []
        unknown = UNKNOWN_MODULE_RE.search(result.stderr)
        if unknown:
            findings.append(
                Finding(
                    id="compile-unknown-module",
                    stage="compile",
                    severity=Severity.HIGH,
                    title="Unknown top/testbench module",
                    detail=f"Compiler cannot find module `{unknown.group(1)}`. Top module or TB instantiation may be mismatched.",
                    evidence_refs=["compile-stderr"],
                )
            )
        if MISSING_FILE_RE.search(result.stderr):
            findings.append(
                Finding(
                    id="compile-missing-file",
                    stage="compile",
                    severity=Severity.HIGH,
                    title="Missing source file",
                    detail="Compiler could not find one or more source files.",
                    evidence_refs=["compile-stderr"],
                )
            )
        if INCLUDE_MISSING_RE.search(result.stderr):
            findings.append(
                Finding(
                    id="compile-include-missing",
                    stage="compile",
                    severity=Severity.HIGH,
                    title="Missing include file",
                    detail="Compiler could not resolve one or more include files.",
                    evidence_refs=["compile-stderr"],
                )
            )
        if PORT_MISMATCH_RE.search(result.stderr):
            findings.append(
                Finding(
                    id="compile-port-mismatch",
                    stage="compile",
                    severity=Severity.HIGH,
                    title="Port/interface mismatch",
                    detail="Compiler reported DUT/TB port width or name mismatch.",
                    evidence_refs=["compile-stderr"],
                )
            )
        if SYNTAX_ERROR_RE.search(result.stderr):
            findings.append(
                Finding(
                    id="compile-syntax-error",
                    stage="compile",
                    severity=Severity.HIGH,
                    title="Syntax error",
                    detail="Compiler reported syntax errors in DUT/TB source.",
                    evidence_refs=["compile-stderr"],
                )
            )
        
        # Check if the error is localized to the testbench
        is_tb_error = "tb.sv:" in result.stderr and "dut.sv:" not in result.stderr
        verdict = Verdict.TB_ERROR if is_tb_error else Verdict.COMPILE_ERROR

        findings.append(
            Finding(
                id="compile-failed",
                stage="compile",
                severity=Severity.HIGH,
                title="Compilation failed",
                detail=f"Icarus failed to compile {'testbench' if is_tb_error else 'design'}.",
                evidence_refs=["compile-stderr"],
            )
        )
        return findings, evidence, verdict
    warning_findings: list[Finding] = []
    for idx, warning_line in enumerate(WARNING_RE.findall(result.stderr), start=1):
        normalized = warning_line.strip()
        severity = Severity.MEDIUM if "width" in normalized.lower() or "expects" in normalized.lower() else Severity.LOW
        warning_findings.append(
            Finding(
                id=f"compile-warning-{idx}",
                stage="compile",
                severity=severity,
                title="Compilation warning",
                detail=normalized,
                evidence_refs=["compile-stderr"],
            )
        )
    return warning_findings, evidence, None


def review_run_result(result: ExecutionResult) -> tuple[list[Finding], list[Evidence], Verdict]:
    evidence = [
        Evidence(
            id="run-command",
            kind="command",
            title="Run command",
            content=" ".join(result.command),
            metadata={"exit_code": result.exit_code, "timed_out": result.timed_out},
        ),
        Evidence(id="run-stdout", kind="stdout", title="Run stdout", content=result.stdout),
        Evidence(id="run-stderr", kind="stderr", title="Run stderr", content=result.stderr),
    ]
    if result.timed_out:
        finding = Finding(
            id="sim-timeout",
            stage="simulation",
            severity=Severity.HIGH,
            title="Simulation timeout",
            detail="Simulation timed out before completion; verdict is inconclusive.",
            evidence_refs=["run-stderr"],
        )
        return [finding], evidence, Verdict.INCONCLUSIVE

    stdout_lower = result.stdout.lower()
    stderr_lower = result.stderr.lower()

    failure_messages: list[str] = []
    contract_evidence: list[Evidence] = []
    for line in result.stdout.splitlines():
        match = FAIL_MARKER_RE.search(line)
        if match:
            message = match.group(1).strip()
            failure_messages.append(message)
            metadata = {}
            kind_match = CONTRACT_KIND_RE.search(message)
            signal_match = CONTRACT_SIGNAL_RE.search(message)
            expected_match = EXPECTED_BEHAVIOR_RE.search(message)
            if kind_match:
                metadata["contract_kind"] = kind_match.group(1)
            if signal_match:
                metadata["contract_signal"] = signal_match.group(1)
            if expected_match:
                metadata["expected_behavior"] = expected_match.group(1)
            if metadata:
                contract_evidence.append(
                    Evidence(
                        id=f"run-contract-{len(contract_evidence) + 1}",
                        kind="contract_violation",
                        title="Contract violation",
                        content=line.strip(),
                        metadata=metadata,
                    )
                )
    for line in result.stderr.splitlines():
        match = FAIL_MARKER_RE.search(line)
        if match:
            message = match.group(1).strip()
            failure_messages.append(message)
            metadata = {}
            kind_match = CONTRACT_KIND_RE.search(message)
            signal_match = CONTRACT_SIGNAL_RE.search(message)
            expected_match = EXPECTED_BEHAVIOR_RE.search(message)
            if kind_match:
                metadata["contract_kind"] = kind_match.group(1)
            if signal_match:
                metadata["contract_signal"] = signal_match.group(1)
            if expected_match:
                metadata["expected_behavior"] = expected_match.group(1)
            if metadata:
                contract_evidence.append(
                    Evidence(
                        id=f"run-contract-{len(contract_evidence) + 1}",
                        kind="contract_violation",
                        title="Contract violation",
                        content=line.strip(),
                        metadata=metadata,
                    )
                )
    evidence.extend(contract_evidence)

    explicit_failure_tokens = [
        "tb_fail",
        "$fatal",
        "$error",
        "assertion",
        "assert failed",
        "mismatch",
    ]
    has_explicit_failure = any(token in stdout_lower or token in stderr_lower for token in explicit_failure_tokens)
    has_tb_pass = "tb_pass" in stdout_lower
    has_tb_done = "tb_done" in stdout_lower
    has_tb_func_check_pass = "tb_func_check_pass" in stdout_lower

    if has_explicit_failure:
        detail = failure_messages[0] if failure_messages else "Simulation reported explicit failure markers."
        time_match = TIME_RE.search(result.stdout) or TIME_RE.search(result.stderr)
        time_text = f" time={time_match.group(1)}" if time_match else ""
        finding_id, title, verdict = _classify_explicit_failure(detail, bool(contract_evidence))
        finding = Finding(
            id=finding_id,
            stage="simulation",
            severity=Severity.HIGH,
            title=title,
            detail=f"{detail}{time_text}".strip(),
            evidence_refs=["run-stdout", "run-stderr"],
        )
        return [finding], evidence, verdict

    if has_tb_pass and has_tb_done and has_tb_func_check_pass:
        return [], evidence, Verdict.INCONCLUSIVE

    if has_tb_pass and has_tb_done and not has_tb_func_check_pass:
        finding = Finding(
            id="tb-functional-check-missing",
            stage="simulation",
            severity=Severity.MEDIUM,
            title="Functional checks not proven in testbench",
            detail="TB_PASS/TB_DONE observed but no TB_FUNC_CHECK_PASS marker; functional coverage is insufficient.",
            evidence_refs=["run-stdout"],
        )
        return [finding], evidence, Verdict.INCONCLUSIVE

    finding = Finding(
        id="tb-output-missing",
        stage="simulation",
        severity=Severity.MEDIUM,
        title="Expected TB marker missing",
        detail="No TB_DONE marker found in stdout; possible TB issue.",
        evidence_refs=["run-stdout"],
    )
    return [finding], evidence, Verdict.TB_ERROR
