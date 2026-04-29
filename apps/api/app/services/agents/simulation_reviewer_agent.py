from app.domain.agent_contracts import SimulationEvidence, SimulationFailure
from app.domain.enums import AgentRole
from app.domain.models import AgentContract, Evidence
from app.services.llm_client import LLMClient


def _head_tail_excerpt(content: str, *, max_chars: int = 900, head_chars: int = 520) -> str:
    text = content or ""
    if len(text) <= max_chars:
        return text
    tail_chars = max_chars - head_chars
    if tail_chars <= 0:
        return text[:max_chars]
    return f"{text[:head_chars]}\n...[TRUNCATED]...\n{text[-tail_chars:]}"


def _derive_tb_quality(
    evidence: list[Evidence],
    pass_fail_markers: list[str],
    failures: list[SimulationFailure],
) -> tuple[bool, bool, bool, bool, bool, bool, str | None, list[str]]:
    markers = set(pass_fail_markers)
    has_tb_done = "TB_DONE" in markers
    has_tb_pass = "TB_PASS" in markers
    has_tb_fail = "TB_FAIL" in markers
    has_tb_func_check_pass = "TB_FUNC_CHECK_PASS" in markers
    has_tb_func_check_skipped = "TB_FUNC_CHECK_SKIPPED" in markers
    has_tb_start = any(marker.startswith("TB_START") for marker in markers)
    has_stderr = any(item.kind == "stderr" and item.content.strip() for item in evidence)
    has_contract_violation = any(item.kind == "contract_violation" for item in evidence)
    checker_bug_suspected = any(
        failure.kind == "tb_fail"
        and any(
            token in failure.message.lower()
            for token in [
                "checker bug",
                "scoreboard bug",
                "testbench bug",
                "harness bug",
                "generated checker",
                "generated tb",
                "protocol activity not observed",
            ]
        )
        for failure in failures
    )
    temporal_ambiguity_suspected = any(
        failure.kind == "tb_fail"
        and any(
            token in failure.message.lower()
            for token in [
                "index 0",
                "first check",
                "first cycle",
                "first clock",
                "first sample",
                "sampling point",
                "sampled too early",
                "reset release",
                "post-reset",
            ]
        )
        for failure in failures
    )
    reset_release_sampling_ambiguity = any(
        failure.kind == "tb_fail"
        and (
            ("index 0" in failure.message.lower() and "expected" in failure.message.lower() and "got" in failure.message.lower())
            or ("reset release" in failure.message.lower())
            or ("post-reset" in failure.message.lower())
        )
        for failure in failures
    )
    coverage_gaps: list[str] = []
    if has_tb_func_check_skipped:
        coverage_gaps.append("tb_reported_functional_checks_skipped")
    if has_tb_pass and has_tb_done and not has_tb_func_check_pass:
        coverage_gaps.append("tb_passed_without_functional_spec_checks")
    if not has_contract_violation and has_tb_pass and has_tb_done and not has_tb_func_check_pass:
        coverage_gaps.append("no_spec_contract_evidence")
    if temporal_ambiguity_suspected:
        coverage_gaps.append("temporal_sampling_ambiguity")
    if reset_release_sampling_ambiguity:
        coverage_gaps.append("reset_release_sampling_ambiguity")

    tb_execution_ok = (has_tb_done or has_tb_fail or has_tb_pass or bool(failures)) and not has_stderr
    checker_executed_signal = has_tb_func_check_pass or has_contract_violation or (has_tb_fail and has_tb_start)
    tb_spec_coverage_ok = tb_execution_ok and checker_executed_signal and not has_tb_func_check_skipped
    dut_failure_evidence_trusted = (
        tb_execution_ok
        and tb_spec_coverage_ok
        and has_tb_fail
        and not checker_bug_suspected
        and not temporal_ambiguity_suspected
        and not reset_release_sampling_ambiguity
    )

    failure_mode: str | None = None
    if not tb_execution_ok:
        failure_mode = "tb_execution_issue"
    elif checker_bug_suspected:
        failure_mode = "checker_failure"
    elif reset_release_sampling_ambiguity:
        failure_mode = "reset_release_sampling_ambiguity"
    elif temporal_ambiguity_suspected:
        failure_mode = "temporal_sampling_ambiguity"
    elif has_tb_pass and has_tb_done and not tb_spec_coverage_ok:
        failure_mode = "missing_spec_coverage"
    elif has_contract_violation and dut_failure_evidence_trusted:
        failure_mode = "trusted_dut_failure"
    elif has_tb_fail:
        failure_mode = "explicit_failure_untrusted"

    return (
        tb_execution_ok,
        tb_spec_coverage_ok,
        checker_bug_suspected,
        temporal_ambiguity_suspected,
        reset_release_sampling_ambiguity,
        dut_failure_evidence_trusted,
        failure_mode,
        coverage_gaps,
    )


