from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.domain.enums import AgentExecutionStatus, AgentRole, Severity, SimulatorKind, Verdict
from app.domain.enums import (
    ExecutionStatus,
    FunctionalStatus,
    OverallLabel,
    ProposalStatus,
    QualityLevel,
    RepairSessionStatus,
    RepairStage,
    RepairTarget,
    RootCause,
    StageExecutionStatus,
)


class Finding(BaseModel):
    id: str
    stage: str
    severity: Severity
    title: str
    detail: str
    line: int | None = None
    module: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)


class Evidence(BaseModel):
    id: str
    kind: str
    title: str
    content: str
    metadata: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class PatchPreview(BaseModel):
    available: bool = False
    summary: str | None = None
    unified_diff: str | None = None
    target_file: str | None = None
    original_source: str | None = None
    proposed_source: str | None = None
    stage: RepairStage | None = None
    target: RepairTarget | None = None
    risk_notes: list[str] = Field(default_factory=list)
    status: ProposalStatus | None = None
    mechanism_ref: str | None = None
    expected_effect_on_evidence: str | None = None
    repair_mechanism_summary: dict[str, Any] | None = None


class AgentContract(BaseModel):
    role: AgentRole
    run_id: str
    input_refs: list[str] = Field(default_factory=list)
    output_ref: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    blocking_issues: list[str] = Field(default_factory=list)
    output_summary: str
    status: AgentExecutionStatus = AgentExecutionStatus.SUCCESS
    model_attempts: list[dict[str, Any]] = Field(default_factory=list)
    failure_reason: str | None = None


class AgentRetryTrace(BaseModel):
    agent_name: str
    status: AgentExecutionStatus
    model_attempts: list[dict[str, Any]] = Field(default_factory=list)
    failure_reason: str | None = None


class CompileResultSummary(BaseModel):
    command: str = ""
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""


class SimulationResultSummary(BaseModel):
    command: str = ""
    exit_code: int | None = None
    timed_out: bool = False
    pass_fail_markers: list[str] = Field(default_factory=list)
    stdout: str = ""
    stderr: str = ""


class RetryRecord(BaseModel):
    attempt: int
    reason: str
    tb_regenerated: bool = False
    verdict_after_attempt: Verdict | None = None


class AnalysisRequest(BaseModel):
    source_code: str = Field(min_length=1)
    language: Literal["verilog", "systemverilog"] = "systemverilog"
    top_module: str | None = None
    user_context: str | None = None
    testbench_override_source: str | None = None
    simulator: SimulatorKind = SimulatorKind.ICARUS
    timeout_sec: int = Field(default=8, ge=1, le=30)
    include_dirs: list[str] = Field(default_factory=list)
    extra_files: dict[str, str] = Field(default_factory=dict)
    frozen_design_intent: dict[str, Any] | None = None
    skip_analyst: bool = False

    @field_validator("source_code")
    @classmethod
    def source_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_code cannot be blank")
        return value


class AnalysisResult(BaseModel):
    run_id: str
    created_at: datetime
    status: Literal["completed", "failed"]
    verdict: Verdict
    simulator_used: SimulatorKind
    summary: str
    deterministic_verdict_reason: str | None = None
    judge_verdict_reason: str | None = None
    guardrail_reason: str | None = None
    execution_status: ExecutionStatus = ExecutionStatus.SIM_FAILED
    functional_status: FunctionalStatus = FunctionalStatus.UNKNOWN
    quality_level: QualityLevel = QualityLevel.BLOCKING_DEFECT
    root_cause: RootCause = RootCause.INCONCLUSIVE
    overall_label: OverallLabel = OverallLabel.INCONCLUSIVE
    verification_outcome: Literal[
        "clean_verified",
        "risk_detected",
        "compile_blocked",
        "tb_issue",
        "inconclusive",
    ] = "inconclusive"
    user_spec: str | None = None
    agent_understanding: str | None = None
    inferred_spec: dict[str, Any] = Field(default_factory=dict)
    spec_source: Literal["inferred", "user", "merged"] = "inferred"
    behavior_hypotheses: list[str] = Field(default_factory=list)
    design_intent: str | None = None
    testbench_source: str | None = None
    compile_result: CompileResultSummary = Field(default_factory=CompileResultSummary)
    simulation_result: SimulationResultSummary = Field(default_factory=SimulationResultSummary)
    retries: list[RetryRecord] = Field(default_factory=list)
    location_candidates: list[str] = Field(default_factory=list)
    type_candidates: list[str] = Field(default_factory=list)
    location_evidence_refs: dict[str, list[str]] = Field(default_factory=dict)
    type_evidence_refs: dict[str, list[str]] = Field(default_factory=dict)
    findings: list[Finding] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    patch_preview: PatchPreview = Field(default_factory=PatchPreview)
    agent_handoffs: list[AgentContract] = Field(default_factory=list)
    semantic_agents_available: dict[str, bool] = Field(default_factory=dict)
    agent_retry_trace: list[AgentRetryTrace] = Field(default_factory=list)
    semantic_service_status: Literal["ready", "degraded", "disabled"] = "ready"
    semantic_service_issues: list[str] = Field(default_factory=list)
    verification_authority: Literal["authoritative", "reduced", "smoke_only"] = "authoritative"
    verification_scope_notes: list[str] = Field(default_factory=list)
    repair_mechanism_summary: dict[str, Any] | None = None
    auto_fix_skipped_reason: str | None = None
    timeline: list[str] = Field(default_factory=list)


