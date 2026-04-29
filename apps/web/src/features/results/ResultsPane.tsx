import { useEffect, useMemo, useState } from "react";

import {
  cancelRepairSession,
  listRepairSessions,
  listRuns,
  rejectRepairProposal,
  submitApproveProposal,
  submitManualEdit,
} from "../../lib/api";
import type { AnalysisResult, RepairProposal, RepairStage, RepairStageResult } from "../../lib/types";
import { useEditorStore } from "../editor/editorStore";
import { RunHistoryPane } from "../history/RunHistoryPane";
import { AgentHandoffs } from "./AgentHandoffs";

function badge(verdict?: string) {
  if (!verdict) return "border border-sky-200 bg-white text-slate-700";
  if (verdict === "compile_error") return "border border-red-200 bg-red-50 text-red-700";
  if (verdict === "tb_error") return "border border-amber-200 bg-amber-50 text-amber-700";
  if (verdict === "dut_bug") return "border border-rose-200 bg-rose-50 text-rose-700";
  return "border border-sky-200 bg-white text-slate-700";
}

function overallBadge(label?: string) {
  if (!label) return "border border-sky-200 bg-white text-slate-700";
  if (label === "PASS_CLEAN") return "border border-emerald-200 bg-emerald-50 text-emerald-700";
  if (label === "PASS_WITH_NITS") return "border border-cyan-200 bg-cyan-50 text-cyan-700";
  if (label === "PASS_WITH_RISK") return "border border-amber-200 bg-amber-50 text-amber-700";
  if (label === "FAIL_DUT" || label === "FAIL_COMPILE" || label === "FAIL_TB") {
    return "border border-rose-200 bg-rose-50 text-rose-700";
  }
  return "border border-sky-200 bg-white text-slate-700";
}

function overallLabelText(label?: string) {
  switch (label) {
    case "PASS_CLEAN":
      return "通过（干净）";
    case "PASS_WITH_NITS":
      return "通过（有细节问题）";
    case "PASS_WITH_RISK":
      return "通过（有风险）";
    case "FAIL_DUT":
      return "失败（DUT 缺陷）";
    case "FAIL_COMPILE":
      return "失败（编译错误）";
    case "FAIL_TB":
      return "失败（TB / Checker 问题）";
    case "INCONCLUSIVE":
      return "结论不确定";
    default:
      return label ?? "-";
  }
}

function executionStatusText(status?: string) {
  switch (status) {
    case "sim_passed":
      return "仿真通过";
    case "compile_failed":
      return "编译失败";
    case "sim_failed":
      return "仿真失败";
    case "unknown":
      return "未知";
    default:
      return status ?? "-";
  }
}

function functionalStatusText(status?: string) {
  switch (status) {
    case "passed":
      return "通过";
    case "failed":
      return "失败";
    case "unknown":
      return "未知";
    default:
      return status ?? "-";
  }
}

function qualityLevelText(level?: string) {
  switch (level) {
    case "clean":
      return "干净";
    case "minor_nit":
      return "轻微问题";
    case "major_risk":
      return "主要风险";
    case "blocking_defect":
      return "阻塞缺陷";
    default:
      return level ?? "-";
  }
}

function rootCauseText(cause?: string) {
  switch (cause) {
    case "no_issue":
      return "无问题";
    case "lint_nit":
      return "Lint 细节问题";
    case "dut_bug":
      return "DUT 缺陷";
    case "tb_bug":
      return "TB 缺陷";
    case "compile_error":
      return "编译错误";
    case "inconclusive":
      return "证据不足";
    default:
      return cause ?? "-";
  }
}

function verificationAuthorityText(authority?: AnalysisResult["verification_authority"]) {
  switch (authority) {
    case "authoritative":
      return "权威";
    case "reduced":
      return "降级";
    case "smoke_only":
      return "仅烟雾测试";
    default:
      return authority ?? "-";
  }
}

function verificationOutcomeText(outcome?: AnalysisResult["verification_outcome"]) {
  switch (outcome) {
    case "clean_verified":
      return "已验证通过";
    case "risk_detected":
      return "已发现风险";
    case "compile_blocked":
      return "被编译问题阻断";
    case "tb_issue":
      return "TB / Checker 问题";
    case "inconclusive":
      return "结论不确定";
    default:
      return outcome ?? "-";
  }
}

function agentStatusText(status?: string) {
  switch (status) {
    case "success":
      return "成功";
    case "unavailable":
      return "不可用";
    case "insufficient_evidence":
      return "证据不足";
    default:
      return status ?? "-";
  }
}

function stageLabel(stage?: RepairStage) {
  switch (stage) {
    case "compile_repair":
      return "编译修复";
    case "tb_repair":
      return "TB 修复";
    case "functional_repair":
      return "功能修复";
    case "style_cleanup":
      return "风格清理";
    case "done":
      return "已完成";
    case "blocked":
      return "已阻塞";
    default:
      return "未知";
  }
}

const STAGE_ORDER: RepairStage[] = [
  "compile_repair",
  "tb_repair",
  "functional_repair",
  "style_cleanup",
  "done",
];

function progressPercent(stage?: RepairStage) {
  if (!stage) return 0;
  if (stage === "blocked") return 88;
  const idx = STAGE_ORDER.indexOf(stage);
  if (idx === -1) return 0;
  return Math.max(10, Math.round((idx / (STAGE_ORDER.length - 1)) * 100));
}

function prettifyTimelineItem(item?: string) {
  if (!item) return "等待下一步修复动作。";
  if (item.startsWith("session: ")) return `修复会话 ${item.replace("session: ", "").replaceAll("_", " ")}。`;
  if (item.startsWith("stage: ")) return `进入阶段：${item.replace("stage: ", "").replaceAll("_", " ")}。`;
  if (item.startsWith("compile: ")) return `编译状态更新（${item.replace("compile: ", "")}）。`;
  if (item.startsWith("proposal: applied")) return "已应用待确认补丁，并重新开始验证。";
  if (item.startsWith("proposal: rejected")) return "已拒绝待确认补丁，流程暂停等待下一步。";
  if (item.startsWith("manual_edit:")) return "已使用编辑器中的内容作为新的修复基线。";
  if (item.startsWith("judge: ")) return `判定完成：${item.replace("judge: ", "").replaceAll("_", " ")}。`;
  if (item.startsWith("fix: ")) return `修复代理状态：${item.replace("fix: ", "").replaceAll("_", " ")}。`;
  if (item.startsWith("critic: ")) return `审查代理状态：${item.replace("critic: ", "").replaceAll("_", " ")}。`;
  if (item.startsWith("tb_coder:")) return "已生成或刷新 testbench/checker。";
  if (item.startsWith("simulation_reviewer:")) return "已完成仿真证据与 contract failure 审阅。";
  if (item.startsWith("vcd_parser:")) return "已解析当前运行的波形摘要。";
  if (item.startsWith("tb_retry:")) return `正在重试 TB/checker 路径（${item.replace("tb_retry: ", "")}）。`;
  if (item.startsWith("top_module:")) return `顶层模块路由提示：${item.replace("top_module: ", "").replaceAll("_", " ")}。`;
  return item.replaceAll("_", " ");
}

