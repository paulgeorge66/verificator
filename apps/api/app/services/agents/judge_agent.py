from app.domain.agent_contracts import (
    BugLocationRanking,
    BugTypeRanking,
    DesignIntentSpec,
    JudgementReport,
    SimulationEvidence,
)
from app.domain.enums import AgentExecutionStatus, AgentRole, RepairStage, RepairTarget, Verdict
from app.domain.models import AgentContract, Evidence, Finding
from app.services.llm_client import LLMClient


def _head_tail_excerpt(content: str, *, max_chars: int = 1200, head_chars: int = 700) -> str:
    text = content or ""
    if len(text) <= max_chars:
        return text
    tail_chars = max_chars - head_chars
    if tail_chars <= 0:
        return text[:max_chars]
    return f"{text[:head_chars]}\n...[TRUNCATED]...\n{text[-tail_chars:]}"


def _build_evidence_payload(evidence: list[Evidence]) -> list[dict[str, object]]:
    payload: list[dict[str, object]] = []
    for item in evidence:
        metadata = item.metadata if isinstance(item.metadata, dict) else {}
        payload.append(
            {
                "id": item.id,
                "kind": item.kind,
                "title": item.title,
                "metadata": metadata,
                "content_excerpt": _head_tail_excerpt(item.content),
            }
        )
    return payload


def _default_stage_and_target_for_verdict(verdict: Verdict) -> tuple[RepairStage | None, RepairTarget | None]:
    if verdict == Verdict.TB_ERROR:
        return RepairStage.TB_REPAIR, RepairTarget.TB
    if verdict == Verdict.DUT_BUG:
        return RepairStage.FUNCTIONAL_REPAIR, RepairTarget.DUT
    if verdict == Verdict.COMPILE_ERROR:
        return RepairStage.COMPILE_REPAIR, RepairTarget.DUT
    return None, None


def _reviewer_gated_verdict(simulation_evidence: SimulationEvidence) -> tuple[Verdict, RepairStage | None, RepairTarget | None, str | None]:
    tb_execution_ok = simulation_evidence.tb_execution_ok
    tb_spec_coverage_ok = simulation_evidence.tb_spec_coverage_ok
    checker_bug_suspected = simulation_evidence.checker_bug_suspected
    temporal_ambiguity_suspected = simulation_evidence.temporal_ambiguity_suspected
    reset_release_sampling_ambiguity = simulation_evidence.reset_release_sampling_ambiguity

    if not tb_execution_ok:
        return Verdict.TB_ERROR, RepairStage.TB_REPAIR, RepairTarget.TB, "TB did not complete a trustworthy execution."
    if not tb_spec_coverage_ok:
        return Verdict.INCONCLUSIVE, RepairStage.TB_REPAIR, RepairTarget.TB, "TB ran, but it did not complete authoritative spec coverage."
    if reset_release_sampling_ambiguity:
        return Verdict.INCONCLUSIVE, RepairStage.TB_REPAIR, RepairTarget.TB, "Failure looks more like reset-release sampling ambiguity than a trustworthy DUT defect."
    if temporal_ambiguity_suspected:
        return Verdict.INCONCLUSIVE, RepairStage.TB_REPAIR, RepairTarget.TB, "Failure looks temporally ambiguous and should be resolved in TB/checker timing first."
    if checker_bug_suspected:
        return Verdict.TB_ERROR, RepairStage.TB_REPAIR, RepairTarget.TB, "Simulation failure appears more consistent with a checker or harness issue."
    return Verdict.INCONCLUSIVE, None, None, None


def _normalize_next_stage(raw_value: object, resolved_verdict: Verdict) -> RepairStage | None:
    raw = str(raw_value or "").strip().lower()
    if raw in {"", "none", "null"}:
        return _default_stage_and_target_for_verdict(resolved_verdict)[0]
    aliases = {
        "compile_error": RepairStage.COMPILE_REPAIR,
        "tb_error": RepairStage.TB_REPAIR,
        "dut_bug": RepairStage.FUNCTIONAL_REPAIR,
    }
    if raw in aliases:
        return aliases[raw]
    try:
        return RepairStage(raw)
    except ValueError:
        return _default_stage_and_target_for_verdict(resolved_verdict)[0]