class RepairSessionRequest(BaseModel):
    source_code: str = Field(min_length=1)
    language: Literal["verilog", "systemverilog"] = "systemverilog"
    top_module: str | None = None
    user_context: str | None = None
    simulator: SimulatorKind = SimulatorKind.ICARUS
    timeout_sec: int = Field(default=8, ge=1, le=30)
    auto_apply_proposals: bool | None = None
    include_dirs: list[str] = Field(default_factory=list)
    extra_files: dict[str, str] = Field(default_factory=dict)

    @field_validator("source_code")
    @classmethod
    def session_source_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_code cannot be blank")
        return value


class RepairActionRequest(BaseModel):
    proposal_id: str | None = None
    edited_source_code: str | None = None
    rejection_reason: str | None = None
    edit_target: RepairTarget | None = None


class RepairStageResult(BaseModel):
    stage: RepairStage
    status: StageExecutionStatus
    summary: str
    proposal_withheld_reason: Literal[
        "semantic_service_unavailable",
        "insufficient_evidence",
        "repair_budget_exhausted",
        "untrusted_contract_failure",
        "proposal_generation_failed",
        "repeated_failed_strategy",
        "same_failure_signature_persisted",
        "top_module_ambiguity",
        "no_reliable_repair_mechanism",
    ] | None = None
    blocked_reason_category: Literal[
        "awaiting_user_action",
        "service_unavailable",
        "checker_gap",
        "no_reliable_repair_mechanism",
        "repeated_failed_mechanism",
        "top_module_ambiguity",
        "repair_budget_exhausted",
    ] | None = None
    recovery_mode: Literal[
        "approve_or_reject",
        "manual_edit_required",
        "select_top_module_required",
        "retry_later_service_issue",
        "final_manual_review",
        "complete",
    ] | None = None
    verification_outcome: Literal[
        "clean_verified",
        "risk_detected",
        "compile_blocked",
        "tb_issue",
        "inconclusive",
        "same_failure_signature",
        "changed_failure_signature",
    ] | None = None
    repair_mechanism: dict[str, Any] | None = None
    findings: list[Finding] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    patch_preview: PatchPreview = Field(default_factory=PatchPreview)
    analysis_result: AnalysisResult | None = None
    deterministic_verdict_reason: str | None = None
    judge_verdict_reason: str | None = None
    guardrail_reason: str | None = None
    auto_fix_skipped_reason: str | None = None


class RepairProposal(BaseModel):
    proposal_id: str
    stage: RepairStage
    target: RepairTarget
    status: ProposalStatus
    summary: str
    reason: str
    patch_diff: str | None = None
    original_source: str
    proposed_source: str
    evidence_refs: list[str] = Field(default_factory=list)
    risk_notes: list[str] = Field(default_factory=list)
    target_file: str
    failure_signature_before: str | None = None
    failure_signature_after: str | None = None
    proposal_fingerprint: str | None = None
    strategy_tags: list[str] = Field(default_factory=list)
    mechanism_tag: str | None = None
    mechanism_summary: dict[str, Any] | None = None
    expected_effect_on_evidence: str | None = None


class PatchApplicationRecord(BaseModel):
    proposal_id: str | None = None
    stage: RepairStage
    applied_by: Literal["system", "user"]
    before_hash: str
    after_hash: str
    applied_at: datetime


class RepairSession(BaseModel):
    session_id: str
    created_at: datetime
    updated_at: datetime
    status: RepairSessionStatus
    current_stage: RepairStage
    current_source_code: str
    current_tb_source: str | None = None
    source_hash: str
    top_module: str | None = None
    user_spec: str | None = None
    frozen_design_intent: dict[str, Any] | None = None
    simulator: SimulatorKind
    timeout_sec: int
    auto_apply_proposals: bool | None = None
    include_dirs: list[str] = Field(default_factory=list)
    extra_files: dict[str, str] = Field(default_factory=dict)
    attempt_count_by_stage: dict[str, int] = Field(default_factory=dict)
    latest_stage_result: RepairStageResult | None = None
    proposals: list[RepairProposal] = Field(default_factory=list)
    patch_applications: list[PatchApplicationRecord] = Field(default_factory=list)
    timeline: list[str] = Field(default_factory=list)


class RepairSessionListItem(BaseModel):
    session_id: str
    created_at: datetime
    updated_at: datetime
    status: RepairSessionStatus
    current_stage: RepairStage
    summary: str


class TaskProgress(BaseModel):
    task_id: str
    status: Literal["pending", "running", "completed", "failed"]
    progress: int = Field(ge=0, le=100)
    current_stage: str | None = None
    summary: str | None = None
    result_id: str | None = None  # run_id or session_id
    error: str | None = None
    updated_at: datetime
