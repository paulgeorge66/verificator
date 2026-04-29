export type Verdict = "compile_error" | "tb_error" | "dut_bug" | "inconclusive";
export type Severity = "info" | "low" | "medium" | "high" | "critical";
export type SimulatorKind = "icarus" | "questa";
export type RepairStage =
  | "compile_repair"
  | "tb_repair"
  | "functional_repair"
  | "style_cleanup"
  | "done"
  | "blocked";
export type ProposalStatus = "pending_confirmation" | "approved" | "rejected" | "applied" | "superseded";
export type RepairTarget = "dut" | "tb" | "style";
export type RepairSessionStatus = "active" | "paused" | "completed" | "blocked";
export type StageExecutionStatus = "running" | "pending_confirmation" | "ready_to_continue" | "completed" | "blocked";
export type AgentExecutionStatus = "success" | "unavailable" | "insufficient_evidence";
export type EditorViewMode = "edit" | "diff" | "preview";

export interface AnalysisRequest {
  source_code: string;
  language: "verilog" | "systemverilog";
  top_module?: string;
  user_context?: string;
  simulator: SimulatorKind;
  timeout_sec: number;
  include_dirs: string[];
  extra_files: Record<string, string>;
}

export interface Finding {
  id: string;
  stage: string;
  severity: Severity;
  title: string;
  detail: string;
  line?: number;
  module?: string;
  evidence_refs: string[];
}

export interface Evidence {
  id: string;
  kind: string;
  title: string;
  content: string;
  metadata: Record<string, string | number | boolean | null>;
}

export interface PatchPreview {
  available: boolean;
  summary?: string;
  unified_diff?: string;
  target_file?: string;
  original_source?: string;
  proposed_source?: string;
  stage?: RepairStage;
  target?: RepairTarget;
  risk_notes?: string[];
  status?: ProposalStatus;
  mechanism_ref?: string;
  expected_effect_on_evidence?: string;
  repair_mechanism_summary?: Record<string, unknown>;
}

export interface AgentContract {
  role:
    | "coordinator_agent"
    | "static_analysis_agent"
    | "analyst_agent"
    | "tb_coder_agent"
    | "simulation_reviewer_agent"
    | "judge_agent"
    | "fix_agent"
    | "critic_agent";
  run_id: string;
  input_refs: string[];
  output_ref?: string;
  assumptions: string[];
  confidence: number;
  blocking_issues: string[];
  output_summary: string;
  status?: AgentExecutionStatus;
  model_attempts?: Array<Record<string, unknown>>;
  failure_reason?: string;
}

export interface AgentRetryTrace {
  agent_name: string;
  status: AgentExecutionStatus;
  model_attempts: Array<Record<string, unknown>>;
  failure_reason?: string;
}

export interface CompileResultSummary {
  command: string;
  exit_code: number | null;
  stdout: string;
  stderr: string;
}

export interface SimulationResultSummary {
  command: string;
  exit_code: number | null;
  timed_out: boolean;
  pass_fail_markers: string[];
  stdout: string;
  stderr: string;
}

export interface RetryRecord {
  attempt: number;
  reason: string;
  tb_regenerated: boolean;
  verdict_after_attempt?: Verdict | null;
}

export interface AnalysisResult {
  run_id: string;
  created_at: string;
  status: "completed" | "failed";
  verdict: Verdict;
  simulator_used: SimulatorKind;
  summary: string;
  deterministic_verdict_reason?: string;
  judge_verdict_reason?: string;
  guardrail_reason?: string;
  execution_status: "compile_failed" | "sim_failed" | "sim_passed";
  functional_status: "failed" | "unknown" | "passed";
  quality_level: "clean" | "minor_nit" | "major_risk" | "blocking_defect";
  root_cause:
    | "dut_bug"
    | "tb_bug"
    | "spec_gap"
    | "lint_nit"
    | "style_nit"
    | "no_issue"
    | "inconclusive";
  overall_label:
    | "PASS_CLEAN"
    | "PASS_WITH_NITS"
    | "PASS_WITH_RISK"
    | "FAIL_DUT"
    | "FAIL_TB"
    | "FAIL_COMPILE"
    | "INCONCLUSIVE";
  verification_outcome?: "clean_verified" | "risk_detected" | "compile_blocked" | "tb_issue" | "inconclusive";
  user_spec?: string;
  agent_understanding?: string;
  inferred_spec?: Record<string, unknown>;
  spec_source?: "inferred" | "user" | "merged";
  behavior_hypotheses?: string[];
  design_intent?: string;
  testbench_source?: string;
  compile_result?: CompileResultSummary;
  simulation_result?: SimulationResultSummary;
  retries?: RetryRecord[];
  location_candidates: string[];
  type_candidates: string[];
  location_evidence_refs?: Record<string, string[]>;
  type_evidence_refs?: Record<string, string[]>;
  findings: Finding[];
  evidence: Evidence[];
  patch_preview: PatchPreview;
  agent_handoffs: AgentContract[];
  semantic_agents_available?: Record<string, boolean>;
  agent_retry_trace?: AgentRetryTrace[];
  semantic_service_status?: "ready" | "degraded" | "disabled";
  semantic_service_issues?: string[];
  verification_authority?: "authoritative" | "reduced" | "smoke_only";
  verification_scope_notes?: string[];
  repair_mechanism_summary?: Record<string, unknown> | null;
  auto_fix_skipped_reason?: string;
  timeline: string[];
}