def _normalize_patch_target(raw_value: object, resolved_verdict: Verdict) -> RepairTarget | None:
    raw = str(raw_value or "").strip().lower()
    if raw in {"", "none", "null"}:
        return _default_stage_and_target_for_verdict(resolved_verdict)[1]
    aliases = {
        "compile_repair": RepairTarget.DUT,
        "functional_repair": RepairTarget.DUT,
        "dut_bug": RepairTarget.DUT,
        "tb_repair": RepairTarget.TB,
        "tb_error": RepairTarget.TB,
        "style_cleanup": RepairTarget.STYLE,
    }
    if raw in aliases:
        return aliases[raw]
    try:
        return RepairTarget(raw)
    except ValueError:
        return _default_stage_and_target_for_verdict(resolved_verdict)[1]


def build_judge_schema() -> dict[str, object]:
    properties = {
        "verdict": {
            "type": "string",
            "enum": ["compile_error", "tb_error", "dut_bug", "inconclusive"],
        },
        "summary": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "blocking_issues": {"type": "array", "items": {"type": "string"}},
        "next_stage": {
            "type": "string",
            "enum": ["", "compile_repair", "tb_repair", "functional_repair", "style_cleanup", "done", "blocked"],
        },
        "patch_target": {
            "type": "string",
            "enum": ["", "dut", "tb", "style"],
        },
        "repair_scope": {"type": "string"},
    }
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties.keys()),
        "additionalProperties": False,
    }


