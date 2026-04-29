import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";

import { ResultsPane } from "./ResultsPane";
import { useEditorStore } from "../editor/editorStore";
import type { AnalysisResult } from "../../lib/types";

vi.mock("../../lib/api", () => ({
  approveRepairProposal: vi.fn(),
  cancelRepairSession: vi.fn(),
  manualEditAndContinue: vi.fn(),
  rejectRepairProposal: vi.fn(),
  listRuns: vi.fn().mockResolvedValue([]),
  listRepairSessions: vi.fn().mockResolvedValue([]),
}));

vi.mock("../history/RunHistoryPane", () => ({
  RunHistoryPane: ({ mode }: { mode?: string }) => <div data-testid={`history-${mode ?? "combined"}`} />,
}));

const mockResult: AnalysisResult = {
  run_id: "run-1",
  created_at: "2026-03-31T12:00:00Z",
  status: "completed",
  verdict: "inconclusive",
  simulator_used: "icarus",
  summary: "Analysis complete",
  deterministic_verdict_reason: "Simulation explicit failure: expected 3 got 4",
  judge_verdict_reason: "Judge agrees with deterministic mismatch evidence.",
  guardrail_reason: "No guardrail downgrade applied.",
  execution_status: "sim_passed",
  functional_status: "passed",
  quality_level: "minor_nit",
  root_cause: "lint_nit",
  overall_label: "PASS_WITH_NITS",
  verification_outcome: "clean_verified",
  inferred_spec: {
    summary: "Counter increments by one each cycle.",
    behavior_contracts: [{ kind: "counter_increment", signal: "count", expectation: "increment_by_one" }],
  },
  spec_source: "merged",
  behavior_hypotheses: ["wraps on overflow", "active-low reset"],
  testbench_source: "module tb; initial begin $display(\"TB_PASS\"); end endmodule",
  location_candidates: [],
  type_candidates: [],
  findings: [],
  evidence: [
    {
      id: "ev-1",
      kind: "contract_violation",
      title: "Contract violation",
      content: "TB_FAIL: contract_kind=windowed_response",
      metadata: {
        contract_kind: "windowed_response",
        contract_signal: "ack",
        expected_behavior: "assert_within_window",
      },
    },
  ],
  patch_preview: { available: false, summary: "No patch" },
  agent_handoffs: [
    {
      role: "analyst_agent",
      run_id: "run-1",
      input_refs: ["source_code"],
      output_ref: "analyst/report",
      assumptions: ["inferred from module/ports"],
      confidence: 0.85,
      blocking_issues: [],
      output_summary: "Analyst generated inferred spec and rankings.",
    },
  ],
  verification_authority: "authoritative",
  timeline: [],
};