export interface SemanticHealthSnapshot {
  provider: string;
  enabled: boolean;
  base_url?: string | null;
  max_output_tokens?: number;
  timeout_sec?: number;
  service_unavailable_reason?: string | null;
  probe_policy?: Record<string, unknown>;
  agents?: Record<string, Record<string, unknown>>;
  probe_ran: boolean;
  status: "ready" | "degraded" | "disabled";
  status_message?: string;
  recommended_action?: string;
  probe_results?: Record<string, { available: boolean; attempts?: Array<Record<string, unknown>>; last_failure_reason?: string | null }>;
}

export interface RunSummary {
  run_id: string;
  created_at: string;
  verdict: Verdict;
  simulator: SimulatorKind;
  summary: string;
}

export interface RepairSessionRequest {
  source_code: string;
  language: "verilog" | "systemverilog";
  top_module?: string;
  user_context?: string;
  simulator: SimulatorKind;
  timeout_sec: number;
  auto_apply_proposals?: boolean;
  include_dirs: string[];
  extra_files: Record<string, string>;
}

export interface RepairActionRequest {
  proposal_id?: string;
  edited_source_code?: string;
  rejection_reason?: string;
  edit_target?: RepairTarget;
}

export interface RepairProposal {
  proposal_id: string;
  stage: RepairStage;
  target: RepairTarget;
  status: ProposalStatus;
  summary: string;
  reason: string;
  patch_diff?: string;
  original_source: string;
  proposed_source: string;
  evidence_refs: string[];
  risk_notes: string[];
  target_file: string;
  failure_signature_before?: string | null;
  failure_signature_after?: string | null;
  proposal_fingerprint?: string | null;
  strategy_tags?: string[];
  mechanism_tag?: string | null;
  mechanism_summary?: Record<string, unknown> | null;
  expected_effect_on_evidence?: string | null;
}

export interface PatchApplicationRecord {
  proposal_id?: string | null;
  stage: RepairStage;
  applied_by: "system" | "user";
  before_hash: string;
  after_hash: string;
  applied_at: string;
}

export interface RepairStageResult {
  stage: RepairStage;
  status: StageExecutionStatus;
  summary: string;
  proposal_withheld_reason?:
    | "semantic_service_unavailable"
    | "insufficient_evidence"
    | "repair_budget_exhausted"
    | "untrusted_contract_failure"
    | "proposal_generation_failed"
    | "repeated_failed_strategy"
    | "same_failure_signature_persisted"
    | "top_module_ambiguity"
    | "no_reliable_repair_mechanism";
  blocked_reason_category?:
    | "awaiting_user_action"
    | "service_unavailable"
    | "checker_gap"
    | "no_reliable_repair_mechanism"
    | "repeated_failed_mechanism"
    | "top_module_ambiguity"
    | "repair_budget_exhausted";
  recovery_mode?:
    | "approve_or_reject"
    | "manual_edit_required"
    | "select_top_module_required"
    | "retry_later_service_issue"
    | "final_manual_review"
    | "complete";
  verification_outcome?:
    | "clean_verified"
    | "risk_detected"
    | "compile_blocked"
    | "tb_issue"
    | "inconclusive"
    | "same_failure_signature"
    | "changed_failure_signature";
  repair_mechanism?: Record<string, unknown> | null;
  findings: Finding[];
  evidence: Evidence[];
  patch_preview: PatchPreview;
  analysis_result?: AnalysisResult | null;
  deterministic_verdict_reason?: string;
  judge_verdict_reason?: string;
  guardrail_reason?: string;
  auto_fix_skipped_reason?: string;
}

export interface RepairSession {
  session_id: string;
  created_at: string;
  updated_at: string;
  status: RepairSessionStatus;
  current_stage: RepairStage;
  current_source_code: string;
  current_tb_source?: string | null;
  source_hash: string;
  top_module?: string;
  user_spec?: string;
  simulator: SimulatorKind;
  timeout_sec: number;
  auto_apply_proposals?: boolean | null;
  include_dirs: string[];
  extra_files: Record<string, string>;
  attempt_count_by_stage: Record<string, number>;
  latest_stage_result?: RepairStageResult | null;
  proposals: RepairProposal[];
  patch_applications: PatchApplicationRecord[];
  timeline: string[];
}

export interface RepairSessionListItem {
  session_id: string;
  created_at: string;
  updated_at: string;
  status: RepairSessionStatus;
  current_stage: RepairStage;
  summary: string;
}
