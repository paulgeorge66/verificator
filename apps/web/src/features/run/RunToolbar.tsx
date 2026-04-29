import { useEffect, useRef, useState } from "react";
import { useEditorStore } from "../editor/editorStore";
import { checkSemanticHealth, submitRepairSession, getTaskStatus, getRepairSession, listRepairSessions, listRuns } from "../../lib/api";
import type { SemanticHealthSnapshot } from "../../lib/types";

const STAGE_MAP: Record<string, string> = {
  "static_analysis": "静态规则检查",
  "analyst": "语义意图推断",
  "tb_coder": "生成测试平台",
  "tb_retry": "测试平台自愈",
  "compile_repair": "编译错误修复",
  "tb_repair": "验证逻辑修复",
  "functional_repair": "功能缺陷修复",
  "judge": "综合判定",
  "reviewer": "仿真日志分析",
  "fix": "修复补丁生成",
  "critic": "补丁自我审阅",
  "pending": "正在准备",
  "running": "正在处理"
};

function semanticStatusLabel(snapshot: SemanticHealthSnapshot | null) {
  if (snapshot?.status === "ready") return "正常";
  if (snapshot?.status === "disabled") return "已禁用";
  if (snapshot?.status === "degraded") return "已降级";
  return snapshot?.status ?? "";
}

function semanticShortMessage(snapshot: SemanticHealthSnapshot | null) {
  if (!snapshot) return null;
  if (snapshot.status === "disabled") return "仅运行基础检查，自动修复不可用。";
  if (snapshot.status !== "degraded") return null;
  switch (snapshot.service_unavailable_reason) {
    case "schema_incompatible":
      return "当前模型不兼容结构化输出，自动修复不可靠。";
    case "budget_exhausted":
      return "模型额度不足，自动修复暂不可用。";
    case "auth_error":
      return "模型鉴权失败，请检查密钥配置。";
    case "timeout":
      return "语义服务响应超时，请稍后重试。";
    default:
      return "语义服务暂时不稳定，自动修复可能不可靠。";
  }
}