def summarize_simulation(
    evidence: list[Evidence], run_id: str, llm_client: LLMClient | None = None
) -> tuple[SimulationEvidence, AgentContract]:
    has_error = any(e.kind == "stderr" and e.content.strip() for e in evidence)
    summary = "Summarized deterministic simulation outputs into structured evidence."
    confidence = 0.75 if not has_error else 0.58
    pass_fail_markers: list[str] = []
    failures: list[SimulationFailure] = []
    for item in evidence:
        content_lower = item.content.lower()
        marker_lines = [line.strip().upper() for line in item.content.splitlines() if line.strip()]
        for marker_line in marker_lines:
            if marker_line.startswith("TB_FUNC_CHECK_PASS"):
                pass_fail_markers.append("TB_FUNC_CHECK_PASS")
            elif marker_line.startswith("TB_FUNC_CHECK_SKIPPED"):
                pass_fail_markers.append("TB_FUNC_CHECK_SKIPPED")
            elif marker_line.startswith("TB_PASS"):
                pass_fail_markers.append("TB_PASS")
            elif marker_line.startswith("TB_FAIL"):
                pass_fail_markers.append("TB_FAIL")
            elif marker_line.startswith("TB_DONE"):
                pass_fail_markers.append("TB_DONE")
            elif marker_line.startswith("TB_START"):
                pass_fail_markers.append("TB_START")
        if item.kind == "contract_violation":
            failures.append(
                SimulationFailure(
                    kind="contract_violation",
                    signal=str(item.metadata.get("contract_signal")) if item.metadata.get("contract_signal") else None,
                    message=item.content[:240],
                    contract_kind=str(item.metadata.get("contract_kind")) if item.metadata.get("contract_kind") else None,
                    contract_signal=str(item.metadata.get("contract_signal")) if item.metadata.get("contract_signal") else None,
                    expected_behavior=str(item.metadata.get("expected_behavior")) if item.metadata.get("expected_behavior") else None,
                )
            )
        if "tb_fail" in content_lower:
            failures.append(
                SimulationFailure(
                    kind="tb_fail",
                    message=item.content.strip(),
                    contract_kind=str(item.metadata.get("contract_kind")) if item.metadata.get("contract_kind") else "unspecified",
                )
            )

    contract_failures = [failure for failure in failures if failure.contract_kind]
    failures.sort(
        key=lambda failure: (
            0 if failure.kind == "contract_violation" and failure.contract_kind else 1,
            0 if failure.contract_kind and failure.contract_kind != "unspecified" else 1,
        )
    )
    if contract_failures:
        summary = "Contract violations: " + ", ".join(
            f"{failure.contract_kind}({failure.contract_signal or failure.signal or 'unknown'})"
            for failure in contract_failures
        )

    (
        tb_execution_ok,
        tb_spec_coverage_ok,
        checker_bug_suspected,
        temporal_ambiguity_suspected,
        reset_release_sampling_ambiguity,
        dut_failure_evidence_trusted,
        failure_mode,
        coverage_gaps,
    ) = _derive_tb_quality(evidence, sorted(set(pass_fail_markers)), failures)

    if llm_client and llm_client.enabled:
        schema = {
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "required": ["summary", "confidence"],
            "additionalProperties": False,
        }
        evidence_payload = [
            {
                "id": e.id,
                "kind": e.kind,
                "title": e.title,
                "metadata": e.metadata if isinstance(e.metadata, dict) else {},
                "content_excerpt": _head_tail_excerpt(e.content),
            }
            for e in evidence
        ]
        prompt = (
            "You are simulation_reviewer_agent.\n"
            "Summarize key failures/signals from evidence. Keep it concise and objective.\n"
            "Do not omit critical pass/fail markers, checker faults, or contract violations.\n"
            "When evidence includes reset activity and an early mismatch, explicitly say whether the mismatch happened while reset was asserted or only after reset release.\n"
            "If reset checks appear to pass but the first mismatch happens on the first checked post-reset cycle, describe that as a likely checker/sampling alignment issue rather than a proven DUT reset failure.\n"
            "Prefer preserving timing nuance like 'cycle 0 after reset release', 'first sample', or 'first checked edge' when those details appear in stdout.\n"
            f"Evidence:\n{evidence_payload}"
        )
        data = llm_client.generate_structured(
            system_prompt="Return strict JSON only.",
            user_prompt=prompt,
            schema_name="simulation_reviewer_output",
            schema=schema,
            agent_name="simulation_reviewer_agent",
        )
        if data:
            summary = data.get("summary", summary)
            value = data.get("confidence")
            if isinstance(value, (int, float)):
                confidence = max(0.0, min(1.0, float(value)))

    simulation = SimulationEvidence(
        pass_fail_markers=sorted(set(pass_fail_markers)),
        failures=failures,
        tb_execution_ok=tb_execution_ok,
        tb_spec_coverage_ok=tb_spec_coverage_ok,
        checker_bug_suspected=checker_bug_suspected,
        temporal_ambiguity_suspected=temporal_ambiguity_suspected,
        reset_release_sampling_ambiguity=reset_release_sampling_ambiguity,
        dut_failure_evidence_trusted=dut_failure_evidence_trusted,
        failure_mode=failure_mode,
        coverage_gaps=coverage_gaps,
        summary=str(summary) + (f" (Raw: {failures[0].message[:100]})" if failures else ""),
        confidence=confidence,
    )

    return simulation, AgentContract(
        role=AgentRole.SIMULATION_REVIEWER,
        run_id=run_id,
        input_refs=[e.id for e in evidence],
        output_ref="simulation_reviewer/evidence",
        assumptions=[],
        confidence=simulation.confidence,
        blocking_issues=[],
        output_summary=simulation.summary,
    )
