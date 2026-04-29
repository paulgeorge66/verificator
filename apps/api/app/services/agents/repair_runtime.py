from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import uuid

from fastapi import HTTPException

from app.core.config import settings
from app.domain.agent_contracts import BugLocationRanking, BugTypeRanking, DesignIntentSpec, SimulationEvidence
from app.domain.enums import (
    AgentExecutionStatus,
    ProposalStatus,
    RepairSessionStatus,
    RepairStage,
    RepairTarget,
    Severity,
    StageExecutionStatus,
    Verdict,
)
from app.domain.models import (
    AnalysisRequest,
    AnalysisResult,
    CompileResultSummary,
    Evidence,
    Finding,
    PatchApplicationRecord,
    PatchPreview,
    RepairActionRequest,
    RepairProposal,
    RepairSession,
    RepairSessionListItem,
    RepairSessionRequest,
    RepairStageResult,
)
from app.services.agents.fix_agent import propose_patch_with_llm
from app.services.agents.critic_agent import review_patch_with_llm
from app.services.agents.runtime import AnalysisRuntime
from app.services.agents.simulation_reviewer_agent import summarize_simulation
from app.services.execution_engine import ExecutionEngine
from app.services.llm_client import LLMClient
from app.services.parsing.port_extractor import extract_module_name, extract_module_names
from app.services.parsing.static_rules import run_basic_rules
from app.services.review.grading import is_actionable_nit_finding
from app.services.review.reviewer import review_compile_result
from app.services.workspace_manager import WorkspaceManager
from app.storage.repair_session_store import RepairSessionStore


from app.services.agents.base_workflow import BaseWorkflow