function actionLabel(action: "approve" | "reject" | "manual" | "cancel" | null, stage?: RepairStage) {
  if (action === "approve") return `正在应用补丁并重新运行${stageLabel(stage)}...`;
  if (action === "reject") return "正在拒绝补丁并暂停当前会话...";
  if (action === "manual") return `正在提交手动修改并重新运行${stageLabel(stage)}...`;
  if (action === "cancel") return "正在结束当前修复会话...";
  return undefined;
}

function semanticHint(result: AnalysisResult) {
  const label = result.overall_label;
  if (
    result.verification_authority === "smoke_only" &&
    (label === "PASS_CLEAN" || label === "PASS_WITH_NITS" || label === "PASS_WITH_RISK")
  ) {
    return `${label} 表示当前执行的检查通过了，但这次没有建立权威性的功能验证。请把它理解为烟雾级通过，而不是最终签核。`;
  }
  if (
    (result.semantic_service_status === "degraded" || result.semantic_service_status === "disabled") &&
    (label === "PASS_CLEAN" || label === "PASS_WITH_NITS")
  ) {
    return `${label} 表示当前执行的检查通过了，但语义验证覆盖已经降级。请把结果视为暂时结论，而不是完全权威的签核。`;
  }
  if ((result.semantic_service_status === "degraded" || result.semantic_service_status === "disabled") && label === "PASS_WITH_RISK") {
    return "PASS_WITH_RISK 表示模块虽然跑通了，但存在真实风险信号，同时语义验证覆盖也发生了降级。请同时检查证据和验证权威度。";
  }
  if (result.verification_scope_notes?.length && label === "INCONCLUSIVE") {
    return "INCONCLUSIVE 表示当前验证范围还不够权威，无法给出可靠的失败归因。";
  }
  if (label === "FAIL_DUT") return "FAIL_DUT 表示当前证据指向 DUT 本身存在缺陷。";
  if (label === "FAIL_TB") return "FAIL_TB 表示当前证据更像是 testbench 或 checker 的问题。";
  if (label === "PASS_WITH_RISK") return "PASS_WITH_RISK 表示模块可以运行，但仍有明显风险信号需要人工复核。";
  if (label === "PASS_WITH_NITS") return "PASS_WITH_NITS 表示模块可以运行，只剩轻微问题或改进建议。";
  return undefined;
}

function verificationAuthorityHint(authority?: AnalysisResult["verification_authority"]) {
  if (authority === "authoritative") {
    return "权威：语义推断和功能检查都足够可用，可以支撑正常判定路径。";
  }
  if (authority === "reduced") {
    return "降级：部分语义服务降级了，即使检查通过，这次结果也应视为暂时结论。";
  }
  if (authority === "smoke_only") {
    return "仅烟雾测试：本次运行没有为目标设计建立权威性的功能覆盖。";
  }
  return undefined;
}

function semanticStatusHint(result: AnalysisResult) {
  if (result.semantic_service_status === "disabled") {
    return "这次运行中语义服务被禁用了，因此 design intent、judge 和 repair guidance 可能缺失。";
  }
  if (result.semantic_service_status === "degraded") {
    return "这次运行中语义服务发生了降级，因此通过结果必须结合验证权威度一起解读。";
  }
  return null;
}

function sessionStatusLabel(
  status?: string,
  stageStatus?: string,
  recoveryMode?: string,
) {
  if (stageStatus === "pending_confirmation") return "已暂停，等待确认补丁";
  if (stageStatus === "ready_to_continue") return "暂停中，等待你的修改";
  if (stageStatus === "blocked" && recoveryMode === "retry_later_service_issue") {
    return "因语义服务问题而阻塞";
  }
  if (stageStatus === "blocked" && recoveryMode === "select_top_module_required") {
    return "因顶层模块歧义而阻塞";
  }
  if (stageStatus === "blocked") return "已阻塞，等待人工处理";
  return status ?? "-";
}

function stageStatusLabel(status?: string, recoveryMode?: string) {
  if (status === "pending_confirmation") return "等待补丁确认";
  if (status === "ready_to_continue") return "等待手动修改";
  if (status === "blocked" && recoveryMode === "retry_later_service_issue") return "因语义服务问题阻塞";
  if (status === "blocked" && recoveryMode === "select_top_module_required") return "等待选择顶层模块";
  if (status === "blocked") return "没有可靠提议，流程阻塞";
  return status ?? "-";
}

function proposalBlockedLabel(
  reason?: string,
  category?: "awaiting_user_action" | "service_unavailable" | "checker_gap" | "no_reliable_repair_mechanism" | "repeated_failed_mechanism" | "top_module_ambiguity" | "repair_budget_exhausted" | null,
) {
  switch (reason) {
    case "semantic_service_unavailable":
      return "由于语义服务不可用，当前没有补丁提议。";
    case "insufficient_evidence":
    case "no_reliable_repair_mechanism":
      return "当前证据还不足以支持安全的自动补丁。";
    case "proposal_generation_failed":
      return "基于当前证据，无法生成可靠的补丁提议。";
    case "repeated_failed_strategy":
    case "same_failure_signature_persisted":
      return "自动修复已停止，因为同一策略重复出现且没有带来进展。";
    case "repair_budget_exhausted":
      return "自动修复已经达到限定的重试预算。";
    case "top_module_ambiguity":
      return "继续修复前需要先选择顶层模块。";
    case "untrusted_contract_failure":
      return "当前证据可信度不足，无法安全地产生自动补丁。";
    default:
      break;
  }
  switch (category) {
    case "service_unavailable":
      return "由于语义服务不可用，当前没有补丁提议。";
    case "checker_gap":
      return "当前 checker 覆盖还不够权威，无法支持安全的自动补丁。";
    case "no_reliable_repair_mechanism":
      return "当前证据还不足以支持一个可靠的修复机制。";
    case "repeated_failed_mechanism":
      return "自动修复已停止，因为同一修复机制重复出现且没有改善证据。";
    case "top_module_ambiguity":
      return "继续修复前需要先选择顶层模块。";
    case "repair_budget_exhausted":
      return "自动修复已经达到限定的重试预算。";
    default:
      return null;
  }
}

