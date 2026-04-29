from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re

from app.core.config import settings
from app.domain.agent_contracts import (
    BugLocationRanking,
    BugTypeRanking,
    DesignIntentSpec,
    FixProposal,
    JudgementReport,
    SimulationEvidence,
    StaticAnalysisReport,
    TestbenchDraft,
)
from app.domain.enums import (
    AgentExecutionStatus,
    AgentRole,
    ExecutionStatus,
    FunctionalStatus,
    OverallLabel,
    QualityLevel,
    RepairTarget,
    RootCause,
    SimulatorKind,
    Verdict,
)
from app.domain.models import (
    AgentRetryTrace,
    AgentContract,
    AnalysisRequest,
    AnalysisResult,
    CompileResultSummary,
    Evidence,
    Finding,
    PatchPreview,
    RetryRecord,
    Severity,
    SimulationResultSummary,
)
from app.services.agents.analyst_agent import analyze_semantic_context
from app.services.agents.coordinator_agent import start_contract
from app.services.agents.critic_agent import review_patch_with_llm
from app.services.agents.fix_agent import propose_patch, propose_patch_with_llm
from app.services.agents.judge_agent import judge_with_llm
from app.services.agents.simulation_reviewer_agent import summarize_simulation
from app.services.agents.tb_coder_agent import build_minimal_testbench
from app.services.parsing.static_rules import run_basic_rules
from app.services.llm_client import LLMClient
from app.services.parsing.port_extractor import extract_module_name, extract_module_names, extract_ports
from app.services.review.grading import compute_grade
from app.services.review.reviewer import review_compile_result, review_run_result
from app.services.review.verification_scope_service import verification_outcome_from_result
from app.services.review.vcd_parser import parse_vcd_summary
from app.services.simulator_router import get_simulator
from app.services.simulators.base import SimulationArtifacts
from app.services.workspace_manager import RunWorkspace, WorkspaceManager
from app.storage.session_store import SessionStore


from app.services.agents.base_workflow import BaseWorkflow


