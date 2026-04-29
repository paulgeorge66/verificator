from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.domain.enums import RepairStage, RepairTarget
from app.domain.models import Finding


class StaticAnalysisReport(BaseModel):
    findings: list[Finding] = Field(default_factory=list)
    summary: str


class DesignIntentSpec(BaseModel):
    inferred_spec: str
    spec_source: Literal["inferred", "user", "merged"]
    behavior_hypotheses: list[str] = Field(default_factory=list)
    behavior_contracts: list[dict[str, str]] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)


class BugLocationRanking(BaseModel):
    candidates: list[str] = Field(default_factory=list)
    rationale: str
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)


class BugTypeRanking(BaseModel):
    candidates: list[str] = Field(default_factory=list)
    rationale: str
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)


class AnalystReport(BaseModel):
    design_intent: DesignIntentSpec
    location_ranking: BugLocationRanking
    bug_type_ranking: BugTypeRanking
    checker_hints: list[str] = Field(default_factory=list)
    summary: str


class TestbenchDraft(BaseModel):
    __test__ = False
    testbench_source: str
    expected_probes: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


class SimulationFailure(BaseModel):
    kind: str
    signal: str | None = None
    time_ps: int | None = None
    message: str
    contract_kind: str | None = None
    contract_signal: str | None = None
    expected_behavior: str | None = None


class SimulationEvidence(BaseModel):
    pass_fail_markers: list[str] = Field(default_factory=list)
    failures: list[SimulationFailure] = Field(default_factory=list)
    tb_execution_ok: bool = False
    tb_spec_coverage_ok: bool = False
    checker_bug_suspected: bool = False
    temporal_ambiguity_suspected: bool = False
    reset_release_sampling_ambiguity: bool = False
    dut_failure_evidence_trusted: bool = False
    failure_mode: str | None = None
    coverage_gaps: list[str] = Field(default_factory=list)
    summary: str
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)


class JudgementReport(BaseModel):
    verdict: Literal["compile_error", "tb_error", "dut_bug", "inconclusive"]
    rationale: str
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    blocking_issues: list[str] = Field(default_factory=list)
    next_stage: RepairStage | None = None
    patch_target: RepairTarget | None = None
    repair_scope: str | None = None


class RepairMechanismReport(BaseModel):
    failure_mechanism: str
    proposed_mechanism_change: str
    target_region: str
    expected_effect_on_evidence: str
    risk_notes: list[str] = Field(default_factory=list)
    mechanism_key: str | None = None


class FixProposal(BaseModel):
    summary: str
    patch_available: bool
    safety_notes: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    target: RepairTarget | None = None
    mode: str | None = None
    mechanism_ref: str | None = None
    expected_effect_on_evidence: str | None = None
    repair_mechanism: RepairMechanismReport | None = None


class CriticReview(BaseModel):
    approved: bool
    concerns: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