describe("ResultsPane", () => {
  it("renders inferred spec, behavior contracts, behavior hypotheses, and generated testbench", () => {
    useEditorStore.setState({ result: mockResult, error: undefined });
    render(<ResultsPane />);

    expect(screen.getByText(/验证结果/i)).toBeInTheDocument();
    expect(screen.getByText(/已验证通过/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /深度详情/i }));

    expect(screen.getByText("推断规格")).toBeInTheDocument();
    expect(screen.getByText(/Counter increments by one each cycle\./i)).toBeInTheDocument();
    expect(screen.getByText("行为契约")).toBeInTheDocument();
    expect(screen.getByText(/counter_increment/i)).toBeInTheDocument();
    expect(screen.getByText("行为假设")).toBeInTheDocument();
    expect(screen.getByText("wraps on overflow")).toBeInTheDocument();
    expect(screen.getByText("生成的 Testbench")).toBeInTheDocument();
    expect(screen.getByText(/查看 testbench 源码/i)).toBeInTheDocument();
  });

  it("shows semantic guidance for pass-with-risk and fail-dut labels", () => {
    useEditorStore.setState({
      result: {
        ...mockResult,
        verdict: "dut_bug",
        overall_label: "FAIL_DUT",
        functional_status: "failed",
        quality_level: "blocking_defect",
        root_cause: "dut_bug",
      },
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getByText(/结果语义说明/i)).toBeInTheDocument();
    expect(screen.getByText(/FAIL_DUT 表示当前证据指向 DUT 本身存在缺陷/i)).toBeInTheDocument();
  });

  it("renders verdict trace details", () => {
    useEditorStore.setState({ result: mockResult, error: undefined });
    render(<ResultsPane />);
    fireEvent.click(screen.getByRole("button", { name: /证据/i }));

    expect(screen.getByText(/判定轨迹/i)).toBeInTheDocument();
    expect(screen.getByText(/确定性审阅器/i)).toBeInTheDocument();
    expect(screen.getByText(/Judge agrees with deterministic mismatch evidence\./i)).toBeInTheDocument();
    expect(screen.getByText(/^护栏规则$/i)).toBeInTheDocument();
    expect(screen.getByText(/No guardrail downgrade applied\./i)).toBeInTheDocument();
  });

  it("treats inconclusive verdict as not assigned on passing runs", () => {
    useEditorStore.setState({
      result: {
        ...mockResult,
        overall_label: "PASS_CLEAN",
        verdict: "inconclusive",
        quality_level: "clean",
        root_cause: "no_issue",
      },
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getByText("质量 / 根因 / 失败归因")).toBeInTheDocument();
    expect(screen.getByText("不适用（未分配失败归因）")).toBeInTheDocument();
  });

  it("renders staged repair workspace when repair session is active", () => {
    useEditorStore.setState({
      repairSession: {
        session_id: "session-1",
        created_at: "2026-04-04T09:00:00Z",
        updated_at: "2026-04-04T09:05:00Z",
        status: "paused",
        current_stage: "compile_repair",
        current_source_code: "module broken;",
        source_hash: "hash",
        simulator: "icarus",
        timeout_sec: 8,
        include_dirs: [],
        extra_files: {},
        attempt_count_by_stage: { compile_repair: 1 },
        latest_stage_result: {
          stage: "compile_repair",
            status: "pending_confirmation",
            summary: "Compile failed; review the proposed compile fix before continuing.",
            repair_mechanism: {
              failure_mechanism: "compile syntax blocker near module terminator",
              proposed_mechanism_change: "add the missing terminator and keep surrounding structure unchanged",
              target_region: "endmodule line",
              expected_effect_on_evidence: "compile stderr should clear and compile exit code should become 0",
              risk_notes: ["localized compile-only edit"],
            },
            verification_outcome: "same_failure_signature",
            findings: [],
            evidence: [],
          patch_preview: {
            available: true,
            summary: "compile patch",
            original_source: "module broken;",
            proposed_source: "module fixed; endmodule",
            target_file: "dut.sv",
            stage: "compile_repair",
            target: "dut",
            status: "pending_confirmation",
            risk_notes: [],
          },
        },
        proposals: [
          {
            proposal_id: "proposal-1",
            stage: "compile_repair",
            target: "dut",
            status: "pending_confirmation",
            summary: "compile patch",
            reason: "compile blocker",
            mechanism_summary: {
              failure_mechanism: "compile syntax blocker near module terminator",
              proposed_mechanism_change: "add the missing terminator and keep surrounding structure unchanged",
              target_region: "endmodule line",
              expected_effect_on_evidence: "compile stderr should clear and compile exit code should become 0",
              risk_notes: ["localized compile-only edit"],
            },
            original_source: "module broken;",
            proposed_source: "module fixed; endmodule",
            evidence_refs: [],
            risk_notes: [],
            target_file: "dut.sv",
          },
        ],
        patch_applications: [],
        timeline: ["session: created"],
      },
      result: undefined,
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getByText(/修复工作台/i)).toBeInTheDocument();
    expect(screen.getAllByText(/当前阶段/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/编译修复/i).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /确认并继续/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /结束会话/i })).toBeInTheDocument();
    expect(screen.getByText(/补丁提议摘要/i)).toBeInTheDocument();
    expect(screen.getByText(/修复机制/i)).toBeInTheDocument();
    expect(screen.getByText(/compile syntax blocker near module terminator/i)).toBeInTheDocument();
    expect(screen.getByText(/候选补丁自检后仍然出现同样的失败签名/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /总览/i }));
    expect(screen.getByText(/当前动作/i)).toBeInTheDocument();
  });

  it("shows semantic degradation notes when semantic services were unavailable", () => {
    useEditorStore.setState({
      repairSession: undefined,
      result: {
        ...mockResult,
        overall_label: "PASS_CLEAN",
        verification_authority: "reduced",
        semantic_service_status: "degraded",
        semantic_service_issues: ["judge_agent: provider_error"],
        verification_scope_notes: [
          "Semantic judge was unavailable; this run should be treated as provisional.",
        ],
      },
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getAllByText(/验证范围/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/验证权威度/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/降级/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/语义服务已降级/i)).toBeInTheDocument();
    expect(screen.getByText(/语义验证覆盖已经降级/i)).toBeInTheDocument();
    expect(screen.getByText(/judge_agent: provider_error/i)).toBeInTheDocument();
    expect(screen.getByText(/通过结果必须结合验证权威度一起解读/i)).toBeInTheDocument();
    expect(screen.getByText(/Semantic judge was unavailable/i)).toBeInTheDocument();
  });

  it("treats smoke-only pass as provisional rather than full sign-off", () => {
    useEditorStore.setState({
      repairSession: undefined,
      result: {
        ...mockResult,
        overall_label: "PASS_CLEAN",
        verification_authority: "smoke_only",
        verification_scope_notes: ["No authoritative functional checker was established for this run."],
      },
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getByText(/烟雾级通过/i)).toBeInTheDocument();
    expect(screen.getAllByText(/仅烟雾测试/i).length).toBeGreaterThan(0);
  });

  it("keeps smoke-only risk passes provisional instead of presenting them as normal risk passes", () => {
    useEditorStore.setState({
      repairSession: undefined,
      result: {
        ...mockResult,
        overall_label: "PASS_WITH_RISK",
        verification_authority: "smoke_only",
      },
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getByText(/烟雾级通过/i)).toBeInTheDocument();
  });

  it("shows manual action wording instead of proposal wording when blocked without a proposal", () => {
    useEditorStore.setState({
      repairSession: {
        session_id: "session-blocked",
        created_at: "2026-04-04T09:00:00Z",
        updated_at: "2026-04-04T09:05:00Z",
        status: "blocked",
        current_stage: "functional_repair",
        current_source_code: "module broken; endmodule",
        source_hash: "hash",
        simulator: "icarus",
        timeout_sec: 8,
        include_dirs: [],
        extra_files: {},
        attempt_count_by_stage: { functional_repair: 1 },
        latest_stage_result: {
          stage: "functional_repair",
          status: "blocked",
          summary: "Likely DUT issue detected, but no reliable proposal was produced.",
          proposal_withheld_reason: "insufficient_evidence",
          blocked_reason_category: "no_reliable_repair_mechanism",
          recovery_mode: "manual_edit_required",
          repair_mechanism: {
            failure_mechanism: "ready/valid hold failure remains but current evidence is insufficient to localize a safe DUT edit",
            proposed_mechanism_change: "withhold auto-patch until a more reliable mechanism is available",
            target_region: "valid/data update path",
            expected_effect_on_evidence: "manual edit or stronger evidence should distinguish DUT vs checker cause",
            risk_notes: ["auto-patch withheld"],
          },
          findings: [],
          evidence: [],
          patch_preview: {
            available: false,
            original_source: "module broken; endmodule",
            proposed_source: "module broken; endmodule",
          },
        },
        proposals: [],
        patch_applications: [],
        timeline: ["session: created", "stage: functional_repair"],
      },
      result: undefined,
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getByText(/下一步操作/i)).toBeInTheDocument();
    expect(screen.getByText(/没有可靠提议，流程阻塞/i)).toBeInTheDocument();
    expect(screen.getByText(/当前证据还不足以支持安全的自动补丁/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /使用我的修改并继续/i })).toBeInTheDocument();
    expect(screen.queryByText(/每个补丁提议都会先停在这里/i)).not.toBeInTheDocument();
  });

  it("keeps history tabs grouped on the right side of the toolbar", () => {
    useEditorStore.setState({
      repairSession: {
        session_id: "session-tabs",
        created_at: "2026-04-04T09:00:00Z",
        updated_at: "2026-04-04T09:05:00Z",
        status: "completed",
        current_stage: "done",
        current_source_code: "module ok; endmodule",
        source_hash: "hash",
        simulator: "icarus",
        timeout_sec: 8,
        include_dirs: [],
        extra_files: {},
        attempt_count_by_stage: {},
        latest_stage_result: {
          stage: "done",
          status: "completed",
          summary: "done",
          findings: [],
          evidence: [],
          patch_preview: {
            available: false,
            original_source: "module ok; endmodule",
            proposed_source: "module ok; endmodule",
          },
        },
        proposals: [],
        patch_applications: [],
        timeline: [],
      },
      result: undefined,
      error: undefined,
    });
    render(<ResultsPane />);

    fireEvent.click(screen.getByRole("button", { name: /分析历史/i }));
    expect(screen.getByTestId("history-analysis")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /修复历史/i }));
    expect(screen.getByTestId("history-repair")).toBeInTheDocument();
  });

  it("uses blocked reason category copy when the reason enum is absent", () => {
    useEditorStore.setState({
      repairSession: {
        session_id: "session-checker-gap",
        created_at: "2026-04-04T09:00:00Z",
        updated_at: "2026-04-04T09:05:00Z",
        status: "blocked",
        current_stage: "functional_repair",
        current_source_code: "module broken; endmodule",
        source_hash: "hash",
        simulator: "icarus",
        timeout_sec: 8,
        include_dirs: [],
        extra_files: {},
        attempt_count_by_stage: { functional_repair: 1 },
        latest_stage_result: {
          stage: "functional_repair",
          status: "blocked",
          summary: "Checker coverage gap.",
          blocked_reason_category: "checker_gap",
          recovery_mode: "manual_edit_required",
          verification_outcome: "inconclusive",
          findings: [],
          evidence: [],
          patch_preview: {
            available: false,
            original_source: "module broken; endmodule",
            proposed_source: "module broken; endmodule",
          },
        },
        proposals: [],
        patch_applications: [],
        timeline: [],
      },
      result: undefined,
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getByText(/当前 checker 覆盖还不够权威/i)).toBeInTheDocument();
  });

  it("disables manual continue when the session is already complete", () => {
    useEditorStore.setState({
      repairSession: {
        session_id: "session-done",
        created_at: "2026-04-04T09:00:00Z",
        updated_at: "2026-04-04T09:05:00Z",
        status: "completed",
        current_stage: "done",
        current_source_code: "module done; endmodule",
        source_hash: "hash",
        simulator: "icarus",
        timeout_sec: 8,
        include_dirs: [],
        extra_files: {},
        attempt_count_by_stage: { functional_repair: 1 },
        latest_stage_result: {
          stage: "done",
          status: "completed",
          summary: "Module runs successfully with clean checks.",
          findings: [],
          evidence: [],
          patch_preview: {
            available: false,
            original_source: "module done; endmodule",
            proposed_source: "module done; endmodule",
          },
        },
        proposals: [],
        patch_applications: [],
        timeline: ["session: created", "stage: done"],
      },
      result: undefined,
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getByRole("button", { name: /使用我的修改并继续/i })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /结束会话/i })).not.toBeInTheDocument();
  });

  it("disables manual continue when top-module selection is required", () => {
    useEditorStore.setState({
      repairSession: {
        session_id: "session-top-select",
        created_at: "2026-04-07T09:00:00Z",
        updated_at: "2026-04-07T09:05:00Z",
        status: "blocked",
        current_stage: "blocked",
        current_source_code: "module child; endmodule\nmodule top; endmodule",
        source_hash: "hash",
        simulator: "icarus",
        timeout_sec: 8,
        include_dirs: [],
        extra_files: {},
        attempt_count_by_stage: {},
        latest_stage_result: {
          stage: "blocked",
          status: "blocked",
          summary: "Multiple modules were detected and no top_module was provided.",
          proposal_withheld_reason: "top_module_ambiguity",
          recovery_mode: "select_top_module_required",
          findings: [],
          evidence: [],
          patch_preview: {
            available: false,
            original_source: "module child; endmodule\nmodule top; endmodule",
            proposed_source: "module child; endmodule\nmodule top; endmodule",
          },
        },
        proposals: [],
        patch_applications: [],
        timeline: ["stage: blocked", "top_module: ambiguous_requires_selection"],
      },
      result: undefined,
      error: undefined,
    });
    render(<ResultsPane />);

    expect(screen.getByText(/继续修复前需要先选择顶层模块/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /使用我的修改并继续/i })).toBeDisabled();
  });
});