def _contract_to_evidence_summary(evidence: list[Evidence], simulation_evidence: SimulationEvidence) -> list[dict[str, str]]:
    summary: list[dict[str, str]] = []
    for item in evidence:
        if item.metadata.get("contract_kind"):
            summary.append(
                {
                    "contract_kind": str(item.metadata.get("contract_kind")),
                    "contract_signal": str(item.metadata.get("contract_signal") or ""),
                    "expected_behavior": str(item.metadata.get("expected_behavior") or ""),
                    "evidence_id": item.id,
                }
            )
    for failure in simulation_evidence.failures:
        if failure.contract_kind:
            summary.append(
                {
                    "contract_kind": failure.contract_kind,
                    "contract_signal": failure.contract_signal or failure.signal or "",
                    "expected_behavior": failure.expected_behavior or "",
                    "evidence_id": "simulation_failure",
                }
            )
    deduped: list[dict[str, str]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for item in summary:
        key = (
            item["contract_kind"],
            item["contract_signal"],
            item["expected_behavior"],
            item["evidence_id"],
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _compact_design_intent_summary(design_intent: DesignIntentSpec) -> str:
    lines = [f"spec={design_intent.inferred_spec or 'unknown'}"]
    contracts = design_intent.behavior_contracts or []
    for idx, contract in enumerate(contracts[:3], start=1):
        kind = str(contract.get("kind") or "unknown")
        signal = str(contract.get("signal") or contract.get("trigger_signal") or contract.get("guard_signal") or "").strip()
        expectation = str(contract.get("expectation") or "").strip()
        line = f"{idx}. {kind}"
        if signal:
            line += f" signal={signal}"
        if expectation:
            line += f" expect={expectation}"
        lines.append(line)
    if len(contracts) > 3:
        lines.append(f"... {len(contracts) - 3} more contracts omitted")
    return "\n".join(lines)


def _compact_ranking_summary(title: str, ranking: BugLocationRanking | BugTypeRanking) -> str:
    items = ranking.candidates[:3]
    if not items:
        return f"{title}: none"
    joined = " | ".join(str(item) for item in items)
    return f"{title}: {joined}"


def _compact_simulation_summary(simulation_evidence: SimulationEvidence) -> str:
    lines = [
        f"summary={simulation_evidence.summary}",
        f"tb_execution_ok={simulation_evidence.tb_execution_ok}",
        f"tb_spec_coverage_ok={simulation_evidence.tb_spec_coverage_ok}",
        f"checker_bug_suspected={simulation_evidence.checker_bug_suspected}",
        f"temporal_ambiguity_suspected={simulation_evidence.temporal_ambiguity_suspected}",
        f"reset_release_sampling_ambiguity={simulation_evidence.reset_release_sampling_ambiguity}",
        f"failure_mode={simulation_evidence.failure_mode}",
        f"coverage_gaps={simulation_evidence.coverage_gaps}",
    ]
    for idx, failure in enumerate(simulation_evidence.failures[:3], start=1):
        lines.append(
            f"failure {idx}: kind={failure.kind}, signal={failure.contract_signal or failure.signal or ''}, "
            f"contract={failure.contract_kind or ''}, message={failure.message or ''}"
        )
    return "\n".join(lines)


def judge(findings: list[Finding], run_id: str, verdict: Verdict) -> tuple[JudgementReport, AgentContract]:
    next_stage = None
    patch_target = None
    repair_scope = None
    if verdict == Verdict.TB_ERROR:
        next_stage = RepairStage.TB_REPAIR
        patch_target = RepairTarget.TB
        repair_scope = "functional_checker"
    elif verdict == Verdict.DUT_BUG:
        next_stage = RepairStage.FUNCTIONAL_REPAIR
        patch_target = RepairTarget.DUT
        repair_scope = "rtl_function"
    elif verdict == Verdict.COMPILE_ERROR:
        next_stage = RepairStage.COMPILE_REPAIR
        patch_target = RepairTarget.DUT
        repair_scope = "compile_blocker"
    report = JudgementReport(
        verdict=verdict.value,
        rationale=f"Assigned verdict={verdict.value} based on deterministic evidence.",
        confidence=0.8 if verdict != Verdict.INCONCLUSIVE else 0.55,
        blocking_issues=[],
        next_stage=next_stage,
        patch_target=patch_target,
        repair_scope=repair_scope,
    )
    return report, AgentContract(
        role=AgentRole.JUDGE,
        run_id=run_id,
        input_refs=[f.id for f in findings],
        output_ref="judge/report",
        assumptions=["No formal property proof in MVP chain."],
        confidence=report.confidence,
        blocking_issues=[],
        output_summary=report.rationale,
        status=AgentExecutionStatus.SUCCESS,
    )


def judge_with_llm(
    *,
    findings: list[Finding],
    evidence: list[Evidence],
    design_intent: DesignIntentSpec,
    location_ranking: BugLocationRanking,
    bug_type_ranking: BugTypeRanking,
    simulation_evidence: SimulationEvidence,
    run_id: str,
    default_verdict: Verdict,
    llm_client: LLMClient | None,
) -> tuple[Verdict, JudgementReport, AgentContract]:
    if llm_client is None or not llm_client.enabled:
        report = JudgementReport(
            verdict=Verdict.INCONCLUSIVE.value,
            rationale="Judge unavailable because LLM is disabled.",
            confidence=0.0,
            blocking_issues=["llm_unavailable"],
        )
        contract = AgentContract(
            role=AgentRole.JUDGE,
            run_id=run_id,
            input_refs=[f.id for f in findings] + [e.id for e in evidence],
            output_ref="judge/report",
            assumptions=["Semantic judge disabled."],
            confidence=0.0,
            blocking_issues=["llm_unavailable"],
            output_summary=report.rationale,
            status=AgentExecutionStatus.UNAVAILABLE,
            failure_reason="llm_unavailable",
        )
        return Verdict.INCONCLUSIVE, report, contract

    schema = build_judge_schema()
    contract_summary = _contract_to_evidence_summary(evidence, simulation_evidence)
    gated_verdict, gated_stage, gated_target, gated_reason = _reviewer_gated_verdict(simulation_evidence)
    evidence_payload = _build_evidence_payload(evidence)
    finding_payload = [
        {
            "id": finding.id,
            "stage": finding.stage,
            "severity": finding.severity.value,
            "title": finding.title,
            "detail": finding.detail,
            "evidence_refs": finding.evidence_refs,
        }
        for finding in findings
    ]
    prompt = (
        "You are judge_agent. Decide verdict using evidence+findings.\n"
        "CRITICAL: You must respect simulation_reviewer's TB trust gate.\n"
        "If tb_execution_ok=false, verdict must route to TB repair.\n"
        "If tb_execution_ok=true but tb_spec_coverage_ok=false, return inconclusive and route to TB repair.\n"
        "If temporal_ambiguity_suspected=true or reset_release_sampling_ambiguity=true, return inconclusive and route to TB repair.\n"
        "Only when tb_execution_ok=true and tb_spec_coverage_ok=true may you assign dut_bug.\n"
        "Interpret early-cycle mismatches carefully: if reset checks passed while reset was asserted and the first mismatch appears only on the first checked post-reset cycle, prefer TB/checker timing misalignment over a DUT reset defect unless the spec explicitly requires a post-reset hold cycle.\n"
        "Never fabricate certainty where no evidence exists, and do not bypass the TB trust gate.\n"
        "Do not drop high-signal details from findings/evidence when forming your rationale.\n"
        "Always return all schema fields. Use empty string for next_stage/patch_target/repair_scope when not applicable.\n"
        f"Default verdict from deterministic checks: {default_verdict.value}\n"
        f"TB gate input: {dict(tb_execution_ok=simulation_evidence.tb_execution_ok, tb_spec_coverage_ok=simulation_evidence.tb_spec_coverage_ok, checker_bug_suspected=simulation_evidence.checker_bug_suspected, failure_mode=simulation_evidence.failure_mode, coverage_gaps=simulation_evidence.coverage_gaps)}\n"
        f"Design intent summary:\n{_compact_design_intent_summary(design_intent)}\n"
        f"Contract-to-evidence summary: {contract_summary}\n"
        f"{_compact_ranking_summary('Bug locations', location_ranking)}\n"
        f"{_compact_ranking_summary('Bug types', bug_type_ranking)}\n"
        f"Simulation evidence summary:\n{_compact_simulation_summary(simulation_evidence)}\n"
        f"Findings: {finding_payload}\n"
        f"Evidence payload: {evidence_payload}"
    )
    if hasattr(llm_client, "generate_structured_with_policy"):
        data, attempts = llm_client.generate_structured_with_policy(
            system_prompt="Return strict JSON only.",
            user_prompt=prompt,
            schema_name="judge_output",
            schema=schema,
            agent_name="judge_agent",
        )
    else:
        data = llm_client.generate_structured(
            system_prompt="Return strict JSON only.",
            user_prompt=prompt,
            schema_name="judge_output",
            schema=schema,
            agent_name="judge_agent",
        )
        attempts = []
    if not data:
        failure_reason = next(
            (attempt.get("failure_reason") for attempt in reversed(attempts) if attempt.get("failure_reason")),
            "structured_output_unavailable",
        )
        report = JudgementReport(
            verdict=Verdict.INCONCLUSIVE.value,
            rationale="Judge unavailable after retries/escalation.",
            confidence=0.0,
            blocking_issues=["structured_output_unavailable"],
        )
        contract = AgentContract(
            role=AgentRole.JUDGE,
            run_id=run_id,
            input_refs=[f.id for f in findings] + [e.id for e in evidence],
            output_ref="judge/report",
            assumptions=["Semantic judge unavailable after retries/escalation."],
            confidence=0.0,
            blocking_issues=["structured_output_unavailable"],
            output_summary=report.rationale,
            status=AgentExecutionStatus.UNAVAILABLE,
            model_attempts=attempts,
            failure_reason=str(failure_reason),
        )
        return Verdict.INCONCLUSIVE, report, contract

    verdict_str = str(data.get("verdict", default_verdict.value))
    try:
        resolved_verdict = Verdict(verdict_str)
    except ValueError:
        resolved_verdict = default_verdict

    confidence = data.get("confidence", 0.55)
    if not isinstance(confidence, (int, float)):
        confidence = 0.55
    confidence = max(0.0, min(1.0, float(confidence)))

    next_stage_raw = data.get("next_stage", "")
    patch_target_raw = data.get("patch_target", "")
    repair_scope_raw = str(data.get("repair_scope", "")).strip()
    next_stage_value = _normalize_next_stage(next_stage_raw, resolved_verdict)
    patch_target_value = _normalize_patch_target(patch_target_raw, resolved_verdict)
    repair_scope_value = None if repair_scope_raw.lower() in {"", "none", "null"} else repair_scope_raw

    if gated_reason is not None:
        resolved_verdict = gated_verdict
        next_stage_value = gated_stage
        patch_target_value = gated_target
        if not repair_scope_value:
            repair_scope_value = "functional_checker" if gated_target == RepairTarget.TB else None

    report = JudgementReport(
        verdict=resolved_verdict.value,
        rationale=(
            str(data.get("summary", f"Assigned verdict={resolved_verdict.value}")) + f" Reviewer gate: {gated_reason}"
            if gated_reason is not None
            else str(data.get("summary", f"Assigned verdict={resolved_verdict.value}"))
        ),
        confidence=confidence,
        blocking_issues=[str(x) for x in data.get("blocking_issues", [])],
        next_stage=next_stage_value,
        patch_target=patch_target_value,
        repair_scope=repair_scope_value,
    )
    contract = AgentContract(
        role=AgentRole.JUDGE,
        run_id=run_id,
        input_refs=[f.id for f in findings] + [e.id for e in evidence],
        output_ref="judge/report",
        assumptions=["LLM arbitration over deterministic baseline."],
        confidence=report.confidence,
        blocking_issues=report.blocking_issues,
        output_summary=report.rationale,
        status=AgentExecutionStatus.SUCCESS if resolved_verdict != Verdict.INCONCLUSIVE else AgentExecutionStatus.INSUFFICIENT_EVIDENCE,
        model_attempts=attempts,
    )
    return resolved_verdict, report, contract