function verificationOutcomeHint(outcome?: AnalysisResult["verification_outcome"]) {
  switch (outcome) {
    case "clean_verified":
      return "在当前验证范围下，执行过的 checker 已全部通过。";
    case "risk_detected":
      return "本次运行已经发现真实风险信号，仍需继续处理。";
    case "compile_blocked":
      return "编译问题阻断了功能验证，checker 证据还没来得及建立。";
    case "tb_issue":
      return "当前更像是 generated checker/testbench 基础设施的问题，而不是 DUT 行为本身。";
    case "inconclusive":
      return "当前证据还不足以支持可靠的失败归因。";
    default:
      return null;
  }
}

function stageVerificationOutcomeHint(outcome?: RepairStageResult["verification_outcome"]) {
  if (!outcome) return null;
  if (outcome === "same_failure_signature") {
    return "候选补丁自检后仍然出现同样的失败签名。";
  }
  if (outcome === "changed_failure_signature") {
    return "候选补丁自检后改变了失败签名，说明它对应的是一个实质不同的修复机制。";
  }
  return verificationOutcomeHint(outcome as AnalysisResult["verification_outcome"]);
}

function displayVerdict(label?: string, verdict?: string) {
  if (!label || !verdict) return verdict ?? "-";
  if (label.startsWith("PASS_") && verdict === "inconclusive") {
    return "不适用（未分配失败归因）";
  }
  switch (verdict) {
    case "compile_error":
      return "编译错误";
    case "tb_error":
      return "TB / Checker 错误";
    case "dut_bug":
      return "DUT 缺陷";
    case "inconclusive":
      return "结论不确定";
    default:
      return verdict;
  }
}

type AnalysisTab = "overview" | "evidence" | "details";
type RepairTab = "overview" | "actions" | "evidence" | "details" | "repairHistory" | "analysisHistory";

function tabButtonClass(active: boolean) {
  return `rounded-2xl border px-3 py-2 text-xs font-semibold tracking-[0.02em] transition-all duration-200 hover:-translate-y-[1px] active:scale-[0.98] ${
    active
      ? "border-cyan-400/60 bg-[linear-gradient(180deg,#ecfeff,#dff7ff)] text-cyan-700 shadow-[0_12px_28px_rgba(8,145,178,0.16)]"
      : "border-sky-200 bg-white/82 text-slate-500 hover:border-sky-300 hover:bg-sky-50/80 hover:text-slate-700"
  }`;
}

function metaChipClass(tone: "default" | "info" | "warn" | "success" = "default") {
  if (tone === "info") {
    return "rounded-full border border-cyan-400/35 bg-cyan-50 px-2.5 py-1 text-[11px] font-semibold text-cyan-700";
  }
  if (tone === "warn") {
    return "rounded-full border border-amber-400/35 bg-amber-50 px-2.5 py-1 text-[11px] font-semibold text-amber-700";
  }
  if (tone === "success") {
    return "rounded-full border border-emerald-400/35 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700";
  }
  return "rounded-full border border-sky-200 bg-white/88 px-2.5 py-1 text-[11px] font-semibold text-slate-700";
}

const SOFT_PANEL = "rounded-xl border border-sky-100 bg-white/80 shadow-sm";
const SOFT_PANEL_COMPACT = `${SOFT_PANEL} p-3`;
const SOFT_PANEL_REGULAR = `${SOFT_PANEL} p-4`;
const GLASS_PANEL = "rounded-2xl border border-white/80 bg-white/40 shadow-sm backdrop-blur-[2px]";