class RepairRuntime(BaseWorkflow):
    def __init__(self) -> None:
        super().__init__()
        self.analysis_runtime = AnalysisRuntime()
        self.store = RepairSessionStore(settings.run_db_path)
        self.engine = ExecutionEngine()
        auto_apply_default = "0" if os.getenv("PYTEST_CURRENT_TEST") else "1"
        self.auto_apply_proposals = os.getenv("VERIFICATOR_AUTO_APPLY_PROPOSALS", auto_apply_default) == "1"

    def _should_auto_apply_proposals(self, session: RepairSession) -> bool:
        if session.auto_apply_proposals is None:
            return self.auto_apply_proposals
        return session.auto_apply_proposals

    def _should_auto_apply_for_target(
        self,
        session: RepairSession,
        target: RepairTarget,
        proposal: RepairProposal | None = None,
    ) -> bool:
        if target == RepairTarget.TB and not (proposal and proposal.risk_notes):
            return True
        return self._should_auto_apply_proposals(session)

    @staticmethod
    def _increment_attempts(session: RepairSession, stage: RepairStage) -> None:
        key = stage.value
        session.attempt_count_by_stage[key] = session.attempt_count_by_stage.get(key, 0) + 1

    @staticmethod
    def _make_proposal(
        *,
        stage: RepairStage,
        target: RepairTarget,
        patch_preview: PatchPreview,
        reason: str,
        evidence_refs: list[str],
        target_file: str,
        failure_signature_before: str | None = None,
        proposal_fingerprint: str | None = None,
        strategy_tags: list[str] | None = None,
    ) -> RepairProposal | None:
        if not patch_preview.original_source or not patch_preview.proposed_source:
            return None
        if not patch_preview.available:
            return None
        return RepairProposal(
            proposal_id=uuid.uuid4().hex,
            stage=stage,
            target=target,
            status=ProposalStatus.PENDING_CONFIRMATION,
            summary=patch_preview.summary or reason,
            reason=reason,
            patch_diff=patch_preview.unified_diff,
            original_source=patch_preview.original_source,
            proposed_source=patch_preview.proposed_source,
            evidence_refs=evidence_refs,
            risk_notes=patch_preview.risk_notes,
            target_file=target_file,
            failure_signature_before=failure_signature_before,
            proposal_fingerprint=proposal_fingerprint,
            strategy_tags=strategy_tags or RepairRuntime._strategy_tags_from_diff(patch_preview.unified_diff),
            mechanism_tag=(
                str(patch_preview.repair_mechanism_summary.get("mechanism_key"))
                if isinstance(patch_preview.repair_mechanism_summary, dict)
                and patch_preview.repair_mechanism_summary.get("mechanism_key")
                else None
            ),
            mechanism_summary=patch_preview.repair_mechanism_summary,
            expected_effect_on_evidence=patch_preview.expected_effect_on_evidence,
        )

    @staticmethod
    def _proposal_fingerprint(patch_preview: PatchPreview) -> str | None:
        if not patch_preview.available:
            return None
        basis = patch_preview.unified_diff or patch_preview.proposed_source or ""
        basis = "\n".join(
            line.strip()
            for line in basis.splitlines()
            if line and not line.startswith("+++") and not line.startswith("---")
        )
        if not basis:
            return None
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _failure_signature(result: AnalysisResult) -> str | None:
        contract_parts: list[str] = []
        for evidence in result.evidence:
            if evidence.kind != "contract_violation" or not isinstance(evidence.metadata, dict):
                continue
            kind = str(evidence.metadata.get("contract_kind") or "").strip()
            signal = str(evidence.metadata.get("contract_signal") or "").strip()
            expected = str(evidence.metadata.get("expected_behavior") or "").strip()
            observed = str(evidence.metadata.get("observed_behavior") or "").strip()
            if not observed and evidence.content:
                content = str(evidence.content)
                content = re.sub(r"(?i)tb_fail:\s*", "", content)
                content = re.sub(r"contract_kind=[^\s]+", "", content)
                content = re.sub(r"contract_signal=[^\s]+", "", content)
                content = re.sub(r"expected_behavior=[^\s]+", "", content)
                observed = re.sub(r"\s+", "_", content.strip().lower())[:96]
            if kind or signal or expected or observed:
                contract_parts.append("|".join(part for part in [kind, signal, expected, observed] if part))
                break
        if not contract_parts:
            failure_finding = next((finding for finding in result.findings if finding.stage == "simulation"), None)
            if failure_finding:
                contract_parts.append(failure_finding.id)
        if not contract_parts:
            return None
        markers = sorted(result.simulation_result.pass_fail_markers if result.simulation_result else [])
        marker_part = ",".join(markers[:4])
        finding_part = ",".join(sorted({finding.id for finding in result.findings if finding.stage == "simulation"}))
        pieces = [part for part in [contract_parts[0], marker_part, finding_part] if part]
        return "|".join(pieces) if pieces else None

    @staticmethod
    def _latest_relevant_proposal(session: RepairSession, *, stage: RepairStage, target: RepairTarget) -> RepairProposal | None:
        for proposal in reversed(session.proposals):
            if proposal.stage == stage and proposal.target == target and proposal.status in {
                ProposalStatus.APPLIED,
                ProposalStatus.PENDING_CONFIRMATION,
                ProposalStatus.APPROVED,
            }:
                return proposal
        return None

    @staticmethod
    def _latest_pending_proposal(session: RepairSession) -> RepairProposal | None:
        for proposal in reversed(session.proposals):
            if proposal.status == ProposalStatus.PENDING_CONFIRMATION:
                return proposal
        return None

    @staticmethod
    def _current_edit_target(session: RepairSession) -> RepairTarget:
        proposal = RepairRuntime._latest_pending_proposal(session)
        if proposal is not None:
            return proposal.target
        if session.current_stage == RepairStage.TB_REPAIR and session.current_tb_source:
            return RepairTarget.TB
        return RepairTarget.DUT

    @staticmethod
    def _strategy_tags_from_diff(diff_text: str | None) -> list[str]:
        if not diff_text:
            return []
        lowered = diff_text.lower()
        tags: list[str] = []
        if re.search(r"\breg\s+pending\b|\bpending\s*<=|\bpending\s*=", lowered):
            tags.append("pending_flag")
        if re.search(r"\bnext_[a-z0-9_]+\b|\bpending_[a-z0-9_]+\b|\bstaged_[a-z0-9_]+\b", lowered):
            tags.append("payload_staging")
        if re.search(r"\bphase\b|\bsent\b|\binflight\b|\bactive_beat\b|\brelease_hold\b|\bhold_[a-z0-9_]+\b|\baccepted\b|\bconsumed\b", lowered):
            tags.append("phase_split")
        if re.search(r"\bdefault\s*:", lowered):
            tags.append("default_branch")
        if re.search(r"!\s*ready|!ready", lowered):
            tags.append("stall_hold_branch")
        if re.search(r"\bvalid\b", lowered):
            tags.append("valid_control_edit")
        if re.search(r"\bdata\b|\bpayload\b|\bawaddr\b", lowered):
            tags.append("payload_path_edit")
        if re.search(r"<=", lowered) and re.search(r"\bcount\b|\btimer\b", lowered):
            tags.append("counter_update_edit")
        return tags[:4]

    @classmethod
    def _repair_history_for_target(
        cls,
        session: RepairSession,
        *,
        stage: RepairStage,
        target: RepairTarget,
        current_failure_signature: str | None = None,
    ) -> list[str]:
        history: list[str] = []
        for proposal in session.proposals:
            if proposal.stage != stage or proposal.target != target:
                continue
            diff_hint = ""
            if proposal.patch_diff:
                changed_lines = [
                    line[1:].strip()
                    for line in proposal.patch_diff.splitlines()
                    if (line.startswith("+") or line.startswith("-")) and not line.startswith("+++") and not line.startswith("---")
                ]
                changed_lines = [line for line in changed_lines if line]
                if changed_lines:
                    diff_hint = f" Changed lines included: {' | '.join(changed_lines[:2])}."
            strategy_tags = proposal.strategy_tags or cls._strategy_tags_from_diff(proposal.patch_diff)
            strategy_hint = f" Strategy tags: {', '.join(strategy_tags)}." if strategy_tags else ""
            failure_hint = (
                f" Failure before={proposal.failure_signature_before}."
                if proposal.failure_signature_before
                else ""
            )
            if proposal.failure_signature_after:
                if proposal.failure_signature_before and proposal.failure_signature_before == proposal.failure_signature_after:
                    persisted_hint = " Outcome=same failure signature persisted after apply."
                else:
                    persisted_hint = f" Outcome=failure signature changed to {proposal.failure_signature_after}."
            elif (
                current_failure_signature
                and proposal.failure_signature_before
                and proposal.failure_signature_before == current_failure_signature
                and proposal.status == ProposalStatus.APPLIED
            ):
                persisted_hint = " Outcome=same failure signature persisted after apply."
            else:
                persisted_hint = ""
            history.append(
                f"{proposal.stage.value}/{proposal.target.value}: {proposal.summary}.{strategy_hint}{failure_hint}{persisted_hint}{diff_hint}"
            )
        return history[-3:]

    @classmethod
    def _candidate_history_line(
        cls,
        *,
        attempt: int,
        patch_preview: PatchPreview,
        outcome: str,
    ) -> str:
        strategy_tags = cls._strategy_tags_from_diff(patch_preview.unified_diff)
        strategy_hint = f" Strategy tags: {', '.join(strategy_tags)}." if strategy_tags else ""
        changed_lines: list[str] = []
        if patch_preview.unified_diff:
            changed_lines = [
                line[1:].strip()
                for line in patch_preview.unified_diff.splitlines()
                if (line.startswith("+") or line.startswith("-")) and not line.startswith("+++") and not line.startswith("---")
            ]
            changed_lines = [line for line in changed_lines if line][:2]
        changed_hint = f" Changed lines: {' | '.join(changed_lines)}." if changed_lines else ""
        return f"Attempt {attempt}: {patch_preview.summary}.{strategy_hint}{changed_hint} Outcome: {outcome}"

    @staticmethod
    def _mark_latest_applied_proposal_outcome(
        session: RepairSession,
        *,
        stage: RepairStage,
        target: RepairTarget,
        current_failure_signature: str | None,
    ) -> None:
        for proposal in reversed(session.proposals):
            if proposal.stage != stage or proposal.target != target:
                continue
            if proposal.status != ProposalStatus.APPLIED or proposal.failure_signature_after is not None:
                continue
            proposal.failure_signature_after = current_failure_signature
            return

    @staticmethod
    def _derive_session_status(session: RepairSession) -> RepairSessionStatus:
        if session.current_stage == RepairStage.DONE:
            return RepairSessionStatus.COMPLETED
        stage_result = session.latest_stage_result
        if stage_result is None:
            return session.status
        if stage_result.status == StageExecutionStatus.PENDING_CONFIRMATION:
            return RepairSessionStatus.PAUSED
        if stage_result.status == StageExecutionStatus.READY_TO_CONTINUE:
            return RepairSessionStatus.PAUSED
        if stage_result.status == StageExecutionStatus.BLOCKED:
            return RepairSessionStatus.BLOCKED
        if stage_result.status == StageExecutionStatus.COMPLETED and session.current_stage == RepairStage.DONE:
            return RepairSessionStatus.COMPLETED
        return RepairSessionStatus.ACTIVE

    @staticmethod
    def _block_for_llm_unavailable(session: RepairSession) -> RepairSession:
        session.current_stage = RepairStage.BLOCKED
        session.status = RepairSessionStatus.BLOCKED
        session.timeline.append("guardrail: llm_required_blocked")
        session.latest_stage_result = RepairStageResult(
            stage=RepairStage.BLOCKED,
            status=StageExecutionStatus.BLOCKED,
            summary="LLM is disabled/unavailable. Repair flow requires semantic agents and is blocked.",
            proposal_withheld_reason="semantic_service_unavailable",
            blocked_reason_category="service_unavailable",
            recovery_mode="retry_later_service_issue",
            verification_outcome="inconclusive",
            findings=[],
            evidence=[
                Evidence(
                    id="llm-unavailable",
                    kind="analysis_guardrail",
                    title="LLM required",
                    content="Repair flow blocked because LLM is unavailable.",
                    metadata={},
                )
            ],
            patch_preview=PatchPreview(
                available=False,
                original_source=session.current_source_code,
                proposed_source=session.current_source_code,
            ),
            analysis_result=None,
        )
        return session

    @staticmethod
    def _functional_fix_mode(
        *,
        design_intent: DesignIntentSpec,
        contract_failure_kinds: set[str],
        attempt_index: int,
        current_failure_signature: str | None,
    ) -> str:
        if (
            contract_failure_kinds.intersection({"ready_valid_hold", "backpressure_release", "stability_window"})
            and any(
                (contract.get("kind") or "") in {"ready_valid_hold", "backpressure_release", "stability_window"}
                for contract in design_intent.behavior_contracts
            )
            and current_failure_signature
        ):
            return "protocol_hold_fix"
        return "functional_fix"

    @classmethod
    def _can_offer_provisional_same_signature_patch(
        cls,
        *,
        session: RepairSession,
        stage: RepairStage,
        target: RepairTarget,
        patch_preview: PatchPreview,
        mode: str,
    ) -> bool:
        if stage != RepairStage.FUNCTIONAL_REPAIR or target != RepairTarget.DUT or mode != "protocol_hold_fix":
            return False
        new_tags = set(cls._strategy_tags_from_diff(patch_preview.unified_diff))
        if not new_tags:
            return False
        prior_tags: set[str] = set()
        prior_fingerprints: set[str] = set()
        for proposal in session.proposals:
            if proposal.stage != stage or proposal.target != target:
                continue
            prior_tags.update(proposal.strategy_tags or cls._strategy_tags_from_diff(proposal.patch_diff))
            if proposal.proposal_fingerprint:
                prior_fingerprints.add(proposal.proposal_fingerprint)
        if not prior_tags:
            return bool(patch_preview.unified_diff and patch_preview.unified_diff.strip())
        if not new_tags.issubset(prior_tags):
            return True
        fingerprint = cls._proposal_fingerprint(patch_preview)
        return bool(fingerprint and fingerprint not in prior_fingerprints)

    @staticmethod
    def _build_minimal_rankings(result: AnalysisResult) -> tuple[DesignIntentSpec, BugLocationRanking, BugTypeRanking, SimulationEvidence]:
        intent_payload = result.inferred_spec or {
            "inferred_spec": result.design_intent or result.agent_understanding or "Inferred design intent unavailable.",
            "spec_source": result.spec_source or "inferred",
            "behavior_hypotheses": result.behavior_hypotheses or [],
            "behavior_contracts": [],
            "assumptions": [],
            "confidence": 0.5,
        }
        design_intent = DesignIntentSpec.model_validate(intent_payload)
        location_ranking = BugLocationRanking(
            candidates=result.location_candidates,
            rationale="Derived from latest stage analysis result.",
            confidence=0.75 if result.location_candidates else 0.3,
        )
        bug_type_ranking = BugTypeRanking(
            candidates=result.type_candidates,
            rationale="Derived from latest stage analysis result.",
            confidence=0.75 if result.type_candidates else 0.3,
        )
        simulation_evidence, _ = summarize_simulation(result.evidence, result.run_id, llm_client=None)
        if result.simulation_result:
            merged_markers = sorted(set(simulation_evidence.pass_fail_markers) | set(result.simulation_result.pass_fail_markers))
            simulation_evidence = simulation_evidence.model_copy(update={"pass_fail_markers": merged_markers})
        if not simulation_evidence.summary:
            simulation_evidence = simulation_evidence.model_copy(update={"summary": result.summary})
        return design_intent, location_ranking, bug_type_ranking, simulation_evidence

    @staticmethod
    def _contract_failure_kinds(result: AnalysisResult) -> set[str]:
        kinds: set[str] = set()
        for evidence in result.evidence:
            if evidence.kind != "contract_violation" or not isinstance(evidence.metadata, dict):
                continue
            contract_kind = evidence.metadata.get("contract_kind")
            if contract_kind:
                kinds.add(str(contract_kind))
        return kinds

    @staticmethod
    def _tb_trust_flags(simulation_evidence: SimulationEvidence) -> tuple[bool, bool, bool]:
        return (
            simulation_evidence.tb_execution_ok,
            simulation_evidence.tb_spec_coverage_ok,
            simulation_evidence.checker_bug_suspected,
        )

    @staticmethod
    def _tb_temporal_ambiguity(simulation_evidence: SimulationEvidence) -> bool:
        return bool(
            simulation_evidence.temporal_ambiguity_suspected
            or simulation_evidence.reset_release_sampling_ambiguity
        )

    @staticmethod
    def _needs_tb_recovery(result: AnalysisResult) -> bool:
        if not result.testbench_source:
            return False
        if result.overall_label.value == "FAIL_COMPILE":
            return True
        markers = set(result.simulation_result.pass_fail_markers if result.simulation_result else [])
        if "TB_FUNC_CHECK_SKIPPED" in markers:
            return True
        if "TB_FAIL" in markers:
            return True
        if any(evidence.kind == "contract_violation" for evidence in result.evidence):
            return True
        sim_evidence, _ = summarize_simulation(result.evidence, result.run_id, llm_client=None)
        if sim_evidence.temporal_ambiguity_suspected or sim_evidence.reset_release_sampling_ambiguity:
            return True
        if result.functional_status.value != "passed":
            compile_like_findings = {"compile-failed", "compile-syntax-error", "compile-unknown-module", "compile-port-mismatch"}
            if any(finding.id in compile_like_findings for finding in result.findings):
                return True
        return any(
            finding.id in {"sim-generated-checker-failure", "sim-explicit-failure-inconclusive", "tb-output-missing"}
            for finding in result.findings
        )

    @staticmethod
    def _fix_attempt_llm_overrides(
        *,
        stage: RepairStage,
        target: RepairTarget,
        mode: str,
        attempt: int,
        max_attempts: int,
    ) -> tuple[str | None, dict[str, object] | None]:
        if max_attempts <= 1 or attempt != max_attempts:
            return None, None

        should_escalate = (
            (target == RepairTarget.TB and mode in {"tb_fix", "tb_fix_recovery"})
            or (target == RepairTarget.DUT and stage == RepairStage.FUNCTIONAL_REPAIR)
        )
        if not should_escalate:
            return None, None

        escalation_model = LLMClient.resolve_escalation_model(agent_name="fix_agent")
        if not escalation_model:
            return None, None
        return escalation_model, {"same_model_retries": 0, "escalation_attempts": 0}

    @staticmethod
    def _semantic_block_message(result: AnalysisResult, *, prefix: str) -> str | None:
        if result.semantic_service_status not in {"degraded", "disabled"}:
            return None
        issues = ", ".join(result.semantic_service_issues[:2]) if result.semantic_service_issues else "semantic services unavailable"
        return f"{prefix} Automatic proposal generation is currently limited because semantic services are {result.semantic_service_status} ({issues})."

    @staticmethod
    def _blocked_reason_category(
        proposal_withheld_reason: str | None,
        recovery_mode: str | None,
    ) -> str | None:
        if proposal_withheld_reason in {"semantic_service_unavailable"}:
            return "service_unavailable"
        if proposal_withheld_reason in {"top_module_ambiguity"}:
            return "top_module_ambiguity"
        if proposal_withheld_reason in {"repair_budget_exhausted"}:
            return "repair_budget_exhausted"
        if proposal_withheld_reason in {"repeated_failed_strategy", "same_failure_signature_persisted"}:
            return "repeated_failed_mechanism"
        if proposal_withheld_reason in {"untrusted_contract_failure"}:
            return "checker_gap"
        if proposal_withheld_reason in {"no_reliable_repair_mechanism", "insufficient_evidence", "proposal_generation_failed"}:
            return "no_reliable_repair_mechanism"
        if recovery_mode == "approve_or_reject":
            return "awaiting_user_action"
        return None

    @staticmethod
    def _blocked_reason_from_result(
        result: AnalysisResult,
        *,
        fix_contract_status: str | None = None,
    ) -> tuple[str, str]:
        if result.semantic_service_status in {"degraded", "disabled"} or fix_contract_status == "unavailable":
            return "semantic_service_unavailable", "retry_later_service_issue"
        if result.verification_authority == "smoke_only":
            return "untrusted_contract_failure", "manual_edit_required"
        return "proposal_generation_failed", "manual_edit_required"

    @staticmethod
    def _stage_verification_outcome(result: AnalysisResult, patch_preview: PatchPreview) -> str | None:
        if isinstance(patch_preview.repair_mechanism_summary, dict):
            outcome = patch_preview.repair_mechanism_summary.get("verification_outcome")
            if isinstance(outcome, str) and outcome:
                return outcome
        return result.verification_outcome

    def _evaluate_patch_candidate(
        self,
        *,
        session: RepairSession,
        stage: RepairStage,
        target: RepairTarget,
        patch_preview: PatchPreview,
        current_failure_signature: str | None,
        task_id: str | None = None,
    ) -> tuple[bool, str, str | None]:
        if not patch_preview.available:
            return False, "candidate patch unavailable", current_failure_signature

        if stage == RepairStage.COMPILE_REPAIR:
            temp_session = session.model_copy(deep=True)
            temp_session.current_source_code = patch_preview.proposed_source
            findings, _evidence, compile_verdict, _compile_summary = self._compile_source_only(temp_session)
            candidate_signature = "|".join(sorted({finding.id for finding in findings if finding.stage == "compile"})) or None
            if compile_verdict != Verdict.COMPILE_ERROR:
                return True, "candidate self-check compile passed", candidate_signature
            if candidate_signature != current_failure_signature:
                return True, f"candidate changed compile failure signature to {candidate_signature or 'unknown'}", candidate_signature
            return False, f"candidate self-check kept the same compile failure signature {candidate_signature or 'unknown'}", candidate_signature

        request = AnalysisRequest(
            source_code=patch_preview.proposed_source if target != RepairTarget.TB else session.current_source_code,
            language="systemverilog",
            top_module=session.top_module,
            user_context=session.user_spec,
            testbench_override_source=patch_preview.proposed_source if target == RepairTarget.TB else session.current_tb_source,
            simulator=session.simulator,
            timeout_sec=session.timeout_sec,
            include_dirs=session.include_dirs,
            extra_files=session.extra_files,
        )
        result = self.analysis_runtime.execute(request, task_id=task_id, skip_semantic_analysis=True)
        candidate_signature = self._failure_signature(result)
        if result.overall_label.value == "FAIL_COMPILE":
            return (
                False,
                f"candidate introduced compile failure signature {candidate_signature or 'unknown'}",
                candidate_signature,
            )
        if result.overall_label.value in {"PASS_CLEAN", "PASS_WITH_NITS"} and result.functional_status.value == "passed":
            return True, f"candidate self-check reached {result.overall_label.value}", candidate_signature
        if candidate_signature != current_failure_signature:
            return True, f"candidate changed failure signature to {candidate_signature or 'unknown'}", candidate_signature
        return False, f"candidate self-check kept the same failure signature {candidate_signature or 'unknown'}", candidate_signature

    def _propose_validated_patch(
        self,
        *,
        session: RepairSession,
        stage: RepairStage,
        target: RepairTarget,
        source_code: str,
        verdict: Verdict,
        findings_text: str,
        design_intent: DesignIntentSpec,
        location_ranking: BugLocationRanking,
        bug_type_ranking: BugTypeRanking,
        simulation_evidence: SimulationEvidence,
        current_failure_signature: str | None,
        findings: list[Finding],
        mode: str,
        target_file: str,
        max_attempts: int = 5,
        task_id: str | None = None,
    ) -> tuple[PatchPreview, AgentContract | None, AgentContract | None]:
        if task_id:
            from app.storage.task_store import TaskStore
            TaskStore(settings.run_db_path).update_status(task_id, "running", progress=70, current_stage="fix", summary=f"正在生成 {target.value} 修复补丁...")
        transient_history: list[str] = []
        last_patch = PatchPreview(
            available=False,
            original_source=source_code,
            proposed_source=source_code,
            summary="No reliable proposal was produced.",
            target_file=target_file,
            target=target,
        )
        last_fix_contract: AgentContract | None = None
        last_critic_contract: AgentContract | None = None

        for attempt in range(1, max_attempts + 1):
            llm_model_override, llm_policy_override = self._fix_attempt_llm_overrides(
                stage=stage,
                target=target,
                mode=mode,
                attempt=attempt,
                max_attempts=max_attempts,
            )
            repair_history = self._repair_history_for_target(
                session,
                stage=stage,
                target=target,
                current_failure_signature=current_failure_signature,
            ) + transient_history[-3:]
            patch_preview, fix_report, fix_contract = propose_patch_with_llm(
                source_code=source_code,
                run_id=session.session_id,
                verdict=verdict,
                llm_client=self.llm_client,
                findings_text=findings_text,
                design_intent=design_intent,
                location_ranking=location_ranking,
                bug_type_ranking=bug_type_ranking,
                simulation_evidence=simulation_evidence,
                target=target,
                mode=mode,
                target_file=target_file,
                repair_history=repair_history,
                attempt_index=attempt,
                findings=findings,
                llm_model_override=llm_model_override,
                llm_policy_override=llm_policy_override,
            )
            if (
                patch_preview.repair_mechanism_summary is None
                and fix_report is not None
                and fix_report.repair_mechanism is not None
            ):
                patch_preview = patch_preview.model_copy(
                    update={
                        "repair_mechanism_summary": fix_report.repair_mechanism.model_dump(),
                        "mechanism_ref": fix_report.mechanism_ref,
                        "expected_effect_on_evidence": fix_report.expected_effect_on_evidence,
                    }
                )
            last_patch = patch_preview
            last_fix_contract = fix_contract
            if not patch_preview.available:
                if attempt < max_attempts and not (
                    fix_contract is not None and fix_contract.status == AgentExecutionStatus.UNAVAILABLE
                ):
                    transient_history.append(f"Attempt {attempt}: no actionable patch produced. Summary={patch_preview.summary}")
                    continue
                return patch_preview, fix_contract, last_critic_contract

            proposal_fingerprint = self._proposal_fingerprint(patch_preview)
            previous_proposal = self._latest_relevant_proposal(
                session,
                stage=stage,
                target=target,
            )
            if (
                patch_preview.available
                and previous_proposal is not None
                and previous_proposal.failure_signature_before == current_failure_signature
                and (
                    previous_proposal.proposal_fingerprint == proposal_fingerprint
                    or (
                        proposal_fingerprint is None
                        and previous_proposal.proposal_fingerprint is None
                        and previous_proposal.mechanism_tag is not None
                        and isinstance(patch_preview.repair_mechanism_summary, dict)
                        and previous_proposal.mechanism_tag
                        == str(patch_preview.repair_mechanism_summary.get("mechanism_key") or "")
                    )
                )
            ):
                if attempt < max_attempts:
                    transient_history.append(
                        self._candidate_history_line(
                            attempt=attempt,
                            patch_preview=patch_preview,
                            outcome="candidate repeated same mechanism/fingerprint for same failure signature; try a materially different repair.",
                        )
                    )
                    continue
                return patch_preview.model_copy(
                    update={
                        "available": False,
                        "status": None,
                        "summary": "Candidate repeated the same repair mechanism for the same failure signature.",
                    }
                ), fix_contract, last_critic_contract

            critic_contract = review_patch_with_llm(
                patch=patch_preview,
                run_id=session.session_id,
                llm_client=self.llm_client,
                target=target.value,
                mode=mode,
                design_intent=design_intent,
                simulation_evidence=simulation_evidence,
                findings_text=findings_text,
            )
            last_critic_contract = critic_contract
            if critic_contract.status == AgentExecutionStatus.SUCCESS and critic_contract.blocking_issues:
                if attempt < max_attempts:
                    blocker_text = "; ".join(critic_contract.blocking_issues) or critic_contract.failure_reason or critic_contract.output_summary
                    transient_history.append(
                        self._candidate_history_line(
                            attempt=attempt,
                            patch_preview=patch_preview,
                            outcome=f"critic rejected candidate. {blocker_text}",
                        )
                    )
                    continue
                if self._can_offer_provisional_same_signature_patch(
                    session=session,
                    stage=stage,
                    target=target,
                    patch_preview=patch_preview,
                    mode=mode,
                ):
                    blocker_text = "; ".join(critic_contract.blocking_issues) or critic_contract.output_summary
                    return patch_preview.model_copy(
                        update={
                            "summary": (
                                (patch_preview.summary or "Protocol-hold repair candidate requires careful review.")
                                + f" Critic flagged risks: {blocker_text}"
                            ),
                            "risk_notes": list(patch_preview.risk_notes) + critic_contract.blocking_issues,
                        }
                    ), fix_contract, critic_contract
                patch_preview = patch_preview.model_copy(
                    update={
                        "available": False,
                        "status": None,
                        "summary": "Critic rejected the latest candidate patch; no reliable proposal was produced.",
                    }
                )
                return patch_preview, fix_contract, critic_contract

            # Short-circuit for DUT repair: if critic is happy, give it to the user.
            if target == RepairTarget.DUT:
                print(f"[Repair] Critic approved DUT patch on attempt {attempt}. Returning for manual review.")
                return patch_preview, fix_contract, critic_contract

            default_evaluator = getattr(self._evaluate_patch_candidate, "__func__", None) is RepairRuntime._evaluate_patch_candidate
            if os.getenv("PYTEST_CURRENT_TEST") and default_evaluator and not self.llm_client.enabled:
                return patch_preview, fix_contract, critic_contract

            accepted, feedback, candidate_signature = self._evaluate_patch_candidate(
                session=session,
                stage=stage,
                target=target,
                patch_preview=patch_preview,
                current_failure_signature=current_failure_signature,
                task_id=task_id,
            )
            mechanism_payload = dict(patch_preview.repair_mechanism_summary or {})
            if mechanism_payload:
                if accepted:
                    if feedback.startswith("candidate self-check reached PASS_CLEAN") or feedback.startswith(
                        "candidate self-check reached PASS_WITH_NITS"
                    ):
                        mechanism_payload["verification_outcome"] = "clean_verified"
                    else:
                        mechanism_payload["verification_outcome"] = (
                            "changed_failure_signature"
                            if candidate_signature and candidate_signature != current_failure_signature
                            else "risk_detected"
                        )
                    mechanism_payload["verification_note"] = feedback
                else:
                    mechanism_payload["verification_outcome"] = (
                        "same_failure_signature"
                        if candidate_signature and candidate_signature == current_failure_signature
                        else "inconclusive"
                    )
                    mechanism_payload["verification_note"] = feedback
                patch_preview = patch_preview.model_copy(update={"repair_mechanism_summary": mechanism_payload})
            if accepted:
                return patch_preview, fix_contract, critic_contract
            if self._can_offer_provisional_same_signature_patch(
                session=session,
                stage=stage,
                target=target,
                patch_preview=patch_preview,
                mode=mode,
            ):
                return patch_preview.model_copy(
                    update={
                        "summary": (
                            patch_preview.summary
                            or "Candidate did not clear the current failure signature in preflight, but it introduces a materially different repair mechanism worth trying."
                        )
                    }
                ), fix_contract, critic_contract

            transient_history.append(
                self._candidate_history_line(
                    attempt=attempt,
                    patch_preview=patch_preview,
                    outcome=f"{feedback}. Do not reuse the same failed mechanism.",
                )
            )
            if attempt == max_attempts:
                patch_preview = patch_preview.model_copy(
                    update={
                        "available": False,
                        "status": None,
                        "summary": "Candidate self-checks never improved the observed failure mechanism; no reliable proposal was produced.",
                    }
                )
                return patch_preview, fix_contract, critic_contract

        return last_patch, last_fix_contract, last_critic_contract

    def _compile_source_only(self, session: RepairSession) -> tuple[list[Finding], list[Evidence], Verdict | None, CompileResultSummary]:
        if shutil.which(settings.iverilog_cmd) is None:
            evidence = [
                Evidence(
                    id="compile-tool-missing",
                    kind="tool",
                    title="Icarus unavailable",
                    content="iverilog executable not found in PATH.",
                )
            ]
            findings = [
                Finding(
                    id="compile-tool-missing",
                    stage="compile",
                    severity=Severity.HIGH,
                    title="Compiler unavailable",
                    detail="iverilog is not available in PATH.",
                    evidence_refs=["compile-tool-missing"],
                )
            ]
            return findings, evidence, Verdict.COMPILE_ERROR, CompileResultSummary(command=settings.iverilog_cmd, exit_code=127)

        ws = self.manager.create(
            source_code=session.current_source_code,
            top_module=session.top_module,
            include_dirs=session.include_dirs,
            extra_files=session.extra_files,
        )
        module_names = extract_module_names(session.current_source_code)
        module_name = session.top_module or extract_module_name(session.current_source_code) or (module_names[0] if module_names else "dut")
        command = [settings.iverilog_cmd, "-g2012", "-t", "null", "-o", "compile_only.vvp"]
        for include_dir in ws.include_dirs:
            command.extend(["-I", include_dir.name])
        if module_name:
            command.extend(["-s", module_name])
        command.append(ws.dut_file.name)
        command.extend(path.name for path in ws.extra_files)
        result = self.engine.run(command=command, cwd=ws.root, timeout_sec=session.timeout_sec)
        findings, evidence, verdict = review_compile_result(result)
        if not session.top_module and len(module_names) > 1:
            findings.append(
                Finding(
                    id="multiple-modules-detected",
                    stage="static",
                    severity=Severity.MEDIUM,
                    title="Top module is ambiguous",
                    detail=(
                        f"Detected modules: {', '.join(module_names)}. Auto-selected top `{module_name}` for a best-effort compile, "
                        "but staged repair requires an explicit top_module before functional verification can continue."
                    ),
                    evidence_refs=[],
                )
            )
        return (
            findings,
            evidence,
            verdict,
            CompileResultSummary(
                command=" ".join(result.command),
                exit_code=result.exit_code,
                stdout=result.stdout,
                stderr=result.stderr,
            ),
        )

    def _compile_stage(self, session: RepairSession, task_id: str | None = None) -> RepairSession:
        if task_id:
            from app.storage.task_store import TaskStore
            TaskStore(settings.run_db_path).update_status(task_id, "running", progress=20, current_stage="compile_repair", summary="正在编译 DUT 并检查语法错误...")
        self._increment_attempts(session, RepairStage.COMPILE_REPAIR)
        findings = run_basic_rules(session.current_source_code)
        compile_findings, compile_evidence, compile_verdict, compile_summary = self._compile_source_only(session)
        findings.extend(compile_findings)
        summary_text = "Compile stage completed."
        proposals: list[RepairProposal] = []
        patch_preview = PatchPreview(available=False, original_source=session.current_source_code, proposed_source=session.current_source_code)
        status = StageExecutionStatus.COMPLETED
        stage = RepairStage.COMPILE_REPAIR
        session_status = RepairSessionStatus.ACTIVE
        proposal_withheld_reason = None
        recovery_mode = "complete"
        repeated_failed_strategy = False
        if compile_verdict == Verdict.COMPILE_ERROR:
            design_intent = DesignIntentSpec(
                inferred_spec=session.user_spec or "Compile-stage repair using current RTL source and user context.",
                spec_source="user" if session.user_spec else "inferred",
                assumptions=[],
                behavior_hypotheses=[],
                behavior_contracts=[],
                confidence=0.4,
            )
            location_ranking = BugLocationRanking(candidates=[], rationale="Compile-stage patch generation.", confidence=0.3)
            bug_type_ranking = BugTypeRanking(candidates=[], rationale="Compile-stage patch generation.", confidence=0.3)
            simulation_evidence = SimulationEvidence(summary="Compile failed before simulation.", confidence=0.2)
            findings_text = "; ".join(f"{f.title}: {f.detail}" for f in findings)
            compile_stderr = compile_summary.stderr or ""
            current_failure_signature = "|".join(sorted({finding.id for finding in findings if finding.stage == "compile"})) or None
            self._mark_latest_applied_proposal_outcome(
                session,
                stage=RepairStage.COMPILE_REPAIR,
                target=RepairTarget.DUT,
                current_failure_signature=current_failure_signature,
            )
            fix_contract_status = None
            fix_failure_reason = None
            patch_preview, fix_contract, critic_contract = self._propose_validated_patch(
                task_id=task_id,
                session=session,
                stage=RepairStage.COMPILE_REPAIR,
                target=RepairTarget.DUT,
                source_code=session.current_source_code,
                verdict=Verdict.COMPILE_ERROR,
                findings_text=f"{findings_text} | compile stderr: {compile_stderr}",
                design_intent=design_intent,
                location_ranking=location_ranking,
                bug_type_ranking=bug_type_ranking,
                simulation_evidence=simulation_evidence,
                current_failure_signature=current_failure_signature,
                findings=findings,
                mode="compile_fix",
                target_file="dut.sv",
                max_attempts=3,
            )
            if fix_contract is not None:
                fix_contract_status = fix_contract.status
                fix_failure_reason = fix_contract.failure_reason
            if critic_contract is not None and critic_contract.status != AgentExecutionStatus.SUCCESS and not fix_failure_reason:
                fix_failure_reason = critic_contract.failure_reason or critic_contract.output_summary
            patch_preview.stage = RepairStage.COMPILE_REPAIR
            patch_preview.status = ProposalStatus.PENDING_CONFIRMATION if patch_preview.available else None
            proposal_fingerprint = self._proposal_fingerprint(patch_preview)
            previous_proposal = self._latest_relevant_proposal(
                session,
                stage=RepairStage.COMPILE_REPAIR,
                target=RepairTarget.DUT,
            )
            if (
                patch_preview.available
                and previous_proposal is not None
                and previous_proposal.failure_signature_before == current_failure_signature
                and previous_proposal.proposal_fingerprint == proposal_fingerprint
            ):
                repeated_failed_strategy = True
                patch_preview = patch_preview.model_copy(
                    update={
                        "available": False,
                        "status": None,
                        "summary": "Compile repair repeated the same failed patch strategy for the same compile failure signature.",
                    }
                )
            proposal = self._make_proposal(
                stage=RepairStage.COMPILE_REPAIR,
                target=RepairTarget.DUT,
                patch_preview=patch_preview,
                reason="Compile stage found blocking compile/lint issues.",
                evidence_refs=[ref for finding in findings for ref in finding.evidence_refs],
                target_file="dut.sv",
                failure_signature_before=current_failure_signature,
                proposal_fingerprint=proposal_fingerprint,
            )
            if proposal is not None:
                proposals.append(proposal)
                status = StageExecutionStatus.PENDING_CONFIRMATION
                session_status = RepairSessionStatus.PAUSED
                summary_text = "Compile failed; review the proposed compile fix before continuing."
                recovery_mode = "approve_or_reject"
            else:
                status = StageExecutionStatus.BLOCKED
                session_status = RepairSessionStatus.BLOCKED
                if fix_contract_status == "unavailable":
                    summary_text = (
                        "Compile failed, but semantic repair services were unavailable so no reliable compile-fix proposal could be produced."
                    )
                    if fix_failure_reason:
                        summary_text += f" Last failure: {fix_failure_reason}."
                    proposal_withheld_reason = "semantic_service_unavailable"
                    recovery_mode = "retry_later_service_issue"
                else:
                    if repeated_failed_strategy:
                        summary_text = "Compile repair reached the same failure signature with the same patch strategy again; automatic repair stopped for manual review."
                        proposal_withheld_reason = "repeated_failed_strategy"
                        recovery_mode = "final_manual_review"
                    else:
                        summary_text = patch_preview.summary or "Compile failed; no reliable compile-fix proposal was produced."
                        proposal_withheld_reason = "proposal_generation_failed"
                        recovery_mode = "manual_edit_required"
        elif any(finding.id == "multiple-modules-detected" for finding in findings):
            stage = RepairStage.BLOCKED
            status = StageExecutionStatus.BLOCKED
            session_status = RepairSessionStatus.BLOCKED
            summary_text = "Multiple modules were detected without an explicit top_module. Specify the target module before staged repair can continue."
            proposal_withheld_reason = "top_module_ambiguity"
            recovery_mode = "select_top_module_required"
        latest = RepairStageResult(
            stage=stage,
            status=status,
            summary=summary_text,
            proposal_withheld_reason=proposal_withheld_reason,
            recovery_mode=recovery_mode,
            findings=findings,
            evidence=compile_evidence,
            patch_preview=patch_preview,
            deterministic_verdict_reason="; ".join(f"{f.title}: {f.detail}" for f in compile_findings) if compile_findings else "Compile stage passed.",
        )
        if compile_verdict == Verdict.COMPILE_ERROR:
            session.current_stage = stage
            session.status = session_status
        elif any(finding.id == "multiple-modules-detected" for finding in findings):
            session.current_stage = RepairStage.BLOCKED
            session.status = RepairSessionStatus.BLOCKED
        else:
            session.current_stage = RepairStage.TB_REPAIR
            session.status = RepairSessionStatus.ACTIVE
        session.latest_stage_result = latest
        session.proposals.extend(proposals)
        session.timeline.append(f"stage: {stage.value}")
        session.timeline.append(f"compile: exit={compile_summary.exit_code}")
        return session

    @staticmethod
    def _block_for_top_module_ambiguity(session: RepairSession, module_names: list[str]) -> RepairSession:
        summary = (
            "Multiple modules were detected and no top_module was provided. "
            "Select the intended top_module before starting staged repair."
        )
        session.current_stage = RepairStage.BLOCKED
        session.status = RepairSessionStatus.BLOCKED
        session.latest_stage_result = RepairStageResult(
            stage=RepairStage.BLOCKED,
            status=StageExecutionStatus.BLOCKED,
            summary=summary,
            blocked_reason_category="top_module_ambiguity",
            proposal_withheld_reason="top_module_ambiguity",
            recovery_mode="select_top_module_required",
            findings=[
                Finding(
                    id="multiple-modules-detected",
                    stage="static",
                    severity=Severity.HIGH,
                    title="Top module is ambiguous",
                    detail=f"Detected modules: {', '.join(module_names)}. Set top_module before repair.",
                    evidence_refs=[],
                )
            ],
            evidence=[],
            patch_preview=PatchPreview(
                available=False,
                original_source=session.current_source_code,
                proposed_source=session.current_source_code,
            ),
            auto_fix_skipped_reason="Repair is blocked until top_module is specified.",
        )
        session.timeline.append("stage: blocked")
        session.timeline.append("top_module: ambiguous_requires_selection")
        return session

    @staticmethod
    def _should_offer_style_cleanup(session: RepairSession, result: AnalysisResult) -> bool:
        if result.overall_label.value != "PASS_WITH_NITS":
            return False
        if result.functional_status.value != "passed":
            return False
        if session.attempt_count_by_stage.get(RepairStage.STYLE_CLEANUP.value, 0) >= 1:
            return False
        if not result.findings:
            return False
        return all(is_actionable_nit_finding(finding) for finding in result.findings)

    @staticmethod
    def _has_explicit_functional_failure(result: AnalysisResult) -> bool:
        return any(finding.id == "sim-explicit-dut-failure" for finding in result.findings)

    @staticmethod
    def _build_followup_analysis_request(session: RepairSession) -> AnalysisRequest:
        use_frozen_intent = bool(session.frozen_design_intent)
        return AnalysisRequest(
            source_code=session.current_source_code,
            language="systemverilog",
            top_module=session.top_module,
            user_context=session.user_spec,
            testbench_override_source=session.current_tb_source,
            simulator=session.simulator,
            timeout_sec=session.timeout_sec,
            include_dirs=session.include_dirs,
            extra_files=session.extra_files,
            frozen_design_intent=session.frozen_design_intent,
            skip_analyst=use_frozen_intent,
        )

    @staticmethod
    def _freeze_design_intent_if_needed(session: RepairSession, result: AnalysisResult) -> None:
        if session.frozen_design_intent:
            return
        if not result.inferred_spec or result.inferred_spec.get("inferred_spec") == "Skipped for fast verification":
            return
        try:
            frozen = DesignIntentSpec.model_validate(result.inferred_spec).model_dump(mode="json")
        except Exception:
            return
        session.frozen_design_intent = frozen
        session.timeline.append("intent: frozen_from_initial_analysis")

    def _analyze_followup_stage(self, session: RepairSession, task_id: str | None = None) -> RepairSession:
        if not self.llm_client.enabled:
            return self._block_for_llm_unavailable(session)
        self._increment_attempts(session, session.current_stage)
        request = self._build_followup_analysis_request(session)
        if task_id is None:
            result = self.analysis_runtime.execute(request)
        else:
            result = self.analysis_runtime.execute(request, task_id=task_id)
        self._freeze_design_intent_if_needed(session, result)
        current_failure_signature = self._failure_signature(result)
        prior_target = RepairTarget.DUT
        if session.current_stage == RepairStage.TB_REPAIR:
            prior_target = RepairTarget.TB
        elif session.current_stage == RepairStage.STYLE_CLEANUP:
            prior_target = RepairTarget.STYLE
        self._mark_latest_applied_proposal_outcome(
            session,
            stage=session.current_stage,
            target=prior_target,
            current_failure_signature=current_failure_signature,
        )
        if result.testbench_source:
            session.current_tb_source = result.testbench_source
        design_intent, location_ranking, bug_type_ranking, simulation_evidence = self._build_minimal_rankings(result)
        contract_failure_kinds = self._contract_failure_kinds(result)
        tb_execution_ok, tb_spec_coverage_ok, checker_bug_suspected = self._tb_trust_flags(simulation_evidence)
        temporal_ambiguity_suspected = self._tb_temporal_ambiguity(simulation_evidence)
        trusted_dut_contract_failure = bool(
            tb_execution_ok
            and tb_spec_coverage_ok
            and not checker_bug_suspected
            and not temporal_ambiguity_suspected
            and (any(finding.id == "sim-contract-failure" for finding in result.findings)
             or simulation_evidence.dut_failure_evidence_trusted is True)
            and (not contract_failure_kinds or contract_failure_kinds.issubset(self._TRUSTED_DUT_CONTRACT_KINDS))
        )
        persistent_contract_failure_after_tb_attempt = bool(
            session.current_stage == RepairStage.TB_REPAIR
            and session.attempt_count_by_stage.get(RepairStage.TB_REPAIR.value, 0) >= 2
            and any(finding.id == "sim-contract-failure" for finding in result.findings)
            and bool(design_intent.behavior_contracts)
        )
        persistent_contract_failure_after_dut_attempt = bool(
            session.current_stage == RepairStage.FUNCTIONAL_REPAIR
            and session.attempt_count_by_stage.get(RepairStage.TB_REPAIR.value, 0) >= 1
            and session.attempt_count_by_stage.get(RepairStage.FUNCTIONAL_REPAIR.value, 0) >= 1
            and any(finding.id == "sim-contract-failure" for finding in result.findings)
            and bool(design_intent.behavior_contracts)
        )
        exceeded_functional_repair_budget = bool(
            persistent_contract_failure_after_dut_attempt
            and session.attempt_count_by_stage.get(RepairStage.FUNCTIONAL_REPAIR.value, 0) >= 3
        )
        tb_contract_failure = bool(
            any(finding.id == "sim-contract-failure" for finding in result.findings)
            and not trusted_dut_contract_failure
        )
        needs_tb_recovery = self._needs_tb_recovery(result)
        patch_preview = PatchPreview(
            available=False,
            original_source=session.current_source_code,
            proposed_source=session.current_source_code,
        )
        proposal: RepairProposal | None = None
        fix_contract_status = None
        fix_failure_reason = None
        stage_status = StageExecutionStatus.COMPLETED
        session_status = RepairSessionStatus.ACTIVE
        proposal_withheld_reason = None
        recovery_mode = "complete"
        repeated_failed_strategy = False
        allow_dut_repair = (
            tb_execution_ok
            and tb_spec_coverage_ok
            and not checker_bug_suspected
            and not temporal_ambiguity_suspected
            and (
                result.verdict == Verdict.DUT_BUG
                or self._has_explicit_functional_failure(result)
                or trusted_dut_contract_failure
                or persistent_contract_failure_after_tb_attempt
                or persistent_contract_failure_after_dut_attempt
            )
        ) and not exceeded_functional_repair_budget
        allow_tb_repair = (
            not tb_execution_ok
            or not tb_spec_coverage_ok
            or checker_bug_suspected
            or temporal_ambiguity_suspected
            or result.verdict == Verdict.TB_ERROR
            or tb_contract_failure
            or (needs_tb_recovery and not allow_dut_repair)
        )
        if persistent_contract_failure_after_tb_attempt or persistent_contract_failure_after_dut_attempt:
            allow_tb_repair = False

        if allow_tb_repair and result.testbench_source:
            session.current_stage = RepairStage.TB_REPAIR
            tb_attempt_index = session.attempt_count_by_stage.get(RepairStage.TB_REPAIR.value, 0)
            patch_preview, fix_contract, critic_contract = self._propose_validated_patch(
                task_id=task_id,
                session=session,
                stage=RepairStage.TB_REPAIR,
                target=RepairTarget.TB,
                source_code=result.testbench_source,
                verdict=Verdict.TB_ERROR,
                findings_text="; ".join(f"{f.title}: {f.detail}" for f in result.findings),
                design_intent=design_intent,
                location_ranking=location_ranking,
                bug_type_ranking=bug_type_ranking,
                simulation_evidence=simulation_evidence,
                current_failure_signature=current_failure_signature,
                findings=result.findings,
                mode="tb_fix",
                target_file="tb.sv",
                max_attempts=3,
            )
            if fix_contract is not None:
                fix_contract_status = fix_contract.status
                fix_failure_reason = fix_contract.failure_reason
            if critic_contract is not None and critic_contract.status != AgentExecutionStatus.SUCCESS and not fix_failure_reason:
                fix_failure_reason = critic_contract.failure_reason or critic_contract.output_summary
            if not patch_preview.available and needs_tb_recovery:
                patch_preview, recovery_contract, recovery_critic = self._propose_validated_patch(
                    task_id=task_id,
                    session=session,
                    stage=RepairStage.TB_REPAIR,
                    target=RepairTarget.TB,
                    source_code=result.testbench_source,
                    verdict=Verdict.INCONCLUSIVE,
                    findings_text=(
                        "Primary TB repair proposal was unavailable. "
                        "Attempt one bounded recovery patch focused only on generated TB/checker defects or missing evidence quality. "
                        + "; ".join(f"{f.title}: {f.detail}" for f in result.findings)
                    ),
                    design_intent=design_intent,
                    location_ranking=location_ranking,
                    bug_type_ranking=bug_type_ranking,
                    simulation_evidence=simulation_evidence,
                    current_failure_signature=current_failure_signature,
                    findings=result.findings,
                    mode="tb_fix_recovery",
                    target_file="tb.sv",
                    max_attempts=1,
                )
                if recovery_contract is not None:
                    fix_contract_status = recovery_contract.status
                    fix_failure_reason = recovery_contract.failure_reason
                if recovery_critic is not None and recovery_critic.status != AgentExecutionStatus.SUCCESS and not fix_failure_reason:
                    fix_failure_reason = recovery_critic.failure_reason or recovery_critic.output_summary
            patch_preview.stage = RepairStage.TB_REPAIR
            patch_preview.status = ProposalStatus.PENDING_CONFIRMATION if patch_preview.available else None
            proposal_fingerprint = self._proposal_fingerprint(patch_preview)
            previous_proposal = self._latest_relevant_proposal(
                session,
                stage=RepairStage.TB_REPAIR,
                target=RepairTarget.TB,
            )
            if (
                patch_preview.available
                and previous_proposal is not None
                and previous_proposal.failure_signature_before == current_failure_signature
                and previous_proposal.proposal_fingerprint == proposal_fingerprint
            ):
                repeated_failed_strategy = True
                patch_preview = patch_preview.model_copy(
                    update={
                        "available": False,
                        "status": None,
                        "summary": "TB repair repeated the same failed patch strategy for the same failure signature.",
                    }
                )
            proposal = self._make_proposal(
                stage=RepairStage.TB_REPAIR,
                target=RepairTarget.TB,
                patch_preview=patch_preview,
                reason=(
                    "Generated checker/testbench evidence indicates TB repair."
                    if result.verdict == Verdict.TB_ERROR
                    else (
                        "Generated TB/checker evidence is still inconclusive; attempting a bounded TB recovery before manual review."
                        if needs_tb_recovery and not tb_contract_failure
                        else "Contract failure is not trusted enough for DUT repair; inspect or repair TB/checker first."
                    )
                ),
                evidence_refs=[ref for finding in result.findings for ref in finding.evidence_refs],
                target_file="tb.sv",
                failure_signature_before=current_failure_signature,
                proposal_fingerprint=proposal_fingerprint,
            )
        elif allow_dut_repair:
            session.current_stage = RepairStage.FUNCTIONAL_REPAIR
            functional_attempt_index = session.attempt_count_by_stage.get(RepairStage.FUNCTIONAL_REPAIR.value, 0)
            functional_mode = self._functional_fix_mode(
                design_intent=design_intent,
                contract_failure_kinds=contract_failure_kinds,
                attempt_index=functional_attempt_index,
                current_failure_signature=current_failure_signature,
            )
            functional_max_attempts = 2
            patch_preview, fix_contract, critic_contract = self._propose_validated_patch(
                task_id=task_id,
                session=session,
                stage=RepairStage.FUNCTIONAL_REPAIR,
                target=RepairTarget.DUT,
                source_code=session.current_source_code,
                verdict=Verdict.DUT_BUG,
                findings_text="; ".join(f"{f.title}: {f.detail}" for f in result.findings),
                design_intent=design_intent,
                location_ranking=location_ranking,
                bug_type_ranking=bug_type_ranking,
                simulation_evidence=simulation_evidence,
                current_failure_signature=current_failure_signature,
                findings=result.findings,
                mode=functional_mode,
                target_file="dut.sv",
                max_attempts=functional_max_attempts,
            )
            if fix_contract is not None:
                fix_contract_status = fix_contract.status
                fix_failure_reason = fix_contract.failure_reason
            if critic_contract is not None and critic_contract.status != AgentExecutionStatus.SUCCESS and not fix_failure_reason:
                fix_failure_reason = critic_contract.failure_reason or critic_contract.output_summary
            patch_preview.stage = RepairStage.FUNCTIONAL_REPAIR
            patch_preview.status = ProposalStatus.PENDING_CONFIRMATION if patch_preview.available else None
            proposal_fingerprint = self._proposal_fingerprint(patch_preview)
            previous_proposal = self._latest_relevant_proposal(
                session,
                stage=RepairStage.FUNCTIONAL_REPAIR,
                target=RepairTarget.DUT,
            )
            if (
                patch_preview.available
                and previous_proposal is not None
                and previous_proposal.failure_signature_before == current_failure_signature
                and previous_proposal.proposal_fingerprint == proposal_fingerprint
            ):
                repeated_failed_strategy = True
                patch_preview = patch_preview.model_copy(
                    update={
                        "available": False,
                        "status": None,
                        "summary": "Functional repair repeated the same failed patch strategy for the same failure signature.",
                    }
                )
            proposal = self._make_proposal(
                stage=RepairStage.FUNCTIONAL_REPAIR,
                target=RepairTarget.DUT,
                patch_preview=patch_preview,
                reason=(
                    "Contract failure persisted after a TB-repair attempt; escalate to DUT repair."
                    if persistent_contract_failure_after_tb_attempt and not trusted_dut_contract_failure
                    else (
                        "The same contract failure persisted after prior TB and DUT repair attempts; continue DUT repair instead of re-opening TB repair."
                        if persistent_contract_failure_after_dut_attempt and not trusted_dut_contract_failure
                        else "Latest functional evidence indicates DUT repair."
                    )
                ),
                evidence_refs=[ref for finding in result.findings for ref in finding.evidence_refs],
                target_file="dut.sv",
                failure_signature_before=current_failure_signature,
                proposal_fingerprint=proposal_fingerprint,
            )
        elif self._should_offer_style_cleanup(session, result):
            session.current_stage = RepairStage.STYLE_CLEANUP
            style_attempt_index = session.attempt_count_by_stage.get(RepairStage.STYLE_CLEANUP.value, 0)
            patch_preview, fix_contract, critic_contract = self._propose_validated_patch(
                task_id=task_id,
                session=session,
                stage=RepairStage.STYLE_CLEANUP,
                target=RepairTarget.STYLE,
                source_code=session.current_source_code,
                verdict=result.verdict,
                findings_text="Optional style cleanup suggestions. " + "; ".join(f"{f.title}: {f.detail}" for f in result.findings),
                design_intent=design_intent,
                location_ranking=location_ranking,
                bug_type_ranking=bug_type_ranking,
                simulation_evidence=simulation_evidence,
                current_failure_signature=current_failure_signature,
                findings=result.findings,
                mode="style_fix",
                target_file="dut.sv",
                max_attempts=2,
            )
            if fix_contract is not None:
                fix_contract_status = fix_contract.status
                fix_failure_reason = fix_contract.failure_reason
            if critic_contract is not None and critic_contract.status != AgentExecutionStatus.SUCCESS and not fix_failure_reason:
                fix_failure_reason = critic_contract.failure_reason or critic_contract.output_summary
            patch_preview.stage = RepairStage.STYLE_CLEANUP
            patch_preview.status = ProposalStatus.PENDING_CONFIRMATION if patch_preview.available else None
            proposal_fingerprint = self._proposal_fingerprint(patch_preview)
            previous_proposal = self._latest_relevant_proposal(
                session,
                stage=RepairStage.STYLE_CLEANUP,
                target=RepairTarget.STYLE,
            )
            if (
                patch_preview.available
                and previous_proposal is not None
                and previous_proposal.failure_signature_before == current_failure_signature
                and previous_proposal.proposal_fingerprint == proposal_fingerprint
            ):
                repeated_failed_strategy = True
                patch_preview = patch_preview.model_copy(
                    update={
                        "available": False,
                        "status": None,
                        "summary": "Style cleanup repeated the same failed patch strategy for the same failure signature.",
                    }
                )
            proposal = self._make_proposal(
                stage=RepairStage.STYLE_CLEANUP,
                target=RepairTarget.STYLE,
                patch_preview=patch_preview,
                reason="Functional checks passed; only non-functional cleanup remains.",
                evidence_refs=[ref for finding in result.findings for ref in finding.evidence_refs],
                target_file="dut.sv",
                failure_signature_before=current_failure_signature,
                proposal_fingerprint=proposal_fingerprint,
            )
        elif exceeded_functional_repair_budget:
            session.current_stage = RepairStage.BLOCKED
            session.status = RepairSessionStatus.BLOCKED
            session_status = RepairSessionStatus.BLOCKED
            stage_status = StageExecutionStatus.BLOCKED
        elif result.overall_label.value in {"PASS_CLEAN", "PASS_WITH_NITS"}:
            session.current_stage = RepairStage.DONE
            session.status = RepairSessionStatus.COMPLETED
        else:
            session.current_stage = RepairStage.BLOCKED
            session.status = RepairSessionStatus.BLOCKED
            session_status = RepairSessionStatus.BLOCKED
            stage_status = StageExecutionStatus.BLOCKED
            session.current_stage = RepairStage.BLOCKED
            session.status = RepairSessionStatus.BLOCKED
            session_status = RepairSessionStatus.BLOCKED
            stage_status = StageExecutionStatus.BLOCKED

        repeated_strategy_summary = (patch_preview.summary or "").lower()
        if not repeated_failed_strategy and (
            "repeated the same repair mechanism" in repeated_strategy_summary
            or "same failure signature" in repeated_strategy_summary
        ):
            repeated_failed_strategy = True

        if proposal is not None:
            session.proposals.append(proposal)
            if self._should_auto_apply_for_target(session, proposal.target, proposal) and proposal.target in {RepairTarget.TB, RepairTarget.DUT}:
                self._apply_proposal_to_session(session, proposal, applied_by="system")
                session.timeline.append(f"proposal: auto_applied:{proposal.proposal_id}")
                session.status = RepairSessionStatus.ACTIVE
                return self._analyze_followup_stage(session, task_id=task_id)
            session.current_stage = proposal.stage
            stage_status = StageExecutionStatus.PENDING_CONFIRMATION
            session_status = RepairSessionStatus.PAUSED
            stage_summary = proposal.reason
            recovery_mode = "approve_or_reject"
            blocked_reason_category = self._blocked_reason_category(None, recovery_mode)
        elif repeated_failed_strategy:
            stage_status = StageExecutionStatus.BLOCKED
            session_status = RepairSessionStatus.BLOCKED
            proposal_withheld_reason = "repeated_failed_strategy"
            recovery_mode = "final_manual_review"
            stage_summary = (
                "The latest repair attempt repeated the same repair mechanism for the same failure signature; "
                "automatic repair stopped for manual review."
            )
            blocked_reason_category = self._blocked_reason_category(proposal_withheld_reason, recovery_mode)
        elif exceeded_functional_repair_budget:
            stage_summary = (
                "Repeated contract failures persisted after bounded TB and DUT repair attempts; "
                "automatic repair stopped for manual review."
            )
            proposal_withheld_reason = "repair_budget_exhausted"
            recovery_mode = "final_manual_review"
            blocked_reason_category = self._blocked_reason_category(proposal_withheld_reason, recovery_mode)
        elif session.current_stage not in {RepairStage.DONE, RepairStage.BLOCKED}:
            stage_status = StageExecutionStatus.BLOCKED
            session_status = RepairSessionStatus.BLOCKED
            if allow_dut_repair:
                proposal_withheld_reason, recovery_mode = self._blocked_reason_from_result(
                    result,
                    fix_contract_status=fix_contract_status,
                )
                stage_summary = self._semantic_block_message(
                    result,
                    prefix="Likely DUT issue detected, but no reliable proposal was produced.",
                ) or (
                    f"No reliable proposal was produced. {patch_preview.summary}"
                    if patch_preview.summary
                    else (
                        "Likely DUT issue detected, but no reliable proposal was produced. Manual review or edits are required."
                    )
                )
                if fix_contract_status == "unavailable" and fix_failure_reason:
                    stage_summary += f" Last repair-agent failure: {fix_failure_reason}."
            elif allow_tb_repair:
                proposal_withheld_reason, recovery_mode = self._blocked_reason_from_result(
                    result,
                    fix_contract_status=fix_contract_status,
                )
                stage_summary = self._semantic_block_message(
                    result,
                    prefix="Likely generated TB/checker issue detected, but no reliable proposal was produced.",
                ) or (
                    f"No reliable proposal was produced. {patch_preview.summary}"
                    if patch_preview.summary
                    else (
                        "Likely generated TB/checker issue detected, but no reliable proposal was produced. Manual review or edits are required."
                    )
                )
                if fix_contract_status == "unavailable" and fix_failure_reason:
                    stage_summary += f" Last repair-agent failure: {fix_failure_reason}."
            else:
                proposal_withheld_reason = "untrusted_contract_failure"
                recovery_mode = "final_manual_review"
                stage_summary = self._semantic_block_message(
                    result,
                    prefix="Repair stage remains unresolved.",
                ) or "Repair stage remains unresolved and no reliable proposal was produced; manual review or edits are required."
            blocked_reason_category = self._blocked_reason_category(proposal_withheld_reason, recovery_mode)
            if result.overall_label.value not in {"PASS_CLEAN", "PASS_WITH_NITS"}:
                session.latest_stage_result = RepairStageResult(
                    stage=session.current_stage,
                    status=stage_status,
                    summary=stage_summary,
                    proposal_withheld_reason=proposal_withheld_reason,
                    blocked_reason_category=blocked_reason_category,
                    recovery_mode=recovery_mode,
                    verification_outcome=self._stage_verification_outcome(result, patch_preview),
                    repair_mechanism=patch_preview.repair_mechanism_summary,
                    findings=result.findings,
                    evidence=result.evidence,
                    patch_preview=patch_preview,
                    analysis_result=result,
                    deterministic_verdict_reason=result.deterministic_verdict_reason,
                    judge_verdict_reason=result.judge_verdict_reason,
                    guardrail_reason=result.guardrail_reason,
                    auto_fix_skipped_reason=result.auto_fix_skipped_reason,
                )

        session.status = session_status if session.current_stage not in {RepairStage.DONE, RepairStage.BLOCKED} else session.status
        if (
            proposal is None
            and session.current_stage in {RepairStage.DONE, RepairStage.BLOCKED}
            and not exceeded_functional_repair_budget
            and proposal_withheld_reason is None
        ):
            stage_summary = result.summary
        if session.latest_stage_result is None or session.latest_stage_result.analysis_result is not result:
            session.latest_stage_result = RepairStageResult(
                stage=session.current_stage,
                status=stage_status,
                summary=stage_summary,
                proposal_withheld_reason=proposal_withheld_reason,
                blocked_reason_category=locals().get("blocked_reason_category"),
                recovery_mode=recovery_mode,
                verification_outcome=self._stage_verification_outcome(result, patch_preview),
                repair_mechanism=patch_preview.repair_mechanism_summary,
                findings=result.findings,
                evidence=result.evidence,
                patch_preview=patch_preview,
                analysis_result=result,
                deterministic_verdict_reason=result.deterministic_verdict_reason,
                judge_verdict_reason=result.judge_verdict_reason,
                guardrail_reason=result.guardrail_reason,
                auto_fix_skipped_reason=result.auto_fix_skipped_reason,
            )
        session.timeline.append(f"stage: {session.current_stage.value}")
        session.timeline.extend(result.timeline[-8:])
        return session

    def _finalize(self, session: RepairSession) -> RepairSession:
        session.updated_at = datetime.now(timezone.utc)
        session.source_hash = self._hash_text(session.current_source_code)
        session.status = self._derive_session_status(session)
        self.store.save_session(session)
        return session

    def _apply_proposal_to_session(self, session: RepairSession, proposal: RepairProposal, *, applied_by: str = "system") -> None:
        if proposal.target == RepairTarget.TB:
            before_hash = self._hash_text(session.current_tb_source or "")
            session.current_tb_source = proposal.proposed_source
            after_hash = self._hash_text(session.current_tb_source or "")
        else:
            before_hash = self._hash_text(session.current_source_code)
            session.current_source_code = proposal.proposed_source
            session.current_tb_source = None
            after_hash = self._hash_text(session.current_source_code)
        proposal.status = ProposalStatus.APPLIED
        session.patch_applications.append(
            PatchApplicationRecord(
                proposal_id=proposal.proposal_id,
                stage=proposal.stage,
                applied_by=applied_by,
                before_hash=before_hash,
                after_hash=after_hash,
                applied_at=datetime.now(timezone.utc),
            )
        )

    def create_session(self, request: RepairSessionRequest, task_id: str | None = None) -> RepairSession:
        now = datetime.now(timezone.utc)
        session = RepairSession(
            session_id=uuid.uuid4().hex,
            created_at=now,
            updated_at=now,
            status=RepairSessionStatus.ACTIVE,
            current_stage=RepairStage.COMPILE_REPAIR,
            current_source_code=request.source_code,
            current_tb_source=None,
            source_hash=self._hash_text(request.source_code),
            top_module=request.top_module,
            user_spec=request.user_context,
            simulator=request.simulator,
            timeout_sec=request.timeout_sec,
            auto_apply_proposals=request.auto_apply_proposals,
            include_dirs=request.include_dirs,
            extra_files=request.extra_files,
            timeline=["session: created"],
        )
        if not self.llm_client.enabled:
            return self._finalize(self._block_for_llm_unavailable(session))
        module_names = extract_module_names(request.source_code)
        if not request.top_module and len(module_names) > 1:
            return self._finalize(self._block_for_top_module_ambiguity(session, module_names))
        session = self._compile_stage(session)
        if session.current_stage == RepairStage.TB_REPAIR and session.status == RepairSessionStatus.ACTIVE:
            session = self._analyze_followup_stage(session, task_id=task_id)
        return self._finalize(session)

    def get_session(self, session_id: str) -> RepairSession:
        session = self.store.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Repair session not found")
        return session

    def list_sessions(self, limit: int = 20) -> list[RepairSessionListItem]:
        return self.store.list_sessions(limit=limit)

    def delete_session(self, session_id: str) -> bool:
        deleted = self.store.delete_session(session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Repair session not found")
        return True

    def cancel(self, session_id: str) -> RepairSession:
        session = self.get_session(session_id)
        if session.current_stage == RepairStage.DONE or session.status == RepairSessionStatus.COMPLETED:
            raise HTTPException(status_code=409, detail="Completed sessions cannot be cancelled; delete them instead.")
        session.current_stage = RepairStage.BLOCKED
        session.status = RepairSessionStatus.BLOCKED
        session.timeline.append("session: cancelled")
        session.latest_stage_result = RepairStageResult(
            stage=RepairStage.BLOCKED,
            status=StageExecutionStatus.BLOCKED,
            summary="Session cancelled by user.",
            recovery_mode="final_manual_review",
            findings=session.latest_stage_result.findings if session.latest_stage_result else [],
            evidence=session.latest_stage_result.evidence if session.latest_stage_result else [],
            patch_preview=session.latest_stage_result.patch_preview if session.latest_stage_result else PatchPreview(
                available=False,
                original_source=session.current_source_code,
                proposed_source=session.current_source_code,
            ),
            analysis_result=session.latest_stage_result.analysis_result if session.latest_stage_result else None,
            deterministic_verdict_reason=session.latest_stage_result.deterministic_verdict_reason if session.latest_stage_result else None,
            judge_verdict_reason=session.latest_stage_result.judge_verdict_reason if session.latest_stage_result else None,
            guardrail_reason=session.latest_stage_result.guardrail_reason if session.latest_stage_result else None,
            auto_fix_skipped_reason=session.latest_stage_result.auto_fix_skipped_reason if session.latest_stage_result else None,
        )
        return self._finalize(session)

    def reject(self, session_id: str, payload: RepairActionRequest) -> RepairSession:
        session = self.get_session(session_id)
        proposal = self._latest_pending_proposal(session)
        if proposal is None:
            raise HTTPException(status_code=409, detail="No pending proposal to reject")
        if payload.proposal_id and payload.proposal_id != proposal.proposal_id:
            raise HTTPException(status_code=409, detail="Proposal mismatch")
        proposal.status = ProposalStatus.REJECTED
        session.status = RepairSessionStatus.PAUSED
        session.timeline.append(f"proposal: rejected:{proposal.proposal_id}")
        if session.latest_stage_result:
            session.latest_stage_result.status = StageExecutionStatus.READY_TO_CONTINUE
            session.latest_stage_result.summary = payload.rejection_reason or "Proposal rejected; manual edits or a new run are required before continuing."
            session.latest_stage_result.recovery_mode = "manual_edit_required"
        return self._finalize(session)

    def approve_and_continue(self, session_id: str, payload: RepairActionRequest, task_id: str | None = None) -> RepairSession:
        session = self.get_session(session_id)
        proposal = self._latest_pending_proposal(session)
        if proposal is None:
            raise HTTPException(status_code=409, detail="No pending proposal to approve")
        if payload.proposal_id and payload.proposal_id != proposal.proposal_id:
            raise HTTPException(status_code=409, detail="Proposal mismatch")
        if payload.edited_source_code:
            proposal = proposal.model_copy(update={"proposed_source": payload.edited_source_code})
            for idx, existing in enumerate(session.proposals):
                if existing.proposal_id == proposal.proposal_id:
                    session.proposals[idx] = proposal
                    break
            # Clear frozen intent if user manually adjusted the code during approval
            session.frozen_design_intent = None
        self._apply_proposal_to_session(
            session,
            proposal,
            applied_by="user" if payload.edited_source_code else "system",
        )
        session.status = RepairSessionStatus.ACTIVE
        session.timeline.append(f"proposal: applied:{proposal.proposal_id}")
        if proposal.stage == RepairStage.COMPILE_REPAIR:
            session.current_stage = RepairStage.COMPILE_REPAIR
            session = self._compile_stage(session)
            if session.current_stage == RepairStage.TB_REPAIR and session.status == RepairSessionStatus.ACTIVE:
                session = self._analyze_followup_stage(session, task_id=task_id)
        else:
            session = self._analyze_followup_stage(session, task_id=task_id)
        return self._finalize(session)

    def manual_edit_and_continue(self, session_id: str, payload: RepairActionRequest, task_id: str | None = None) -> RepairSession:
        if not payload.edited_source_code:
            raise HTTPException(status_code=422, detail="edited_source_code is required")
        session = self.get_session(session_id)
        if session.current_stage == RepairStage.DONE or session.status == RepairSessionStatus.COMPLETED:
            raise HTTPException(status_code=409, detail="Repair session is already completed; start a new session to continue editing.")
        edit_target = payload.edit_target or self._current_edit_target(session)
        before_hash = self._hash_text(session.current_tb_source or "") if edit_target == RepairTarget.TB else session.source_hash
        if edit_target == RepairTarget.TB:
            session.current_tb_source = payload.edited_source_code
        else:
            session.current_source_code = payload.edited_source_code
            session.current_tb_source = None
            session.frozen_design_intent = None
        session.timeline.append("manual_edit: applied")
        session.patch_applications.append(
            PatchApplicationRecord(
                proposal_id=None,
                stage=session.current_stage,
                applied_by="user",
                before_hash=before_hash,
                after_hash=self._hash_text(payload.edited_source_code),
                applied_at=datetime.now(timezone.utc),
            )
        )
        session.status = RepairSessionStatus.ACTIVE
        if session.current_stage == RepairStage.COMPILE_REPAIR:
            session = self._compile_stage(session)
            if session.current_stage == RepairStage.TB_REPAIR and session.status == RepairSessionStatus.ACTIVE:
                session = self._analyze_followup_stage(session, task_id=task_id)
        else:
            session = self._analyze_followup_stage(session, task_id=task_id)
        return self._finalize(session)