export function RunToolbar() {
  const dutSourceCode = useEditorStore((s) => s.dutSourceCode);
  const topModule = useEditorStore((s) => s.topModule);
  const userSpec = useEditorStore((s) => s.userSpec);
  const isRunning = useEditorStore((s) => s.isRunning);
  const activeTaskId = useEditorStore((s) => s.activeTaskId);
  const taskProgress = useEditorStore((s) => s.taskProgress);
  
  const setTopModule = useEditorStore((s) => s.setTopModule);
  const setUserSpec = useEditorStore((s) => s.setUserSpec);
  const setRunState = useEditorStore((s) => s.setRunState);
  const setActiveTaskId = useEditorStore((s) => s.setActiveTaskId);
  const setTaskProgress = useEditorStore((s) => s.setTaskProgress);
  const setResult = useEditorStore((s) => s.setResult);
  const setRepairSession = useEditorStore((s) => s.setRepairSession);
  const setRunHistory = useEditorStore((s) => s.setRunHistory);
  const setRepairSessionHistory = useEditorStore((s) => s.setRepairSessionHistory);
  const setStoreSemanticHealth = useEditorStore((s) => s.setSemanticHealth);
  const setError = useEditorStore((s) => s.setError);

  const [timeoutSec, setTimeoutSec] = useState(8);
  const [autoApplyProposals, setAutoApplyProposals] = useState(false);
  const [semanticHealth, setSemanticHealth] = useState<SemanticHealthSnapshot | null>(null);
  const [healthMessage, setHealthMessage] = useState<string | null>(null);
  const completionClearTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const moduleNames = Array.from(dutSourceCode.matchAll(/\bmodule\s+([a-zA-Z_][a-zA-Z0-9_]*)/g)).map(
    (m) => m[1],
  );
  const uniqueModules = Array.from(new Set(moduleNames));
  const topMissing = !!topModule.trim() && !uniqueModules.includes(topModule.trim());
  const topSelectionRequired = uniqueModules.length > 1 && !topModule.trim();
  const runBlockedByTopSelection = topSelectionRequired || topMissing;

  useEffect(() => {
    let cancelled = false;
    checkSemanticHealth(false)
      .then((snapshot) => {
        if (!cancelled) {
          setSemanticHealth(snapshot);
          setStoreSemanticHealth(snapshot);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setSemanticHealth(null);
          setStoreSemanticHealth(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Poll for task progress
  useEffect(() => {
    if (!activeTaskId || !isRunning) return;

    let pollInterval = setInterval(async () => {
      try {
        const status = await getTaskStatus(activeTaskId);
        setTaskProgress(status);

        if (status.status === "completed") {
          clearInterval(pollInterval);
          if (status.result_id) {
            const session = await getRepairSession(status.result_id);
            setRepairSession(session);
            setResult(session.latest_stage_result?.analysis_result ?? undefined);
            
            const [runs, sessions] = await Promise.all([listRuns(15), listRepairSessions(15)]);
            setRunHistory(runs);
            setRepairSessionHistory(sessions);
          }
          // Only stop animation when data is actually loaded, and never clear a newer task.
          if (completionClearTimerRef.current) {
            clearTimeout(completionClearTimerRef.current);
          }
          const completedTaskId = activeTaskId;
          completionClearTimerRef.current = setTimeout(() => {
            const currentTaskId = useEditorStore.getState().activeTaskId;
            if (currentTaskId !== completedTaskId) return;
            setRunState(false);
            setActiveTaskId(undefined);
            setTaskProgress(undefined);
          }, 300);
        } else if (status.status === "failed") {
          clearInterval(pollInterval);
          setError(status.error || "任务执行失败。");
          setRunState(false);
          setActiveTaskId(undefined);
          setTaskProgress(undefined);
        }
      } catch (err) {
        console.error("Polling error:", err);
      }
    }, 1000);

    return () => {
      clearInterval(pollInterval);
    };
  }, [activeTaskId, isRunning]);

  useEffect(
    () => () => {
      if (completionClearTimerRef.current) {
        clearTimeout(completionClearTimerRef.current);
      }
    },
    [],
  );

  const semanticStatusText = semanticStatusLabel(semanticHealth);
  const semanticSummary = semanticShortMessage(semanticHealth);

  const handleRun = async () => {
    if (completionClearTimerRef.current) {
      clearTimeout(completionClearTimerRef.current);
      completionClearTimerRef.current = null;
    }
    setRunState(true);
    setError(undefined);
    setHealthMessage(null);
    setTaskProgress({ status: "pending", progress: 0, summary: "正在提交任务..." });
    
    try {
      if (runBlockedByTopSelection) {
        setError(
          topMissing
            ? `当前源码中找不到顶层模块 \`${topModule}\`。`
            : "检测到多个模块。开始分阶段修复前请先指定 Top。",
        );
        setRunState(false);
        return;
      }

      const taskId = await submitRepairSession({
        source_code: dutSourceCode,
        language: "systemverilog",
        top_module: topModule || undefined,
        user_context: userSpec.trim() ? userSpec : undefined,
        simulator: "icarus",
        timeout_sec: timeoutSec,
        auto_apply_proposals: autoApplyProposals,
        include_dirs: [],
        extra_files: {},
      });
      
      setActiveTaskId(taskId);
    } catch (error) {
      setError(error instanceof Error ? error.message : "未知错误");
      setRunState(false);
      setTaskProgress(undefined);
    }
  };

  const currentStageZH = taskProgress?.current_stage ? (STAGE_MAP[taskProgress.current_stage] || taskProgress.current_stage) : "准备中";

  return (
    <div className="toolbar-surface flex flex-col gap-3 rounded-[24px] border border-white/80 bg-white/82 p-3 shadow-[0_24px_60px_rgba(138,169,196,0.18)] backdrop-blur">
      {isRunning && taskProgress && (
        <div className="mb-1 space-y-1.5 px-1">
          <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-[0.22em] text-slate-500">
            <span className="flex items-center gap-2">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-400"></span>
              {currentStageZH}
            </span>
            <span>{taskProgress.progress}%</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-sky-100">
            <div 
              className="h-full bg-gradient-to-r from-sky-500 via-cyan-400 to-teal-300 transition-all duration-500 ease-out"
              style={{ width: `${taskProgress.progress}%` }}
            ></div>
          </div>
        </div>
      )}
      
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex min-w-[280px] flex-1 flex-col gap-1 text-sm text-slate-700">
          手动模块说明（可选）
          <input
            value={userSpec}
            onChange={(e) => setUserSpec(e.target.value)}
            placeholder="描述期望行为、协议约束、复位语义等..."
            className="rounded-xl border border-sky-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-[inset_0_1px_0_rgba(255,255,255,0.9)] transition-colors placeholder:text-slate-400 focus:border-cyan-400 focus:outline-none"
          />
        </label>
        <label className="flex min-w-[180px] flex-col gap-1 text-sm text-slate-700">
          顶层模块（可选）
          <input
            className="rounded-xl border border-sky-200 bg-white px-3 py-2 text-slate-800 shadow-[inset_0_1px_0_rgba(255,255,255,0.9)] transition-colors placeholder:text-slate-400 focus:border-cyan-400 focus:outline-none"
            value={topModule}
            onChange={(e) => setTopModule(e.target.value)}
            placeholder="输入顶层模块"
          />
        </label>
        <label className="flex w-[128px] flex-col gap-1 text-sm text-slate-700">
          超时（秒）
          <input
            type="number"
            min={1}
            max={30}
            value={timeoutSec}
            onChange={(e) => setTimeoutSec(Math.max(1, Math.min(30, Number(e.target.value))))}
            className="rounded-xl border border-sky-200 bg-white px-3 py-2 text-slate-800 shadow-[inset_0_1px_0_rgba(255,255,255,0.9)] transition-colors focus:border-cyan-400 focus:outline-none"
          />
        </label>
        <label className="order-4 flex h-[42px] min-w-[210px] items-center gap-2 rounded-xl border border-sky-200 bg-white/88 px-3 text-sm font-medium text-slate-700 shadow-[0_10px_24px_rgba(148,163,184,0.12)]">
          <input
            type="checkbox"
            checked={autoApplyProposals}
            onChange={(e) => setAutoApplyProposals(e.target.checked)}
            className="h-4 w-4 rounded border-sky-300 bg-white text-cyan-500 focus:ring-cyan-500"
          />
          自动应用补丁
        </label>
        <button
          onClick={handleRun}
          disabled={isRunning || runBlockedByTopSelection}
          className="order-5 h-[42px] min-w-[132px] rounded-xl bg-[linear-gradient(135deg,#0284c7,#22d3ee)] px-4 py-2 font-bold tracking-[0.02em] text-white shadow-[0_18px_32px_rgba(14,165,233,0.32)] ring-1 ring-cyan-300/40 transition-all hover:-translate-y-[1px] hover:shadow-[0_22px_36px_rgba(6,182,212,0.36)] hover:ring-cyan-300/70 disabled:cursor-not-allowed disabled:opacity-60 active:scale-95"
        >
          {isRunning ? "正在分析..." : "开始修复"}
        </button>
      </div>
      {semanticHealth && semanticHealth.status !== "ready" && (
        <p className="rounded-xl border border-amber-300/70 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-700">
          语义服务：{semanticStatusText}。{healthMessage || semanticSummary}
        </p>
      )}
    </div>
  );
}