class AnalysisRuntime(BaseWorkflow):
    def __init__(self) -> None:
        super().__init__()
        self.store = SessionStore(settings.run_db_path)

    def _append_handoff(
        self,
        ws: RunWorkspace,
        handoffs: list,
        contract,
        output_payload: object,
        upstream_refs: list[str] | None = None,
    ) -> None:
        if not contract.run_id:
            contract.run_id = ws.run_id
        base_output_ref = contract.output_ref or f"{contract.role.value}/output"
        contract.output_ref = self._ensure_unique_output_ref(handoffs, base_output_ref)
        refs = list(contract.input_refs or [])
        if upstream_refs:
            refs.extend(upstream_refs)
        elif handoffs:
            prev = handoffs[-1].output_ref
            if prev:
                refs.append(prev)
        contract.input_refs = self._dedupe(refs)
        handoffs.append(contract)
        self._record_handoff(ws, len(handoffs), contract, output_payload)

    @staticmethod
    def _candidate_specific_evidence_refs(candidates: list[str], findings: list[Finding]) -> dict[str, list[str]]:
        stopwords = {"line", "likely", "possible", "issue", "state", "signal", "output", "input", "bug", "no", "high", "confidence"}
        union_refs = sorted({ref for finding in findings for ref in finding.evidence_refs})
        mapping: dict[str, list[str]] = {}
        for candidate in candidates:
            tokens = {token for token in re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", candidate.lower()) if token not in stopwords}
            matched_refs: list[str] = []
            for finding in findings:
                haystack = f"{finding.title} {finding.detail}".lower()
                if tokens and any(token in haystack for token in tokens):
                    matched_refs.extend(finding.evidence_refs)
            mapping[candidate] = AnalysisRuntime._dedupe(matched_refs) if matched_refs else union_refs
        return mapping

    @staticmethod
    def _collect_semantic_availability(handoffs: list[AgentContract]) -> tuple[dict[str, bool], list[AgentRetryTrace]]:
        semantic_roles = {
            AgentRole.ANALYST.value,
            AgentRole.JUDGE.value,
            AgentRole.FIX.value,
            AgentRole.CRITIC.value,
        }
        latest: dict[str, AgentContract] = {}
        for handoff in handoffs:
            role = handoff.role.value
            if role in semantic_roles:
                latest[role] = handoff
        availability = {
            role: contract.status != AgentExecutionStatus.UNAVAILABLE
            for role, contract in latest.items()
        }
        traces = [
            AgentRetryTrace(
                agent_name=role,
                status=contract.status,
                model_attempts=contract.model_attempts,
                failure_reason=contract.failure_reason,
            )
            for role, contract in latest.items()
        ]
        return availability, traces

    @staticmethod
    def _semantic_service_state(
        *,
        llm_enabled: bool,
        agent_retry_trace: list[AgentRetryTrace],
    ) -> tuple[str, list[str]]:
        if not llm_enabled:
            return "disabled", ["Semantic services are disabled or no API key is configured."]

        service_failures = {
            "budget_exhausted",
            "auth_error",
            "timeout",
            "provider_error",
            "schema_incompatible",
            "structured_output_unavailable",
        }
        issues: list[str] = []
        for trace in agent_retry_trace:
            if trace.status != AgentExecutionStatus.UNAVAILABLE:
                continue
            if not trace.failure_reason:
                continue
            if trace.failure_reason not in service_failures:
                continue
            issues.append(f"{trace.agent_name}: {trace.failure_reason}")
        if issues:
            return "degraded", issues
        return "ready", []

    @staticmethod
    def _tb_trust_flags(simulation_evidence: SimulationEvidence) -> tuple[bool, bool, bool]:
        return (
            simulation_evidence.tb_execution_ok,
            simulation_evidence.tb_spec_coverage_ok,
            simulation_evidence.checker_bug_suspected,
        )

    @staticmethod
    def _verification_scope_notes(
        *,
        intent_contract: AgentContract,
        judge_contract: AgentContract | None,
        semantic_service_status: str,
        semantic_service_issues: list[str],
        top_module_ambiguity: bool,
        simulation_result_summary: SimulationResultSummary,
        findings: list[Finding],
    ) -> list[str]:
        notes: list[str] = []
        if semantic_service_status == "disabled":
            notes.append("Semantic services are disabled; verification used deterministic infrastructure only.")
        elif semantic_service_status == "degraded" and semantic_service_issues:
            notes.append("Semantic services were degraded: " + "; ".join(semantic_service_issues[:3]))
        if intent_contract.status != AgentExecutionStatus.SUCCESS:
            notes.append("Semantic design-intent inference was unavailable or incomplete; verification may have used reduced checker guidance.")
        if judge_contract is not None and judge_contract.status == AgentExecutionStatus.UNAVAILABLE:
            notes.append("Semantic judge was unavailable; verdict relied on deterministic evidence only.")
        if "TB_FUNC_CHECK_SKIPPED" in simulation_result_summary.pass_fail_markers or any(
            finding.id == "tb-functional-check-missing" for finding in findings
        ):
            notes.append("No authoritative functional checker was established for this run.")
        if top_module_ambiguity:
            notes.append("Multiple modules were detected without an explicit top_module; this run is not authoritative.")
        return notes

    @staticmethod
    def _authority_summary(*, overall_label: OverallLabel, verification_authority: str) -> str | None:
        if verification_authority == "authoritative":
            return None
        if overall_label == OverallLabel.PASS_CLEAN:
            if verification_authority == "smoke_only":
                return "Executed checks passed, but verification remained smoke-only; this is not a full clean sign-off."
            return "Executed checks passed, but verification authority was reduced; treat this result as provisional."
        if overall_label == OverallLabel.PASS_WITH_NITS:
            if verification_authority == "smoke_only":
                return "Executed checks passed with minor nits, but verification remained smoke-only; this is not a full clean sign-off."
            return "Executed checks passed with minor nits, but verification authority was reduced; treat this result as provisional."
        if overall_label == OverallLabel.PASS_WITH_RISK and verification_authority == "smoke_only":
            return "Executed checks passed with risk signals, but verification remained smoke-only; manual review is required."
        return None

    @staticmethod
    def _verification_authority(
        *,
        top_module_ambiguity: bool,
        semantic_service_status: str,
        intent_contract: AgentContract,
        judge_contract: AgentContract | None,
        simulation_result_summary: SimulationResultSummary,
        findings: list[Finding],
    ) -> str:
        has_authoritative_checker_gap = (
            "TB_FUNC_CHECK_SKIPPED" in simulation_result_summary.pass_fail_markers
            or any(finding.id == "tb-functional-check-missing" for finding in findings)
        )
        if top_module_ambiguity or has_authoritative_checker_gap:
            return "smoke_only"
        if (
            semantic_service_status != "ready"
            or intent_contract.status != AgentExecutionStatus.SUCCESS
            or (judge_contract is not None and judge_contract.status == AgentExecutionStatus.UNAVAILABLE)
        ):
            return "reduced"
        return "authoritative"

    def _top_module_ambiguity_result(
        self,
        *,
        ws: RunWorkspace,
        request: AnalysisRequest,
        handoffs: list[AgentContract],
        findings: list[Finding],
        timeline: list[str],
        module_names: list[str],
    ) -> AnalysisResult:
        semantic_service_status = "ready" if self.llm_client.enabled else "disabled"
        semantic_service_issues = (
            ["Semantic services are disabled or no API key is configured."]
            if semantic_service_status == "disabled"
            else []
        )
        summary = (
            "Multiple modules were detected and no top_module was specified. "
            "Verification stopped before checker synthesis; select the intended top_module first."
        )
        result = AnalysisResult(
            run_id=ws.run_id,
            created_at=datetime.now(timezone.utc),
            status="completed",
            verdict=Verdict.INCONCLUSIVE,
            simulator_used=request.simulator,
            summary=summary,
            guardrail_reason="Multiple modules were detected without an explicit top_module; analysis preview may target the wrong design.",
            execution_status=ExecutionStatus.SIM_FAILED,
            functional_status=FunctionalStatus.UNKNOWN,
            quality_level=QualityLevel.MAJOR_RISK,
            root_cause=RootCause.INCONCLUSIVE,
            overall_label=OverallLabel.INCONCLUSIVE,
            verification_outcome="inconclusive",
            user_spec=request.user_context,
            agent_understanding="Top module selection is required before semantic analysis can be authoritative.",
            inferred_spec={
                "inferred_spec": "unknown",
                "spec_source": "merged" if request.user_context else "inferred",
                "behavior_hypotheses": [],
                "behavior_contracts": [],
                "assumptions": ["top_module_ambiguity"],
                "confidence": 0.0,
            },
            spec_source="merged" if request.user_context else "inferred",
            behavior_hypotheses=[],
            design_intent="unknown",
            testbench_source=None,
            compile_result=CompileResultSummary(),
            simulation_result=SimulationResultSummary(),
            retries=[],
            location_candidates=[],
            type_candidates=[],
            findings=findings,
            evidence=[
                Evidence(
                    id="top-module-ambiguity",
                    kind="analysis_guardrail",
                    title="Top module is ambiguous",
                    content="Detected modules: " + ", ".join(module_names),
                    metadata={"module_count": len(module_names)},
                )
            ],
            patch_preview=PatchPreview(available=False, original_source=request.source_code, proposed_source=request.source_code),
            agent_handoffs=handoffs,
            semantic_agents_available={},
            agent_retry_trace=[],
            semantic_service_status=semantic_service_status,
            semantic_service_issues=semantic_service_issues,
            verification_authority="smoke_only",
            verification_scope_notes=[
                "Multiple modules were detected without an explicit top_module; this run was stopped before best-effort checker generation.",
                "Select the intended top_module to get an authoritative analysis result.",
            ],
            repair_mechanism_summary=None,
            auto_fix_skipped_reason="Auto-fix skipped because top module selection is ambiguous.",
            timeline=timeline + ["top_module: ambiguity_blocked"],
        )
        self.store.save_run(result)
        return result

    def _llm_required_block_result(
        self,
        *,
        ws: RunWorkspace,
        request: AnalysisRequest,
        handoffs: list[AgentContract],
        timeline: list[str],
        reason: str,
    ) -> AnalysisResult:
        summary = "LLM service is required for multi-agent flow and is currently unavailable; analysis was blocked."
        result = AnalysisResult(
            run_id=ws.run_id,
            created_at=datetime.now(timezone.utc),
            status="completed",
            verdict=Verdict.INCONCLUSIVE,
            simulator_used=request.simulator,
            summary=summary,
            guardrail_reason=reason,
            execution_status=ExecutionStatus.SIM_FAILED,
            functional_status=FunctionalStatus.UNKNOWN,
            quality_level=QualityLevel.MAJOR_RISK,
            root_cause=RootCause.INCONCLUSIVE,
            overall_label=OverallLabel.INCONCLUSIVE,
            verification_outcome="inconclusive",
            user_spec=request.user_context,
            agent_understanding="LLM unavailable; semantic pipeline blocked before analysis.",
            inferred_spec={},
            spec_source="merged" if request.user_context else "inferred",
            behavior_hypotheses=[],
            design_intent=None,
            testbench_source=None,
            compile_result=CompileResultSummary(),
            simulation_result=SimulationResultSummary(),
            retries=[],
            location_candidates=[],
            type_candidates=[],
            findings=[],
            evidence=[
                Evidence(
                    id="llm-unavailable",
                    kind="analysis_guardrail",
                    title="LLM required",
                    content=reason,
                    metadata={},
                )
            ],
            patch_preview=PatchPreview(available=False, original_source=request.source_code, proposed_source=request.source_code),
            agent_handoffs=handoffs,
            semantic_agents_available={},
            agent_retry_trace=[],
            semantic_service_status="disabled",
            semantic_service_issues=[reason],
            verification_authority="smoke_only",
            verification_scope_notes=[reason],
            repair_mechanism_summary=None,
            auto_fix_skipped_reason=reason,
            timeline=timeline + ["guardrail: llm_required_blocked"],
        )
        self.store.save_run(result)
        return result

    @staticmethod
    def _proposal_fingerprint(patch: PatchPreview) -> str | None:
        if not patch.available:
            return None
        basis = patch.unified_diff or patch.proposed_source or ""
        basis = "\n".join(
            line.strip()
            for line in basis.splitlines()
            if line and not line.startswith("+++") and not line.startswith("---")
        )
        if not basis:
            return None
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _failure_signature_from_context(
        *,
        findings: list[Finding],
        simulation_evidence: SimulationEvidence,
    ) -> str | None:
        for failure in simulation_evidence.failures:
            pieces = [
                failure.contract_kind or failure.kind,
                failure.contract_signal or failure.signal,
                failure.expected_behavior,
            ]
            normalized = "|".join(part for part in pieces if part)
            if normalized:
                marker_part = ",".join(sorted(simulation_evidence.pass_fail_markers[:4]))
                finding_part = ",".join(sorted({finding.id for finding in findings if finding.stage == "simulation"}))
                return "|".join(part for part in [normalized, marker_part, finding_part] if part)
        simulation_finding = next((finding for finding in findings if finding.stage == "simulation"), None)
        if simulation_finding is None:
            return None
        marker_part = ",".join(sorted(simulation_evidence.pass_fail_markers[:4]))
        finding_part = ",".join(sorted({finding.id for finding in findings if finding.stage == "simulation"}))
        return "|".join(part for part in [simulation_finding.id, marker_part, finding_part] if part)

    def _run_fix_loop(
        self,
        *,
        ws: RunWorkspace,
        handoffs: list,
        timeline: list[str],
        retries: list[RetryRecord],
        source_code: str,
        verdict: Verdict,
        findings_text: str,
        design_intent: DesignIntentSpec,
        location_ranking: BugLocationRanking,
        bug_type_ranking: BugTypeRanking,
        simulation_evidence: SimulationEvidence,
        initial_upstream_refs: list[str],
        findings: list[Finding],
        max_attempts: int = 1,
    ):
        attempt = 1
        prompt_findings = findings_text
        upstream_refs = initial_upstream_refs
        failure_signature = self._failure_signature_from_context(findings=findings, simulation_evidence=simulation_evidence)
        seen_strategies: set[tuple[str | None, str | None]] = set()
        seen_mechanisms: set[tuple[str | None, str | None]] = set()

        while True:
            patch, fix_report, fix_contract = propose_patch_with_llm(
                source_code=source_code,
                run_id=ws.run_id,
                verdict=verdict,
                llm_client=self.llm_client,
                findings_text=prompt_findings,
                design_intent=design_intent,
                location_ranking=location_ranking,
                bug_type_ranking=bug_type_ranking,
                simulation_evidence=simulation_evidence,
                findings=findings,
            )
            self._append_handoff(ws, handoffs, fix_contract, fix_report, upstream_refs=upstream_refs)
            if attempt == 1:
                timeline.append("fix: complete")
            else:
                timeline.append(f"fix: retry_attempt_{attempt}")

            if patch.available:
                proposal_fingerprint = self._proposal_fingerprint(patch)
                mechanism_tag = None
                if isinstance(patch.repair_mechanism_summary, dict):
                    mechanism_tag = str(patch.repair_mechanism_summary.get("mechanism_key") or "").strip() or None
                strategy_key = (failure_signature, proposal_fingerprint)
                mechanism_key = (failure_signature, mechanism_tag)
                if proposal_fingerprint is not None and strategy_key in seen_strategies:
                    timeline.append("fix: repeated_failed_strategy")
                    patch = patch.model_copy(
                        update={
                            "available": False,
                            "summary": "Fix loop repeated the same patch strategy for the same failure signature; automatic retries stopped.",
                            "status": None,
                        }
                    )
                    return patch, fix_report, fix_contract
                if proposal_fingerprint is None and mechanism_tag is not None and mechanism_key in seen_mechanisms:
                    timeline.append("fix: repeated_failed_mechanism")
                    patch = patch.model_copy(
                        update={
                            "available": False,
                            "summary": "Fix loop repeated the same repair mechanism for the same failure signature; automatic retries stopped.",
                            "status": None,
                        }
                    )
                    return patch, fix_report, fix_contract

                critic_contract = review_patch_with_llm(patch=patch, run_id=ws.run_id, llm_client=self.llm_client)
                self._append_handoff(
                    ws, handoffs, critic_contract, {"patch_available": patch.available}, upstream_refs=["fix/proposal"]
                )
                if attempt == 1:
                    timeline.append("critic: complete")
                else:
                    timeline.append("critic: retry_reviewed")

                if (
                    critic_contract.status != AgentExecutionStatus.SUCCESS
                    or critic_contract.blocking_issues
                ) and attempt < max_attempts:
                    timeline.append("critic: retry_requested")
                    retries.append(
                        RetryRecord(
                            attempt=len(retries) + 1,
                            reason="critic_reject",
                            tb_regenerated=False,
                            verdict_after_attempt=verdict,
                        )
                    )
                    if proposal_fingerprint is not None:
                        seen_strategies.add(strategy_key)
                    if proposal_fingerprint is None and mechanism_tag is not None:
                        seen_mechanisms.add(mechanism_key)
                    attempt += 1
                    upstream_refs = ["critic/review"]
                    prompt_findings = (
                        f"{findings_text} | critic_blocking: {'; '.join(critic_contract.blocking_issues)}"
                        f" | previous_fix_summary: {fix_report.summary}"
                    )
                    continue
                return patch, fix_report, fix_contract

            if (
                attempt < max_attempts
                and verdict in {Verdict.DUT_BUG, Verdict.TB_ERROR, Verdict.COMPILE_ERROR}
                and fix_contract.status == AgentExecutionStatus.SUCCESS
            ):
                timeline.append("fix: retry_requested_no_patch")
                retries.append(
                    RetryRecord(
                        attempt=len(retries) + 1,
                        reason="fix_no_patch",
                        tb_regenerated=False,
                        verdict_after_attempt=verdict,
                    )
                )
                attempt += 1
                upstream_refs = ["fix/proposal"]
                prompt_findings = (
                    f"{findings_text} | previous_fix_failure: {fix_report.summary}"
                    f" | safety_notes: {'; '.join(fix_report.safety_notes)}"
                )
                continue

            critic_contract = review_patch_with_llm(patch=patch, run_id=ws.run_id, llm_client=self.llm_client)
            self._append_handoff(
                ws, handoffs, critic_contract, {"patch_available": patch.available}, upstream_refs=["fix/proposal"]
            )
            timeline.append("critic: complete")
            return patch, fix_report, fix_contract

    def execute(
        self,
        request: AnalysisRequest,
        task_id: str | None = None,
        skip_semantic_analysis: bool = False
    ) -> AnalysisResult:
        ws = self.manager.create(
            source_code=request.source_code,
            top_module=request.top_module,
            include_dirs=request.include_dirs,
            extra_files=request.extra_files,
        )
        def update_task(progress: int, stage: str, summary: str):
            if task_id:
                from app.storage.task_store import TaskStore
                TaskStore(settings.run_db_path).update_status(task_id, "running", progress=progress, current_stage=stage, summary=summary)

        timeline: list[str] = []
        retries: list[RetryRecord] = []
        summary_locked = False
        handoffs = [start_contract(ws.run_id)]
        self._record_handoff(ws, 1, handoffs[-1], {"stage": "start"})
        timeline.append("coordinator: started")
        update_task(10, "static_analysis", "Running basic static rules...")
        timeline.append(f"llm: {'enabled' if self.llm_client.enabled else 'disabled'} ({self.llm_client.provider})")
        if not self.llm_client.enabled:
            return self._llm_required_block_result(
                ws=ws,
                request=request,
                handoffs=handoffs,
                timeline=timeline,
                reason="LLM is disabled/unavailable. This workflow requires semantic agents and is blocked.",
            )

        findings = run_basic_rules(request.source_code)
        static_report = StaticAnalysisReport(
            findings=findings,
            summary="Completed deterministic static checks."
        )
        static_contract = AgentContract(
            role=AgentRole.STATIC_ANALYSIS,
            run_id=ws.run_id,
            input_refs=["source_code"],
            output_ref="static_analysis/report",
            output_summary=static_report.summary,
            confidence=1.0,
            status=AgentExecutionStatus.SUCCESS,
        )
        self._append_handoff(ws, handoffs, static_contract, static_report, upstream_refs=["coordinator/start"])
        timeline.append("static_analysis: complete")

        module_names = extract_module_names(request.source_code)
        module_name = request.top_module or extract_module_name(request.source_code) or "dut"
        top_module_ambiguity = False
        if request.top_module and module_names and request.top_module not in module_names:
            fallback = module_names[0]
            findings.append(
                Finding(
                    id="top-module-fallback",
                    stage="static",
                    severity=Severity.MEDIUM,
                    title="Top module mismatch; fallback applied",
                    detail=f"Requested top `{request.top_module}` is not found in source. Fallback to `{fallback}`.",
                    evidence_refs=[],
                )
            )
            module_name = fallback
            timeline.append("top_module: fallback_to_detected")
        elif not request.top_module and len(module_names) > 1:
            top_module_ambiguity = True
            findings.append(
                Finding(
                    id="multiple-modules-detected",
                    stage="static",
                    severity=Severity.MEDIUM,
                    title="Top module is ambiguous",
                    detail=(
                        f"Detected modules: {', '.join(module_names)}. "
                        "Verification is blocked until top_module is specified."
                    ),
                    evidence_refs=[],
                )
            )
            timeline.append("top_module: multiple_modules_detected")
            return self._top_module_ambiguity_result(
                ws=ws,
                request=request,
                handoffs=handoffs,
                findings=findings,
                timeline=timeline,
                module_names=module_names,
            )
        update_task(30, "analyst", "Extracting module ports and inferring design intent...")
        frozen_intent_requested = bool(request.skip_analyst and request.frozen_design_intent)
        if frozen_intent_requested:
            from app.domain.agent_contracts import AnalystReport, BugLocationRanking, BugTypeRanking

            design_intent_payload = request.frozen_design_intent or {
                "inferred_spec": "Frozen design intent unavailable.",
                "spec_source": "inferred",
                "behavior_hypotheses": [],
                "behavior_contracts": [],
                "assumptions": [],
                "confidence": 0.6,
            }
            design_intent = DesignIntentSpec.model_validate(design_intent_payload)
            analyst_report = AnalystReport(
                design_intent=design_intent,
                location_ranking=BugLocationRanking(candidates=[], rationale="Reusing frozen design intent from first analysis pass.", confidence=0.9),
                bug_type_ranking=BugTypeRanking(candidates=[], rationale="Reusing frozen design intent from first analysis pass.", confidence=0.9),
                checker_hints=[],
                summary="Analyst pass skipped; reused frozen design intent from initial analysis.",
            )
            analyst_contract = AgentContract(
                role=AgentRole.ANALYST,
                run_id=ws.run_id,
                input_refs=[],
                output_ref="analyst/frozen_intent_reuse",
                output_summary="Skipped analyst and reused frozen design intent.",
                status=AgentExecutionStatus.SUCCESS,
                confidence=min(1.0, max(0.0, design_intent.confidence)),
            )
        elif skip_semantic_analysis:
            from app.domain.agent_contracts import AnalystReport, BugLocationRanking, BugTypeRanking
            analyst_report = AnalystReport(
                design_intent=DesignIntentSpec(inferred_spec="Skipped for fast verification", spec_source="inferred", confidence=1.0),
                location_ranking=BugLocationRanking(candidates=[], rationale="Skipped", confidence=1.0),
                bug_type_ranking=BugTypeRanking(candidates=[], rationale="Skipped", confidence=1.0),
                checker_hints=[],
                summary="Analyst pass skipped."
            )
            analyst_contract = AgentContract(
                role=AgentRole.ANALYST,
                run_id=ws.run_id,
                input_refs=[],
                output_ref="analyst/skipped",
                output_summary="Semantic analysis skipped by request.",
                status=AgentExecutionStatus.SUCCESS,
                confidence=1.0
            )
        else:
            analyst_report, analyst_contract = analyze_semantic_context(
                source_code=request.source_code,
                module_name=module_name,
                findings=findings,
                run_id=ws.run_id,
                llm_client=self.llm_client,
                user_context=request.user_context,
            )
        design_intent_spec = analyst_report.design_intent
        intent_contract = analyst_contract
        self._append_handoff(
            ws, handoffs, analyst_contract, analyst_report, upstream_refs=["static/report"]
        )
        timeline.append("analyst: complete")
        semantic_intent_available = analyst_contract.status == AgentExecutionStatus.SUCCESS

        # Inject high-confidence semantic issues as Findings
        if not skip_semantic_analysis and semantic_intent_available:
            semantic_confidence = analyst_report.location_ranking.confidence
            if semantic_confidence > 0.7:
                for idx, bug_type in enumerate(analyst_report.bug_type_ranking.candidates[:2]):
                    if str(bug_type).lower() in {"none", "n/a", "no issue", "unknown"}:
                        continue
                    findings.append(
                        Finding(
                            id=f"semantic-logic-risk-{idx}",
                            stage="analyst",
                            severity=Severity.HIGH if semantic_confidence > 0.85 else Severity.MEDIUM,
                            title="Semantic logic risk identified",
                            detail=f"Analyst identified potential logic issue: {bug_type}. Rationale: {analyst_report.location_ranking.rationale}",
                            evidence_refs=["analyst/report"],
                        )
                    )

        location_ranking = analyst_report.location_ranking
        type_ranking = analyst_report.bug_type_ranking
        location_candidates = location_ranking.candidates
        type_candidates = type_ranking.candidates
        location_evidence_refs = self._candidate_specific_evidence_refs(location_candidates, findings)
        type_evidence_refs = self._candidate_specific_evidence_refs(type_candidates, findings)
        timeline.append("analyst: rankings_ready")

        ports = extract_ports(request.source_code, module_name=module_name)
        tb_override_enabled = bool(request.testbench_override_source)
        if tb_override_enabled:
            tb_source = request.testbench_override_source or ""
            tb_draft = TestbenchDraft(
                testbench_source=tb_source,
                expected_probes=[],
                assumptions=["Using repair-session testbench override."],
            )
            tb_contract = AgentContract(
                role=AgentRole.TB_CODER,
                run_id=ws.run_id,
                input_refs=[analyst_contract.output_ref or "analyst/report"],
                output_ref="tb_coder/draft",
                assumptions=["TB source supplied by staged repair session."],
                confidence=0.9,
                blocking_issues=[],
                output_summary="Using session-provided TB override.",
            )
        else:
            update_task(50, "tb_coder", "Generating LLM-driven testbench...")
            tb_design_intent = design_intent_spec if semantic_intent_available else None
            tb_draft, tb_contract = build_minimal_testbench(
                module_name,
                ports,
                attempt=1,
                design_intent=tb_design_intent,
                source_code=request.source_code,
                llm_client=self.llm_client,
                checker_hints=analyst_report.checker_hints if analyst_report else [],
            )
            tb_source = tb_draft.testbench_source
            tb_contract.run_id = ws.run_id
        ws.tb_file.write_text(tb_source, encoding="utf-8")
        tb_upstream_refs = [analyst_contract.output_ref or "analyst/report"]
        self._append_handoff(
            ws,
            handoffs,
            tb_contract,
            tb_draft,
            upstream_refs=tb_upstream_refs,
        )
        timeline.append("tb_coder: generated")

        simulator = get_simulator(request.simulator)
        if not simulator.check_available():
            evidence = [
                Evidence(
                    id="simulator-unavailable",
                    kind="tool",
                    title="Simulator unavailable",
                    content="iverilog/vvp not found in PATH",
                )
            ]
            verdict = Verdict.INCONCLUSIVE
            patch, fix_report, fix_contract = propose_patch(request.source_code, ws.run_id, verdict)
            judge_verdict, judge_report, judge_contract = judge_with_llm(
                findings=findings,
                evidence=evidence,
                design_intent=design_intent_spec,
                location_ranking=location_ranking,
                bug_type_ranking=type_ranking,
                simulation_evidence=SimulationEvidence(summary="Simulator unavailable.", confidence=0.2),
                run_id=ws.run_id,
                default_verdict=verdict,
                llm_client=self.llm_client,
            )
            verdict = judge_verdict
            self._append_handoff(ws, handoffs, judge_contract, judge_report, upstream_refs=["static/report"])
            self._append_handoff(ws, handoffs, fix_contract, fix_report, upstream_refs=["judge/report"])
            critic_contract = review_patch_with_llm(patch=patch, run_id=ws.run_id, llm_client=self.llm_client)
            self._append_handoff(ws, handoffs, critic_contract, {"patch_available": patch.available}, upstream_refs=["fix/proposal"])
            semantic_agents_available, agent_retry_trace = self._collect_semantic_availability(handoffs)
            result = AnalysisResult(
                run_id=ws.run_id,
                created_at=datetime.now(timezone.utc),
                status="completed",
                verdict=verdict,
                simulator_used=SimulatorKind.ICARUS,
                summary="Simulator unavailable. Verification inconclusive.",
                execution_status="sim_failed",
                functional_status="unknown",
                quality_level="blocking_defect",
                root_cause="inconclusive",
                overall_label="INCONCLUSIVE",
                user_spec=request.user_context,
                inferred_spec=design_intent_spec.model_dump(),
                spec_source=design_intent_spec.spec_source,
                behavior_hypotheses=design_intent_spec.behavior_hypotheses or type_candidates[:3],
                agent_understanding=design_intent_spec.inferred_spec,
                design_intent=design_intent_spec.inferred_spec,
                testbench_source=tb_source,
                location_candidates=location_candidates,
                type_candidates=type_candidates,
                findings=findings,
                evidence=evidence,
                patch_preview=patch,
                compile_result=CompileResultSummary(command="", exit_code=None, stdout="", stderr=""),
                simulation_result=SimulationResultSummary(command="", exit_code=None, timed_out=False, pass_fail_markers=[]),
                retries=retries,
                agent_handoffs=handoffs,
                semantic_agents_available=semantic_agents_available,
                agent_retry_trace=agent_retry_trace,
                location_evidence_refs=location_evidence_refs,
                type_evidence_refs=type_evidence_refs,
                auto_fix_skipped_reason="Auto-fix skipped because simulator is unavailable.",
                timeline=timeline + ["judge: inconclusive", "fix: skipped", "critic: complete"],
            )
            self.store.save_run(result)
            return result

        artifacts = SimulationArtifacts(
            dut_file=ws.dut_file,
            tb_file=ws.tb_file,
            out_file=ws.out_file,
            extra_files=ws.extra_files,
            include_dirs=ws.include_dirs,
        )
        evidence: list[Evidence] = []
        verdict = Verdict.INCONCLUSIVE
        deterministic_verdict_reason: str | None = None
        judge_verdict_reason: str | None = None
        guardrail_reason: str | None = None
        tb_retry_count = 0
        compile_exit_code = 1
        run_exit_code: int | None = None
        run_stdout = ""
        run_stderr = ""
        compile_result_summary = CompileResultSummary()
        simulation_result_summary = SimulationResultSummary()
        simulation_evidence = SimulationEvidence(summary="Simulation did not execute.", confidence=0.0)
        explicit_failure_evidence = False
        judge_contract_for_scope: AgentContract | None = None

        while True:
            compile_result = simulator.compile(artifacts, timeout_sec=request.timeout_sec)
            compile_exit_code = compile_result.exit_code
            compile_result_summary = CompileResultSummary(
                command=" ".join(compile_result.command),
                exit_code=compile_result.exit_code,
                stdout=compile_result.stdout,
                stderr=compile_result.stderr,
            )
            compile_findings, compile_evidence, compile_verdict = review_compile_result(compile_result)
            evidence.extend(compile_evidence)
            findings.extend(compile_findings)

            if compile_verdict is not None:
                verdict = compile_verdict
                deterministic_verdict_reason = "; ".join(f"{f.title}: {f.detail}" for f in compile_findings) or "Compilation failed before simulation."
                break

            run_result = simulator.run(artifacts, timeout_sec=request.timeout_sec)
            run_exit_code = run_result.exit_code
            run_stdout = run_result.stdout
            run_stderr = run_result.stderr
            markers = [
                m
                for m in ["TB_START", "TB_FUNC_CHECK_PASS", "TB_FUNC_CHECK_SKIPPED", "TB_PASS", "TB_FAIL", "TB_DONE"]
                if m in run_result.stdout
            ]
            simulation_result_summary = SimulationResultSummary(
                command=" ".join(run_result.command),
                exit_code=run_result.exit_code,
                timed_out=run_result.timed_out,
                pass_fail_markers=markers,
                stdout=run_result.stdout,
                stderr=run_result.stderr,
            )
            run_findings, run_evidence, verdict = review_run_result(run_result)
            findings.extend(run_findings)
            evidence.extend(run_evidence)
            deterministic_verdict_reason = "; ".join(f"{f.title}: {f.detail}" for f in run_findings) or "No deterministic simulation verdict."
            explicit_failure_evidence = explicit_failure_evidence or any(
                f.id in {"sim-explicit-dut-failure", "sim-generated-checker-failure"} for f in run_findings
            )
            simulation_evidence, sim_contract = summarize_simulation(run_evidence, ws.run_id, llm_client=self.llm_client)
            self._append_handoff(
                ws,
                handoffs,
                sim_contract,
                simulation_evidence,
                upstream_refs=["tb_coder/draft"],
            )
            timeline.append("simulation_reviewer: complete")

            vcd_summary = parse_vcd_summary(ws.root / "wave.vcd")
            if vcd_summary is not None:
                evidence.append(
                    Evidence(
                        id=f"vcd-summary-{tb_retry_count + 1}",
                        kind="vcd",
                        title="VCD Summary",
                        content=json.dumps(
                            {
                                "timescale": vcd_summary.timescale,
                                "end_time": vcd_summary.end_time,
                                "signal_count": vcd_summary.signal_count,
                                "signals": [
                                    {"name": signal.name, "width": signal.width, "transitions": signal.transitions}
                                    for signal in vcd_summary.signals
                                ],
                            },
                            indent=2,
                        ),
                    )
                )
                timeline.append("vcd_parser: complete")

            if (verdict != Verdict.TB_ERROR and verdict != Verdict.COMPILE_ERROR) or tb_retry_count >= 5 or tb_override_enabled:
                break

            tb_retry_count += 1
            retry_attempt = tb_retry_count + 1
            retries.append(
                RetryRecord(attempt=retry_attempt, reason="tb_error", tb_regenerated=True, verdict_after_attempt=verdict)
            )
            timeline.append(f"tb_retry: attempt_{retry_attempt}")
            update_task(80, "tb_retry", f"Regenerating testbench (attempt {retry_attempt})...")
            tb_draft, tb_contract = build_minimal_testbench(
                module_name,
                ports,
                attempt=retry_attempt,
                design_intent=design_intent_spec if semantic_intent_available else None,
                source_code=request.source_code,
                llm_client=self.llm_client,
                checker_hints=analyst_report.checker_hints if analyst_report else [],
            )
            tb_source = tb_draft.testbench_source
            tb_contract.run_id = ws.run_id
            self._append_handoff(
                ws,
                handoffs,
                tb_contract,
                tb_draft,
                upstream_refs=["simulation_reviewer/evidence"],
            )
            ws.tb_file.write_text(tb_source, encoding="utf-8")

        linting_problem = verdict == Verdict.COMPILE_ERROR
        compile_root_cause = {f.id for f in findings if f.stage == "compile"}
        should_skip_fix_for_compile = verdict == Verdict.COMPILE_ERROR and (
            "compile-unknown-module" in compile_root_cause or "compile-syntax-error" in compile_root_cause
            or "compile-missing-file" in compile_root_cause
            or "compile-include-missing" in compile_root_cause
            or "compile-port-mismatch" in compile_root_cause
        )
        auto_fix_skipped_reason: str | None = None
        judge_report: JudgementReport | None = None
        simulation_hard_fail_dut = any(f.id == "sim-explicit-dut-failure" for f in findings)
        simulation_hard_fail_tb = any(f.id == "sim-generated-checker-failure" for f in findings)

        if linting_problem:
            timeline.append("linting_problem: direct_fix_path")
            if should_skip_fix_for_compile:
                patch, fix_report, fix_contract = propose_patch(request.source_code, ws.run_id, Verdict.INCONCLUSIVE)
                fix_contract.output_summary = "Skipped DUT patch for compile root-cause; prioritize top-module/TB/syntax fix."
                fix_report.summary = fix_contract.output_summary
                self._append_handoff(ws, handoffs, fix_contract, fix_report, upstream_refs=["static/report"])
                timeline.append("fix: skipped_compile_root_cause")
                critic_contract = review_patch_with_llm(patch=patch, run_id=ws.run_id, llm_client=self.llm_client)
                self._append_handoff(
                    ws, handoffs, critic_contract, {"patch_available": patch.available}, upstream_refs=["fix/proposal"]
                )
                timeline.append("critic: complete")
                summary = "Compilation failed due to top-module/TB/syntax root-cause; patch generation was skipped."
            else:
                patch, fix_report, fix_contract = self._run_fix_loop(
                    ws=ws,
                    handoffs=handoffs,
                    timeline=timeline,
                    retries=retries,
                    source_code=request.source_code,
                    verdict=Verdict.COMPILE_ERROR,
                    findings_text="; ".join(f"{f.title}: {f.detail}" for f in findings)
                    + " | compile stderr: "
                    + " ".join(ev.content[:600] for ev in evidence if ev.kind == "stderr"),
                    design_intent=design_intent_spec,
                    location_ranking=location_ranking,
                    bug_type_ranking=type_ranking,
                    simulation_evidence=SimulationEvidence(summary="Compile failed before simulation.", confidence=0.2),
                    initial_upstream_refs=["static/report"],
                    findings=findings,
                    max_attempts=3,
                )

                summary = (
                    "Lint/compile issues detected. Patch preview generated; please review and submit."
                    if patch.available
                    else "Lint/compile issues detected; no safe patch generated."
                )
        else:
            deterministic_verdict = verdict
            verdict_from_judge, judge_report, verdict_contract = judge_with_llm(
                findings=findings,
                evidence=evidence,
                design_intent=design_intent_spec,
                location_ranking=location_ranking,
                bug_type_ranking=type_ranking,
                simulation_evidence=simulation_evidence,
                run_id=ws.run_id,
                default_verdict=verdict,
                llm_client=self.llm_client,
            )
            judge_verdict_reason = judge_report.rationale
            judge_contract_for_scope = verdict_contract
            verdict = verdict_from_judge
            if verdict_contract.status != AgentExecutionStatus.SUCCESS:
                if deterministic_verdict in {Verdict.DUT_BUG, Verdict.TB_ERROR} and explicit_failure_evidence:
                    verdict = deterministic_verdict
                    timeline.append("judge: unavailable_using_deterministic")
                else:
                    verdict = Verdict.INCONCLUSIVE
                    timeline.append("judge: unavailable_inconclusive")
            if verdict in {Verdict.DUT_BUG, Verdict.TB_ERROR} and not explicit_failure_evidence:
                timeline.append("guardrail: no_explicit_failure_evidence")
                guardrail_reason = (
                    f"Judge returned {verdict.value}, but no explicit deterministic failure evidence was present."
                )
                verdict = Verdict.INCONCLUSIVE
            self._append_handoff(
                ws, handoffs, verdict_contract, judge_report, upstream_refs=["simulation_reviewer/evidence"]
            )
            timeline.append(f"judge: {verdict.value}")
            contract_failure_kinds = {
                str(ev.metadata.get("contract_kind"))
                for ev in evidence
                if ev.kind == "contract_violation" and isinstance(ev.metadata, dict) and ev.metadata.get("contract_kind")
            }
            tb_execution_ok, tb_spec_coverage_ok, checker_bug_suspected = self._tb_trust_flags(simulation_evidence)
            temporal_ambiguity_suspected = (
                simulation_evidence.temporal_ambiguity_suspected or simulation_evidence.reset_release_sampling_ambiguity
            )
            trusted_contract_failure = bool(
                tb_execution_ok
                and tb_spec_coverage_ok
                and not checker_bug_suspected
                and not temporal_ambiguity_suspected
                and semantic_intent_available
                and any(f.id == "sim-contract-failure" for f in findings)
                and any(ev.kind == "contract_violation" for ev in evidence)
                and contract_failure_kinds
                and contract_failure_kinds.issubset(self._TRUSTED_DUT_CONTRACT_KINDS)
            )
            clean_case = (
                compile_exit_code == 0
                and run_exit_code == 0
                and "TB_DONE" in run_stdout
                and "TB_PASS" in run_stdout
                and "TB_FUNC_CHECK_PASS" in run_stdout
                and "TB_FAIL" not in run_stdout
                and "TB_FAIL" not in run_stderr
                and not explicit_failure_evidence
            )
            allow_tb_fix = (
                not tb_execution_ok
                or not tb_spec_coverage_ok
                or checker_bug_suspected
                or temporal_ambiguity_suspected
                or simulation_hard_fail_tb
                or (
                    verdict_contract.status == AgentExecutionStatus.SUCCESS and verdict == Verdict.TB_ERROR
                )
            )
            allow_dut_fix = (
                tb_execution_ok
                and tb_spec_coverage_ok
                and not checker_bug_suspected
                and not temporal_ambiguity_suspected
                and (
                    simulation_hard_fail_dut
                    or trusted_contract_failure
                    or (
                        verdict_contract.status == AgentExecutionStatus.SUCCESS 
                        and verdict == Verdict.DUT_BUG 
                        and verdict_contract.confidence > 0.8
                    )
                )
            )
            should_run_fix = not skip_semantic_analysis and not clean_case and (allow_tb_fix or allow_dut_fix)
            actionable_style_nit = clean_case and any(
                f.stage in {"static", "compile"}
                and f.severity in {Severity.LOW, Severity.MEDIUM}
                and (
                    "blocking assignment" in f.title.lower()
                    or f.id == "blocking-assignment-sequential"
                )
                for f in findings
            )

            if should_run_fix:
                if trusted_contract_failure:
                    timeline.append("repair_gate: trusted_contract_failure")
                fix_verdict = Verdict.DUT_BUG if trusted_contract_failure and verdict == Verdict.INCONCLUSIVE else verdict
                patch, fix_report, fix_contract = self._run_fix_loop(
                    ws=ws,
                    handoffs=handoffs,
                    timeline=timeline,
                    retries=retries,
                    source_code=request.source_code,
                    verdict=fix_verdict,
                    findings_text="; ".join(f"{f.title}: {f.detail}" for f in findings),
                    design_intent=design_intent_spec,
                    location_ranking=location_ranking,
                    bug_type_ranking=type_ranking,
                    simulation_evidence=simulation_evidence,
                    initial_upstream_refs=["judge/report"],
                    findings=findings,
                    max_attempts=2 if explicit_failure_evidence else 1,
                )
            elif actionable_style_nit:
                auto_fix_skipped_reason = "Checks passed; auto-repair was not entered, but a suggestion-only style patch was generated."
                patch, fix_report, fix_contract = propose_patch_with_llm(
                    source_code=request.source_code,
                    run_id=ws.run_id,
                    verdict=Verdict.INCONCLUSIVE,
                    llm_client=self.llm_client,
                    findings_text="; ".join(f"{f.title}: {f.detail}" for f in findings),
                    design_intent=design_intent_spec,
                    location_ranking=location_ranking,
                    bug_type_ranking=type_ranking,
                    simulation_evidence=simulation_evidence,
                    findings=findings,
                    suggest_mode=True,
                    target=RepairTarget.STYLE,
                    mode="style_fix",
                )
                self._append_handoff(ws, handoffs, fix_contract, fix_report, upstream_refs=["judge/report"])
                timeline.append("fix: suggestion_only")
                critic_contract = review_patch_with_llm(patch=patch, run_id=ws.run_id, llm_client=self.llm_client)
                self._append_handoff(
                    ws, handoffs, critic_contract, {"patch_available": patch.available}, upstream_refs=["fix/proposal"]
                )
                timeline.append("critic: complete")
            else:
                auto_fix_skipped_reason = (
                    "Checks passed; no auto-repair was attempted because there is no explicit failure evidence."
                    if clean_case
                    else "Auto-fix skipped by policy due to insufficient reliable semantic verdict."
                )
                if not tb_execution_ok or not tb_spec_coverage_ok:
                    auto_fix_skipped_reason = (
                        "Auto-fix skipped because the generated TB was not yet trustworthy enough to justify DUT repair."
                    )
                patch, fix_report, fix_contract = propose_patch(
                    request.source_code,
                    ws.run_id,
                    Verdict.INCONCLUSIVE,
                )
                fix_contract.status = AgentExecutionStatus.INSUFFICIENT_EVIDENCE
                fix_contract.output_summary = auto_fix_skipped_reason
                self._append_handoff(ws, handoffs, fix_contract, fix_report, upstream_refs=["judge/report"])
                timeline.append("fix: skipped_by_policy")
                critic_contract = review_patch_with_llm(patch=patch, run_id=ws.run_id, llm_client=self.llm_client)
                self._append_handoff(
                    ws, handoffs, critic_contract, {"patch_available": patch.available}, upstream_refs=["fix/proposal"]
                )
                timeline.append("critic: complete")

            summary = {
                Verdict.COMPILE_ERROR: "Compilation failed before simulation.",
                Verdict.TB_ERROR: "Simulation output suggests testbench issue.",
                Verdict.DUT_BUG: "DUT bug identified.",
                Verdict.INCONCLUSIVE: "Analysis completed with inconclusive verdict.",
            }[verdict]

        if (
            compile_exit_code == 0
            and run_exit_code == 0
            and "TB_DONE" in run_stdout
            and "tb_fail" not in run_stdout.lower()
            and "error" not in run_stdout.lower()
            and "assert" not in run_stdout.lower()
            and not explicit_failure_evidence
            and verdict in {Verdict.TB_ERROR, Verdict.DUT_BUG}
        ):
            timeline.append("guardrail: downgrade_fail_to_nit")
            verdict = Verdict.INCONCLUSIVE

        execution_status, functional_status, quality_level, root_cause, overall_label = compute_grade(
            verdict=verdict,
            findings=findings,
            compile_exit_code=compile_exit_code,
            run_exit_code=run_exit_code,
            run_stdout=run_stdout,
            run_stderr=run_stderr,
        )

        if top_module_ambiguity:
            verdict = Verdict.INCONCLUSIVE
            overall_label = OverallLabel.INCONCLUSIVE
            root_cause = RootCause.INCONCLUSIVE
            quality_level = QualityLevel.MAJOR_RISK
            functional_status = FunctionalStatus.UNKNOWN
            summary = (
                f"Multiple modules were detected and top `{module_name}` was auto-selected. "
                "Specify top_module to make the verification result authoritative."
            )
            summary_locked = True
            guardrail_reason = (
                "Multiple modules were detected without an explicit top_module; analysis preview may target the wrong design."
            )
            auto_fix_skipped_reason = auto_fix_skipped_reason or (
                "Auto-fix was skipped because multiple modules were detected without an explicit top_module."
            )

        if overall_label.value == "PASS_WITH_NITS" and not patch.available:
            auto_fix_skipped_reason = auto_fix_skipped_reason or "PASS_WITH_NITS does not auto-enter style cleanup by policy."

        semantic_agents_available, agent_retry_trace = self._collect_semantic_availability(handoffs)
        semantic_service_status, semantic_service_issues = self._semantic_service_state(
            llm_enabled=self.llm_client.enabled,
            agent_retry_trace=agent_retry_trace,
        )
        verification_scope_notes = self._verification_scope_notes(
            intent_contract=intent_contract,
            judge_contract=judge_contract_for_scope,
            semantic_service_status=semantic_service_status,
            semantic_service_issues=semantic_service_issues,
            top_module_ambiguity=top_module_ambiguity,
            simulation_result_summary=simulation_result_summary,
            findings=findings,
        )
        verification_authority = self._verification_authority(
            top_module_ambiguity=top_module_ambiguity,
            semantic_service_status=semantic_service_status,
            intent_contract=intent_contract,
            judge_contract=judge_contract_for_scope,
            simulation_result_summary=simulation_result_summary,
            findings=findings,
        )
        if verification_scope_notes:
            evidence.append(
                Evidence(
                    id="semantic-scope",
                    kind="diagnostic",
                    title="Verification scope",
                    content="\n".join(verification_scope_notes),
                )
            )
        core_semantic_unavailable = (
            intent_contract.status == AgentExecutionStatus.UNAVAILABLE
            or (judge_contract_for_scope is not None and judge_contract_for_scope.status == AgentExecutionStatus.UNAVAILABLE)
        )
        authority_summary = self._authority_summary(
            overall_label=overall_label,
            verification_authority=verification_authority,
        )
        if authority_summary:
            summary = authority_summary
            summary_locked = True
            if not auto_fix_skipped_reason and overall_label.value in {"PASS_CLEAN", "PASS_WITH_NITS"}:
                if verification_authority == "smoke_only":
                    auto_fix_skipped_reason = (
                        "Auto-fix was skipped because this run only established smoke-level coverage, not authoritative functional verification."
                    )
                elif verification_authority == "reduced":
                    auto_fix_skipped_reason = (
                        "Auto-fix was skipped because the executed checks passed, but semantic verification authority was reduced."
                    )
        elif core_semantic_unavailable and overall_label.value in {"PASS_CLEAN", "PASS_WITH_NITS"}:
            summary = "Checks passed, but semantic review services were unavailable; treat verification authority as provisional."
            summary_locked = True

        if (
            overall_label.value == "INCONCLUSIVE"
            and not summary_locked
            and semantic_service_status in {"degraded", "disabled"}
            and (
                "TB_FUNC_CHECK_SKIPPED" in simulation_result_summary.pass_fail_markers
                or any(finding.id == "tb-functional-check-missing" for finding in findings)
            )
        ):
            summary = (
                "Semantic verification services were unavailable and no authoritative functional checker was established; "
                "analysis is inconclusive."
            )
            auto_fix_skipped_reason = auto_fix_skipped_reason or (
                "Auto-fix was skipped because semantic verification services were unavailable and no authoritative functional checker was established."
            )
            summary_locked = True

        summary_by_label = {
            "PASS_CLEAN": "Module runs successfully with clean checks.",
            "PASS_WITH_NITS": "Module runs successfully with minor nits; review suggested improvements.",
            "PASS_WITH_RISK": "Module runs but has major risk signals; manual review is recommended.",
            "FAIL_DUT": "Functional failure indicates likely DUT bug.",
            "FAIL_TB": "Failure indicates likely testbench issue.",
            "FAIL_COMPILE": "Compilation failed before simulation.",
            "INCONCLUSIVE": "Analysis is inconclusive with current evidence.",
        }
        if (
            overall_label.value in summary_by_label
            and not summary_locked
            and not (core_semantic_unavailable and overall_label.value == "PASS_WITH_RISK")
        ):
            summary = summary_by_label[overall_label.value]

        ws.stdout_log.write_text("\n\n".join(ev.content for ev in evidence if ev.kind == "stdout"), encoding="utf-8")
        ws.stderr_log.write_text("\n\n".join(ev.content for ev in evidence if ev.kind == "stderr"), encoding="utf-8")

        result = AnalysisResult(
            run_id=ws.run_id,
            created_at=datetime.now(timezone.utc),
            status="completed",
            verdict=verdict,
            simulator_used=request.simulator,
            summary=summary,
            deterministic_verdict_reason=deterministic_verdict_reason,
            judge_verdict_reason=judge_verdict_reason,
            guardrail_reason=guardrail_reason,
            execution_status=execution_status,
            functional_status=functional_status,
            quality_level=quality_level,
            root_cause=root_cause,
            overall_label=overall_label,
            verification_outcome=verification_outcome_from_result(
                overall_label=overall_label,
                verdict=verdict,
            ),
            user_spec=request.user_context,
            inferred_spec=design_intent_spec.model_dump(),
            spec_source=design_intent_spec.spec_source,
            behavior_hypotheses=design_intent_spec.behavior_hypotheses or type_candidates[:3],
            agent_understanding=design_intent_spec.inferred_spec,
            design_intent=design_intent_spec.inferred_spec,
            testbench_source=tb_source,
            compile_result=compile_result_summary,
            simulation_result=simulation_result_summary,
            retries=retries,
            location_candidates=location_candidates,
            type_candidates=type_candidates,
            location_evidence_refs=location_evidence_refs,
            type_evidence_refs=type_evidence_refs,
            findings=findings,
            evidence=evidence,
            patch_preview=patch,
            agent_handoffs=handoffs,
            semantic_agents_available=semantic_agents_available,
            agent_retry_trace=agent_retry_trace,
            semantic_service_status=semantic_service_status,
            semantic_service_issues=semantic_service_issues,
            verification_authority=verification_authority,
            verification_scope_notes=verification_scope_notes,
            repair_mechanism_summary=patch.repair_mechanism_summary,
            auto_fix_skipped_reason=auto_fix_skipped_reason,
            timeline=timeline,
        )
        self.store.save_run(result)
        return result