function AnalysisResultView({ result }: { result: AnalysisResult }) {
  const [activeTab, setActiveTab] = useState<AnalysisTab>("overview");
  const vcdEvidence = result.evidence.find((item) => item.kind === "vcd");
  const inferredSpecEntries = result.inferred_spec
    ? Object.entries(result.inferred_spec).filter(([key]) => key !== "behavior_contracts")
    : [];
  const behaviorContracts = Array.isArray(result.inferred_spec?.behavior_contracts)
    ? (result.inferred_spec?.behavior_contracts as Array<Record<string, unknown>>)
    : [];
  const semantics = semanticHint(result);
  const authorityHint = verificationAuthorityHint(result.verification_authority);
  const outcomeHint = verificationOutcomeHint(result.verification_outcome);
  const semanticStatusDetail = semanticStatusHint(result);
  const verdictText = displayVerdict(result.overall_label, result.verdict);
  const semanticServiceBanner =
    result.semantic_service_status && result.semantic_service_status !== "ready"
      ? {
          title: result.semantic_service_status === "disabled" ? "语义服务已禁用" : "语义服务已降级",
          body:
            result.semantic_service_issues && result.semantic_service_issues.length > 0
              ? result.semantic_service_issues.join(" | ")
              : "本次运行中，语义代理未能稳定产出可靠的结构化结果。",
        }
      : null;

  return (
    <div className="space-y-4 text-sm">
      <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-white/80 bg-white/60 p-2 shadow-sm backdrop-blur-sm">
        <div className="flex flex-wrap gap-2">
          {([
            ["overview", "总览"],
            ["evidence", "证据"],
            ["details", "深度详情"],
          ] as const).map(([tab, label]) => (
            <button
              key={tab}
              type="button"
              onClick={() => setActiveTab(tab)}
              className={tabButtonClass(activeTab === tab)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between">
          <div className="font-semibold text-slate-800">{result.summary}</div>
        <span className={`rounded px-2 py-1 text-xs ${overallBadge(result.overall_label)}`}>{overallLabelText(result.overall_label)}</span>
      </div>
      {activeTab === "overview" && (
        <div className="space-y-4">
          <div className="grid gap-2 md:grid-cols-3">
            <div className={`${SOFT_PANEL_COMPACT} text-xs text-slate-600`}>
              <div className="text-slate-500">总体结论</div>
              <div className="font-semibold text-slate-800">{overallLabelText(result.overall_label)}</div>
            </div>
            <div className={`${SOFT_PANEL_COMPACT} text-xs text-slate-600`}>
              <div className="text-slate-500">执行 / 功能</div>
              <div className="font-semibold text-slate-800">
                {executionStatusText(result.execution_status)} / {functionalStatusText(result.functional_status)}
              </div>
            </div>
            <div className={`${SOFT_PANEL_COMPACT} text-xs text-slate-600`}>
              <div className="text-slate-500">质量 / 根因 / 失败归因</div>
              <div className="font-semibold text-slate-800">
                {qualityLevelText(result.quality_level)} / {rootCauseText(result.root_cause)} /{" "}
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${badge(result.verdict)}`}>{verdictText}</span>
              </div>
            </div>
          </div>
          {(result.verification_outcome || outcomeHint) && (
            <div className={`${SOFT_PANEL_COMPACT} text-xs text-slate-600`}>
              <div className="mb-1 font-semibold text-slate-700">验证结果</div>
              <div className="font-semibold text-slate-800">{verificationOutcomeText(result.verification_outcome ?? "inconclusive")}</div>
              {outcomeHint && <div className="mt-1">{outcomeHint}</div>}
            </div>
          )}
          {semantics && (
            <div className={`${SOFT_PANEL_COMPACT} text-xs text-slate-600`}>
              <div className="mb-1 font-semibold text-slate-700">结果语义说明</div>
              <div>{semantics}</div>
            </div>
          )}
          {authorityHint && (
            <div className={`${SOFT_PANEL_COMPACT} text-xs text-slate-600`}>
              <div className="mb-1 font-semibold text-slate-700">验证权威度</div>
              <div className="font-semibold text-slate-800">{verificationAuthorityText(result.verification_authority)}</div>
              <div className="mt-1">{authorityHint}</div>
            </div>
          )}
          {result.auto_fix_skipped_reason && (
            <div className="rounded-xl border border-cyan-200 bg-cyan-50/80 p-3 text-xs text-cyan-800 shadow-sm">
              {result.auto_fix_skipped_reason}
            </div>
          )}
          {result.repair_mechanism_summary && (
            <div className={`${SOFT_PANEL_COMPACT} text-xs text-slate-600`}>
              <div className="mb-1 font-semibold text-slate-700">修复机制</div>
              <div><span className="text-slate-500">失败机制：</span> {String(result.repair_mechanism_summary.failure_mechanism ?? "-")}</div>
              <div><span className="text-slate-500">拟议改动：</span> {String(result.repair_mechanism_summary.proposed_mechanism_change ?? "-")}</div>
              <div><span className="text-slate-500">目标区域：</span> {String(result.repair_mechanism_summary.target_region ?? "-")}</div>
              <div><span className="text-slate-500">预期效果：</span> {String(result.repair_mechanism_summary.expected_effect_on_evidence ?? "-")}</div>
            </div>
          )}
          {semanticServiceBanner && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/80 p-3 text-xs text-amber-800 shadow-sm">
              <div className="mb-1 font-semibold text-amber-900">{semanticServiceBanner.title}</div>
              <div>{semanticServiceBanner.body}</div>
              {semanticStatusDetail && <div className="mt-1 text-amber-800/90">{semanticStatusDetail}</div>}
            </div>
          )}
          {!!result.verification_scope_notes?.length && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/80 p-3 text-xs text-amber-800 shadow-sm">
              <div className="mb-1 font-semibold text-amber-900">验证范围</div>
              <ul className="list-disc space-y-1 pl-5">
                {result.verification_scope_notes.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
      {activeTab === "evidence" && (
        <div className="space-y-4">
          {(result.deterministic_verdict_reason || result.judge_verdict_reason || result.guardrail_reason) && (
            <div className={`${SOFT_PANEL_COMPACT} text-xs text-slate-600`}>
              <div className="mb-2 font-semibold text-slate-700">判定轨迹</div>
              {result.deterministic_verdict_reason && (
                <div className="mb-2">
                    <div className="text-slate-500">确定性审阅器</div>
                  <div className="text-slate-800">{result.deterministic_verdict_reason}</div>
                </div>
              )}
              {result.judge_verdict_reason && (
                <div className="mb-2">
                  <div className="text-slate-500">语义判定代理</div>
                  <div className="text-slate-800">{result.judge_verdict_reason}</div>
                </div>
              )}
              {result.guardrail_reason && (
                <div>
                      <div className="text-slate-500">护栏规则</div>
                  <div className="text-slate-800">{result.guardrail_reason}</div>
                </div>
              )}
            </div>
          )}
          <div>
            <h3 className="mb-2 font-semibold text-slate-700">发现项（{result.findings.length}）</h3>
            <ul className="space-y-2">
              {result.findings.map((f) => (
                  <li key={f.id} className={SOFT_PANEL_COMPACT}>
                  <div className="font-medium text-slate-800">{f.title}</div>
                  <div className="text-slate-600">{f.detail}</div>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="mb-2 font-semibold text-slate-700">证据</h3>
            <div className="space-y-2">
              {result.evidence.map((ev) => (
                  <details key={ev.id} className={`group ${SOFT_PANEL_COMPACT} transition-all`}>
                  <summary className="cursor-pointer font-medium text-slate-700 hover:text-cyan-600">{ev.title}</summary>
                  <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-2 text-xs text-slate-600 border border-slate-100">{ev.content}</pre>
                </details>
              ))}
            </div>
          </div>
          {vcdEvidence && (
            <div>
              <h3 className="mb-2 font-semibold text-slate-700">VCD 快照</h3>
              <pre className={`${SOFT_PANEL_COMPACT} overflow-x-auto text-xs text-slate-800`}>{vcdEvidence.content}</pre>
            </div>
          )}
        </div>
      )}
      {activeTab === "details" && (
        <div className="space-y-4">
          {(result.design_intent || result.agent_understanding || result.user_spec) && (
            <div>
              <h3 className="mb-2 font-semibold text-slate-700">设计意图（Agent 理解）</h3>
              {result.user_spec && (
                <div className={`${SOFT_PANEL_COMPACT} mb-2 text-xs text-slate-600`}>
                  <div className="mb-1 text-slate-500">用户说明</div>
                  <div className="text-slate-800">{result.user_spec}</div>
                </div>
              )}
              <p className={`${SOFT_PANEL_COMPACT} text-slate-800`}>
                {result.agent_understanding ?? result.design_intent}
              </p>
              {result.spec_source && <div className="mt-2 text-xs text-slate-500">规格来源：{result.spec_source}</div>}
            </div>
          )}
          {(inferredSpecEntries.length > 0 || result.behavior_hypotheses?.length || result.testbench_source) && (
            <div className="space-y-3">
              {inferredSpecEntries.length > 0 && (
                <div>
                  <h3 className="mb-2 font-semibold text-slate-700">推断规格</h3>
                  <div className={`${SOFT_PANEL_COMPACT} text-xs text-slate-800`}>
                    {inferredSpecEntries.map(([key, value]) => (
                      <div key={key} className="mb-1 last:mb-0">
                        <span className="text-slate-500">{key}: </span>
                        <span className="text-slate-800">
                          {Array.isArray(value)
                            ? value.join(", ")
                            : typeof value === "object" && value !== null
                              ? JSON.stringify(value)
                              : String(value)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {!!behaviorContracts.length && (
                <div>
                  <h3 className="mb-2 font-semibold text-slate-700">行为契约</h3>
                  <div className={`${SOFT_PANEL_COMPACT} space-y-2 text-xs text-slate-800`}>
                    {behaviorContracts.map((contract, idx) => (
                      <div key={`${String(contract.kind)}-${idx}`} className="rounded-lg border border-slate-100 bg-slate-50/50 p-2">
                        {Object.entries(contract).map(([key, value]) => (
                          <div key={key} className="mb-1 last:mb-0">
                            <span className="text-slate-500">{key}: </span>
                            <span className="text-slate-700">{String(value)}</span>
                          </div>
                        ))}
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {!!result.behavior_hypotheses?.length && (
                <div>
                  <h3 className="mb-2 font-semibold text-slate-700">行为假设</h3>
                  <ul className={`${SOFT_PANEL_REGULAR} list-disc space-y-1 pl-8 text-xs text-slate-800`}>
                    {result.behavior_hypotheses.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}
              {result.testbench_source && (
                <div>
                  <h3 className="mb-2 font-semibold text-slate-700">生成的 Testbench</h3>
                  <details className={`group ${SOFT_PANEL_COMPACT} transition-all`}>
                    <summary className="cursor-pointer font-medium text-slate-700 hover:text-cyan-600">查看 testbench 源码</summary>
                    <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-2 text-xs text-slate-600 border border-slate-100">{result.testbench_source}</pre>
                  </details>
                </div>
              )}
            </div>
          )}
          <AgentHandoffs handoffs={result.agent_handoffs} />
          {!!result.agent_retry_trace?.length && (
            <div>
              <h3 className="mb-2 font-semibold text-slate-700">代理失败 / 重试轨迹</h3>
              <div className={`${SOFT_PANEL_COMPACT} space-y-2 text-xs text-slate-800`}>
                {result.agent_retry_trace.map((trace) => (
                  <details key={trace.agent_name} className="rounded-lg border border-slate-100 bg-slate-50/50 p-2 transition-all">
                    <summary className="cursor-pointer font-medium text-slate-700">
                      {trace.agent_name} | 状态={agentStatusText(trace.status)}
                      {trace.failure_reason ? ` | 原因=${trace.failure_reason}` : ""}
                    </summary>
                    {!!trace.model_attempts?.length && (
                      <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded-md bg-white p-2 text-[11px] text-slate-600 border border-slate-100">
                        {JSON.stringify(trace.model_attempts, null, 2)}
                      </pre>
                    )}
                  </details>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
              <div className={`${GLASS_PANEL} p-3`}>
        <div className="mb-2 text-[11px] font-bold uppercase tracking-[0.2em] text-slate-600">分析历史</div>
        <RunHistoryPane mode="analysis" embedded />
      </div>
    </div>
  );
}

export function ResultsPane() {
  const sourceCode = useEditorStore((s) => s.sourceCode);
  const editTarget = useEditorStore((s) => s.editTarget);
  const setRunHistory = useEditorStore((s) => s.setRunHistory);
  const setRepairSessionHistory = useEditorStore((s) => s.setRepairSessionHistory);
  const result = useEditorStore((s) => s.result);
  const repairSession = useEditorStore((s) => s.repairSession);
  const error = useEditorStore((s) => s.error);
  const setResult = useEditorStore((s) => s.setResult);
  const setRepairSession = useEditorStore((s) => s.setRepairSession);
  const setError = useEditorStore((s) => s.setError);
  const setActiveTaskId = useEditorStore((s) => s.setActiveTaskId);
  const setRunState = useEditorStore((s) => s.setRunState);
  const [pendingAction, setPendingAction] = useState<"approve" | "reject" | "manual" | "cancel" | null>(null);
  const [actionFeedback, setActionFeedback] = useState<{ tone: "success" | "error"; message: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([listRuns(15), listRepairSessions(15)])
      .then(([runs, sessions]) => {
        if (cancelled) return;
        setRunHistory(runs);
        setRepairSessionHistory(sessions);
      })
      .catch((error) => {
        if (cancelled) return;
        setError(error instanceof Error ? error.message : "加载历史记录失败。");
      });
    return () => {
      cancelled = true;
    };
  }, [setError, setRepairSessionHistory, setRunHistory]);
  const [activeRepairTab, setActiveRepairTab] = useState<RepairTab>("actions");

  const pendingProposal: RepairProposal | undefined = repairSession?.proposals.find(
    (item) => item.status === "pending_confirmation",
  );
  const stageResult = repairSession?.latest_stage_result;
  const progress = useMemo(() => progressPercent(repairSession?.current_stage), [repairSession?.current_stage]);
  const currentActivity = pendingAction
    ? actionLabel(pendingAction, repairSession?.current_stage)
    : prettifyTimelineItem(repairSession?.timeline.at(-1));
  const manualContinueAllowed =
    stageResult?.recovery_mode !== "select_top_module_required" &&
    stageResult?.recovery_mode !== "retry_later_service_issue";
  const canManualContinue = Boolean(
    repairSession &&
      repairSession.current_stage !== "done" &&
      repairSession.status !== "completed" &&
      manualContinueAllowed,
  );
  const blockedNoProposal = Boolean(!pendingProposal && stageResult?.status === "blocked");
  const canCancelSession = Boolean(
    repairSession &&
      repairSession.current_stage !== "done" &&
      repairSession.status !== "completed",
  );
  const blockedReasonText =
    proposalBlockedLabel(stageResult?.proposal_withheld_reason, stageResult?.blocked_reason_category) ?? stageResult?.summary ?? null;
  const editingTargetLabel = editTarget === "tb" ? "TB / Checker" : "DUT / RTL";
  const proposalTargetLabel = pendingProposal?.target
    ? pendingProposal.target === "tb"
      ? "TB 补丁"
      : pendingProposal.target === "style"
        ? "风格补丁"
        : "DUT 补丁"
    : null;

  useEffect(() => {
    if (!actionFeedback) return undefined;
    const timer = window.setTimeout(() => setActionFeedback(null), 3200);
    return () => window.clearTimeout(timer);
  }, [actionFeedback]);

  useEffect(() => {
    if (!repairSession) {
      setActiveRepairTab("overview");
      return;
    }
    setActiveRepairTab("actions");
  }, [repairSession?.session_id]);

  const handleApprove = async () => {
    if (!repairSession || !pendingProposal) return;
    setPendingAction("approve");
    try {
      const taskId = await submitApproveProposal(repairSession.session_id, {
        proposal_id: pendingProposal.proposal_id,
      });
      setActiveTaskId(taskId);
      setRunState(true);
      setError(undefined);
      setActionFeedback({
        tone: "success",
        message: "Patch application task submitted. Please wait for re-verification...",
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "确认补丁失败。");
      setActionFeedback({
        tone: "error",
        message: err instanceof Error ? err.message : "确认补丁失败。",
      });
    } finally {
      setPendingAction(null);
    }
  };

  const handleReject = async () => {
    if (!repairSession || !pendingProposal) return;
    setPendingAction("reject");
    try {
      const next = await rejectRepairProposal(repairSession.session_id, { proposal_id: pendingProposal.proposal_id });
      setRepairSession(next);
      setResult(next.latest_stage_result?.analysis_result ?? undefined);
      setError(undefined);
      setActionFeedback({
        tone: "success",
        message: "补丁已拒绝。当前会话已暂停，等待下一步操作。",
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "拒绝补丁失败。");
      setActionFeedback({
        tone: "error",
        message: err instanceof Error ? err.message : "拒绝补丁失败。",
      });
    } finally {
      setPendingAction(null);
    }
  };

  const handleManualContinue = async () => {
    if (!repairSession) return;
    setPendingAction("manual");
    try {
      const taskId = await submitManualEdit(repairSession.session_id, {
        edited_source_code: sourceCode,
        edit_target: editTarget,
      });
      setActiveTaskId(taskId);
      setRunState(true);
      setError(undefined);
      setActionFeedback({
        tone: "success",
        message: "Manual edits submitted. Re-verifying...",
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "使用手动修改继续失败。");
      setActionFeedback({
        tone: "error",
        message: err instanceof Error ? err.message : "使用手动修改继续失败。",
      });
    } finally {
      setPendingAction(null);
    }
  };

  const handleCancel = async () => {
    if (!repairSession) return;
    setPendingAction("cancel");
    try {
      const next = await cancelRepairSession(repairSession.session_id);
      setRepairSession(next);
      setResult(next.latest_stage_result?.analysis_result ?? undefined);
      setError(undefined);
      setActionFeedback({
        tone: "success",
        message: "修复会话已结束。你可以在历史记录里回看，或重新发起一个新会话。",
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "结束修复会话失败。");
      setActionFeedback({
        tone: "error",
        message: err instanceof Error ? err.message : "结束修复会话失败。",
      });
    } finally {
      setPendingAction(null);
    }
  };

  const actionPanelTitle = pendingProposal ? "决策栏" : "下一步操作";

  return (
    <section className="results-surface flex min-h-0 flex-1 flex-col gap-3">
      <h2 className="text-sm font-semibold uppercase tracking-[0.18em] text-slate-600">
        {repairSession ? "修复工作台" : "结构化结果"}
      </h2>
      <div className="min-h-0 flex-1 overflow-auto rounded-[28px] border border-white/80 bg-white/84 p-4 shadow-[0_24px_60px_rgba(148,163,184,0.2)] backdrop-blur">
        {error && <div className="mb-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm font-medium text-rose-800 shadow-sm">{error}</div>}
        {!repairSession && !result && !error && (
          <p className="py-8 text-center text-sm font-medium text-slate-600">启动一个修复会话后，这里会展示阶段证据、决策和补丁提议。</p>
        )}
        {repairSession && (
          <div className="space-y-4 text-sm">
            <div className="rounded-[30px] border border-white/90 bg-[linear-gradient(145deg,rgba(255,255,255,0.98),rgba(236,247,255,0.92))] p-5 shadow-[0_28px_72px_rgba(148,163,184,0.18)] ring-1 ring-sky-100/70">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-4">
                  <div className="text-[11px] font-bold uppercase tracking-[0.28em] text-cyan-700/80">当前阶段</div>
                  <div className="mt-1 text-2xl font-bold tracking-tight text-slate-900">{stageLabel(repairSession.current_stage)}</div>
                  <div className="mt-4 flex flex-wrap gap-2">
                    <span className={metaChipClass("info")}>当前编辑：{editingTargetLabel}</span>
                    <span className={metaChipClass()}>会话：{sessionStatusLabel(repairSession.status, stageResult?.status, stageResult?.recovery_mode)}</span>
                    {proposalTargetLabel && (
                      <span className={metaChipClass("success")}>待处理：{proposalTargetLabel}</span>
                    )}
                    {blockedNoProposal && blockedReasonText && (
                      <span className={metaChipClass("warn")}>阻塞：需要人工处理</span>
                    )}
                  </div>
                </div>
                <div className="rounded-[24px] border border-sky-100 bg-white/78 px-5 py-4 text-right shadow-[0_14px_32px_rgba(148,163,184,0.14)] backdrop-blur-sm">
                  <div className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-600">阶段状态</div>
                  <div className="mt-1 text-lg font-bold text-slate-800">
                    {stageStatusLabel(stageResult?.status, stageResult?.recovery_mode)}
                  </div>
                </div>
              </div>
              <div className="mt-6 rounded-[24px] border border-sky-100/60 bg-white/55 p-2 shadow-[inset_0_1px_0_rgba(255,255,255,0.9)]">
                <div className="mb-2 flex items-center justify-end text-[11px] font-semibold text-slate-600">
                  {repairSession.current_stage === "blocked" ? "已阻塞" : `进度 ${progress}%`}
                </div>
                <div className="h-3 overflow-hidden rounded-full bg-sky-100/80">
                  <div
                    className={`h-full rounded-full transition-all duration-700 ${
                      pendingAction
                        ? "animate-pulse bg-gradient-to-r from-cyan-400 to-sky-400"
                        : repairSession.current_stage === "blocked"
                          ? "bg-gradient-to-r from-rose-400 to-amber-400"
                          : "bg-gradient-to-r from-cyan-400 via-sky-400 to-blue-500"
                    }`}
                    style={{ width: `${progress}%` }}
                  />
                </div>
              </div>
              <div className="mt-5 grid gap-2 md:grid-cols-5">
                {STAGE_ORDER.map((stage) => {
                  const reached = progressPercent(stage) <= progress || stage === repairSession.current_stage;
                  const active = repairSession.current_stage === stage;
                  return (
                    <div
                      key={stage}
                      className={`rounded-xl border px-3 py-2 text-center text-xs font-semibold transition-all duration-300 ${
                        active
                          ? "border-cyan-300 bg-cyan-50 text-cyan-700 shadow-[0_8px_20px_rgba(34,211,238,0.15)] ring-1 ring-cyan-200"
                          : reached
                            ? "border-sky-100 bg-white/80 text-slate-700 shadow-sm"
                            : "border-transparent bg-slate-50/60 text-slate-600"
                      }`}
                    >
                      {stageLabel(stage)}
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-white/80 bg-white/60 p-2 shadow-sm backdrop-blur-sm">
              <div className="flex flex-wrap gap-2">
                {([
                  ["overview", "总览"],
                  ["actions", pendingProposal ? "待处理补丁" : "决策"],
                  ["evidence", "证据"],
                  ["details", "深度详情"],
                ] as const).map(([tab, label]) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setActiveRepairTab(tab)}
                    className={tabButtonClass(activeRepairTab === tab)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap gap-2">
                {([
                  ["repairHistory", "修复历史"],
                  ["analysisHistory", "分析历史"],
                ] as const).map(([tab, label]) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setActiveRepairTab(tab as RepairTab)}
                    className={tabButtonClass(activeRepairTab === (tab as RepairTab))}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {actionFeedback && (
              <div
                className={`rounded-xl border px-3 py-2 text-sm shadow-sm ${
                  actionFeedback.tone === "success"
                    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                    : "border-rose-200 bg-rose-50 text-rose-800"
                }`}
                aria-live="polite"
              >
                {actionFeedback.message}
              </div>
            )}

            {activeRepairTab === "overview" && (
              <div className="space-y-4">
                <div className="grid gap-2 md:grid-cols-3">
                  <div className={SOFT_PANEL_COMPACT}>
                    <div className="text-sm text-slate-600">会话状态</div>
                    <div className="font-semibold text-slate-800">
                      {sessionStatusLabel(repairSession.status, stageResult?.status, stageResult?.recovery_mode)}
                    </div>
                  </div>
                  <div className={SOFT_PANEL_COMPACT}>
                    <div className="text-sm text-slate-600">当前目标</div>
                    <div className="font-semibold text-slate-800">{stageResult?.summary ?? "当前还没有阶段结果。"}</div>
                  </div>
                  <div className={SOFT_PANEL_COMPACT}>
                    <div className="text-sm text-slate-600">当前动作</div>
                    <div className="font-semibold text-slate-800">{currentActivity}</div>
                  </div>
                  {blockedReasonText && blockedNoProposal && (
                    <div className="rounded-xl border border-amber-200 bg-amber-50/80 p-3 md:col-span-3 shadow-sm">
                      <div className="text-sm text-slate-600">阻塞原因</div>
                      <div className="font-semibold text-amber-900">{blockedReasonText}</div>
                    </div>
                  )}
                </div>
                {stageResult?.analysis_result && (
                  <div className={`${GLASS_PANEL} p-4`}>
                    <div className="mb-3 text-[11px] font-bold uppercase tracking-[0.2em] text-slate-600">阶段分析快照</div>
                    <AnalysisResultView result={stageResult.analysis_result} />
                  </div>
                )}
              </div>
            )}

            {activeRepairTab === "actions" && (
              <div className="space-y-4">
                <div className={SOFT_PANEL_REGULAR}>
                  <div className="mb-3 font-semibold text-slate-800">{actionPanelTitle}</div>
                  {blockedReasonText && blockedNoProposal && (
                    <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50/80 p-3">
                      <div className="text-[11px] font-bold uppercase tracking-[0.18em] text-amber-700/80">阻塞原因</div>
                      <div className="mt-1 text-sm font-semibold text-amber-900">{blockedReasonText}</div>
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2">
                    {pendingProposal && (
                      <>
                        <button
                          type="button"
                          onClick={handleApprove}
                          disabled={pendingAction !== null}
                          className={`rounded-lg px-4 py-2 text-xs font-bold text-white shadow-md transition-all active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-40 ${
                            pendingAction === "approve" ? "animate-pulse bg-cyan-400" : "bg-gradient-to-r from-cyan-500 to-sky-500 hover:shadow-lg hover:shadow-cyan-200"
                          }`}
                        >
                          <span className="inline-flex items-center gap-2">
                            {pendingAction === "approve" && <span className="h-3 w-3 animate-spin rounded-full border-2 border-white border-t-transparent" />}
                            {pendingAction === "approve" ? "应用中..." : "确认并继续"}
                          </span>
                        </button>
                        <button
                          type="button"
                          onClick={handleReject}
                          disabled={pendingAction !== null}
                          className={`rounded-lg border border-rose-200 bg-white px-4 py-2 text-xs font-semibold text-rose-600 shadow-sm transition-all active:scale-[0.98] disabled:opacity-40 ${
                            pendingAction === "reject" ? "animate-pulse bg-rose-50" : "hover:bg-rose-50 hover:border-rose-300"
                          }`}
                        >
                          <span className="inline-flex items-center gap-2">
                            {pendingAction === "reject" && <span className="h-3 w-3 animate-spin rounded-full border-2 border-rose-600 border-t-transparent" />}
                            {pendingAction === "reject" ? "拒绝中..." : "拒绝"}
                          </span>
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      onClick={handleManualContinue}
                      disabled={pendingAction !== null || !canManualContinue}
                      className={`rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 shadow-sm transition-all active:scale-[0.98] ${
                        pendingAction === "manual" ? "animate-pulse bg-slate-50" : "hover:bg-slate-50 hover:border-slate-300"
                      }`}
                    >
                      <span className="inline-flex items-center gap-2">
                        {pendingAction === "manual" && <span className="h-3 w-3 animate-spin rounded-full border-2 border-slate-600 border-t-transparent" />}
                        {pendingAction === "manual" ? "继续中..." : "使用我的修改并继续"}
                      </span>
                    </button>
                    {canCancelSession && (
                      <button
                        type="button"
                        onClick={handleCancel}
                        disabled={pendingAction !== null}
                        className={`rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-600 shadow-sm transition-all active:scale-[0.98] ${
                          pendingAction === "cancel" ? "animate-pulse bg-slate-50" : "hover:bg-slate-50 hover:text-slate-700"
                        }`}
                      >
                        <span className="inline-flex items-center gap-2">
                          {pendingAction === "cancel" && <span className="h-3 w-3 animate-spin rounded-full border-2 border-slate-400 border-t-transparent" />}
                          {pendingAction === "cancel" ? "结束中..." : "结束会话"}
                        </span>
                      </button>
                    )}
                  </div>
                  {stageResult?.auto_fix_skipped_reason && (
                    <div className="mt-3 rounded-lg border border-cyan-100 bg-cyan-50/50 p-2 text-xs text-cyan-700 italic">
                      {stageResult.auto_fix_skipped_reason}
                    </div>
                  )}
                </div>

                {pendingProposal && (
                  <div className={SOFT_PANEL_REGULAR}>
                    <div className="mb-3 font-semibold text-slate-800">补丁提议摘要</div>
                    <div className="grid gap-4 md:grid-cols-2">
                      <div className="space-y-1 text-xs text-slate-600">
                        <div><span className="font-semibold text-slate-500">目标：</span> <span className="text-slate-800 font-medium">{pendingProposal.target}</span></div>
                        <div><span className="font-semibold text-slate-500">阶段：</span> <span className="text-slate-800 font-medium">{pendingProposal.stage}</span></div>
                        <div><span className="font-semibold text-slate-500">机制：</span> <span className="text-slate-800 font-medium">{pendingProposal.summary}</span></div>
                        <div><span className="font-semibold text-slate-500">原因：</span> <span className="text-slate-800 font-medium">{pendingProposal.reason}</span></div>
                        {pendingProposal.expected_effect_on_evidence && (
                          <div><span className="font-semibold text-slate-500">预期：</span> <span className="text-slate-800 font-medium">{pendingProposal.expected_effect_on_evidence}</span></div>
                        )}
                      </div>
                      <div className="rounded-lg bg-slate-50/80 p-3 text-xs text-slate-600 border border-slate-100">
                        <div className="mb-1 font-semibold uppercase tracking-wider text-[11px] text-slate-600">风险提示</div>
                        <ul className="list-disc pl-4 space-y-1">
                          {(pendingProposal.risk_notes.length ? pendingProposal.risk_notes : ["暂无额外风险提示。"]).map((item) => (
                            <li key={item} className="text-slate-700">{item}</li>
                          ))}
                        </ul>
                      </div>
                    </div>
                  </div>
                )}

                {stageResult?.repair_mechanism && (
                  <div className={SOFT_PANEL_REGULAR}>
                    <div className="mb-3 font-semibold text-slate-800">修复机制</div>
                    <div className="space-y-2 text-xs text-slate-600">
                      <div><span className="font-semibold text-slate-500">失败机制：</span> <span className="text-slate-800">{String(stageResult.repair_mechanism.failure_mechanism ?? "-")}</span></div>
                      <div><span className="font-semibold text-slate-500">拟议改动：</span> <span className="text-slate-800">{String(stageResult.repair_mechanism.proposed_mechanism_change ?? "-")}</span></div>
                      <div><span className="font-semibold text-slate-500">目标区域：</span> <span className="text-slate-800">{String(stageResult.repair_mechanism.target_region ?? "-")}</span></div>
                      <div><span className="font-semibold text-slate-500">预期效果：</span> <span className="text-slate-800">{String(stageResult.repair_mechanism.expected_effect_on_evidence ?? "-")}</span></div>
                      {stageResult.verification_outcome && (
                        <div>
                          <span className="font-semibold text-slate-500">机制结果：</span>{" "}
                          <span className="text-cyan-700 font-bold">{stageVerificationOutcomeHint(stageResult.verification_outcome) ?? stageResult.verification_outcome}</span>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}

            {activeRepairTab === "evidence" && (
              <div className="space-y-4">
                <div>
                  <h3 className="mb-2 font-semibold text-slate-700">阶段证据</h3>
                  <div className="space-y-2">
                    {(stageResult?.findings ?? []).map((finding) => (
                      <div key={finding.id} className={SOFT_PANEL_COMPACT}>
                        <div className="font-medium text-slate-800">{finding.title}</div>
                        <div className="text-slate-600">{finding.detail}</div>
                      </div>
                    ))}
                    {!(stageResult?.findings?.length) && (
                      <div className="rounded-xl border border-slate-100 bg-slate-50/50 p-4 text-center text-sm text-slate-600">当前阶段没有发现项。</div>
                    )}
                  </div>
                </div>

                <div className={SOFT_PANEL_REGULAR}>
                  <h3 className="mb-3 font-semibold text-slate-700">修复时间线</h3>
                  <ul className="space-y-2 text-xs text-slate-600">
                    {repairSession.timeline.map((item, idx) => (
                      <li key={`${item}-${idx}`} className="flex items-start gap-3">
                        <span className="mt-1 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-cyan-400 shadow-[0_0_8px_rgba(34,211,238,0.5)]"></span>
                        <span>{prettifyTimelineItem(item)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            )}

            {activeRepairTab === "details" && (
              <details className={`group ${SOFT_PANEL_REGULAR} transition-all`} open>
                <summary className="cursor-pointer font-semibold text-slate-800 hover:text-cyan-600">详细信息</summary>
                <div className="mt-4 space-y-4">
                  {!!stageResult?.evidence?.length && (
                    <div>
                      <h4 className="mb-3 text-[11px] font-bold uppercase tracking-[0.15em] text-slate-600">证据数据</h4>
                      <div className="space-y-2">
                        {stageResult.evidence.map((ev) => (
                          <details key={ev.id} className="rounded-lg border border-slate-100 bg-slate-50/50 p-2">
                            <summary className="cursor-pointer font-medium text-slate-700">{ev.title}</summary>
                            <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded-md bg-white p-2 text-[11px] text-slate-600 border border-slate-50">{ev.content}</pre>
                          </details>
                        ))}
                      </div>
                    </div>
                  )}
                  {stageResult?.analysis_result && (
                    <div className="rounded-xl bg-slate-50/30 p-1">
                       <AnalysisResultView result={stageResult.analysis_result} />
                    </div>
                  )}
                </div>
              </details>
            )}

            {activeRepairTab === "repairHistory" && (
              <div className={`${GLASS_PANEL} p-4`}>
                <RunHistoryPane mode="repair" embedded />
              </div>
            )}

            {activeRepairTab === "analysisHistory" && (
              <div className={`${GLASS_PANEL} p-4`}>
                <RunHistoryPane mode="analysis" embedded />
              </div>
            )}
          </div>
        )}
        {!repairSession && result && <AnalysisResultView result={result} />}
      </div>
    </section>
  );
}

