import { useEffect, useState } from "react";
import { deleteRepairSession, deleteRun, getRepairSession, getRun, listRepairSessions, listRuns } from "../../lib/api";
import { useEditorStore } from "../editor/editorStore";

function sessionStatusText(status?: string) {
  switch (status) {
    case "paused":
      return "已暂停";
    case "blocked":
      return "已阻塞";
    case "completed":
      return "已完成";
    case "running":
      return "运行中";
    default:
      return status ?? "-";
  }
}

function stageText(stage?: string) {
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
      return stage ?? "-";
  }
}

function verdictText(verdict?: string) {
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
      return verdict ?? "-";
  }
}

function itemCardClass(active: boolean) {
  return `rounded-xl border p-2 transition-all duration-200 ${
    active
      ? "border-cyan-300 bg-cyan-50 shadow-[0_8px_20px_rgba(34,211,238,0.12)] ring-1 ring-cyan-100"
      : "border-sky-100 bg-white/70 hover:border-sky-200 hover:bg-white/90 shadow-sm"
  }`;
}

interface RunHistoryPaneProps {
  mode?: "combined" | "repair" | "analysis";
  embedded?: boolean;
  autoLoad?: boolean;
}

export function RunHistoryPane({ mode = "combined", embedded = false, autoLoad = !embedded }: RunHistoryPaneProps) {
  const [collapsed, setCollapsed] = useState(false);
  const runHistory = useEditorStore((s) => s.runHistory);
  const repairSessionHistory = useEditorStore((s) => s.repairSessionHistory);
  const currentResult = useEditorStore((s) => s.result);
  const currentRepairSession = useEditorStore((s) => s.repairSession);
  const setRunHistory = useEditorStore((s) => s.setRunHistory);
  const setRepairSessionHistory = useEditorStore((s) => s.setRepairSessionHistory);
  const setResult = useEditorStore((s) => s.setResult);
  const setRepairSession = useEditorStore((s) => s.setRepairSession);
  const setError = useEditorStore((s) => s.setError);
  const showRepairHistory = mode === "combined" || mode === "repair";
  const showAnalysisHistory = mode === "combined" || mode === "analysis";
  const hasAnyHistory =
    (showRepairHistory && repairSessionHistory.length > 0) || (showAnalysisHistory && runHistory.length > 0);

  useEffect(() => {
    if (!autoLoad) return;
    let mounted = true;
    const tasks: Promise<void>[] = [];

    if (showRepairHistory) {
      tasks.push(
        listRepairSessions(15).then((sessions) => {
          if (mounted) setRepairSessionHistory(sessions);
        }),
      );
    }

    if (showAnalysisHistory) {
      tasks.push(
        listRuns(15).then((runs) => {
          if (mounted) setRunHistory(runs);
        }),
      );
    }

    Promise.all(tasks).catch((err) => {
      if (mounted) setError(err instanceof Error ? err.message : "加载历史记录失败。");
    });
    return () => {
      mounted = false;
    };
  }, [autoLoad, setError, setRepairSessionHistory, setRunHistory, showAnalysisHistory, showRepairHistory]);

  const openSession = async (sessionId: string) => {
    try {
      const detail = await getRepairSession(sessionId);
      setRepairSession(detail);
      setResult(detail.latest_stage_result?.analysis_result ?? undefined);
      setError(undefined);
    } catch (error) {
      setError(error instanceof Error ? error.message : "打开修复会话失败。");
    }
  };

  const openRun = async (runId: string) => {
    try {
      const detail = await getRun(runId);
      setResult(detail);
      setRepairSession(undefined);
      setError(undefined);
    } catch (error) {
      setError(error instanceof Error ? error.message : "打开分析记录失败。");
    }
  };

  const removeRun = async (runId: string) => {
    try {
      await deleteRun(runId);
      setRunHistory(runHistory.filter((item) => item.run_id !== runId));
      if (currentResult?.run_id === runId) {
        setResult(undefined);
      }
      setError(undefined);
    } catch (error) {
      setError(error instanceof Error ? error.message : "删除分析记录失败。");
    }
  };

  const removeRepairSession = async (sessionId: string) => {
    try {
      await deleteRepairSession(sessionId);
      setRepairSessionHistory(repairSessionHistory.filter((item) => item.session_id !== sessionId));
      if (currentRepairSession?.session_id === sessionId) {
        setRepairSession(undefined);
        setResult(undefined);
      }
      setError(undefined);
    } catch (error) {
      setError(error instanceof Error ? error.message : "删除修复会话失败。");
    }
  };

  const repairHistoryContent = (
    <div className="history-surface">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="text-[11px] font-bold uppercase tracking-wider text-slate-600">修复会话</div>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-bold text-slate-600">
          {repairSessionHistory.length}
        </span>
      </div>
      {repairSessionHistory.length === 0 ? (
        <p className="py-2 text-sm text-slate-500">还没有修复会话。</p>
      ) : (
        <ul className={`${embedded ? "max-h-none" : "max-h-64"} space-y-2 overflow-y-auto pr-1 custom-scrollbar`}>
          {repairSessionHistory.map((session) => (
            <li key={session.session_id}>
              <div className={itemCardClass(currentRepairSession?.session_id === session.session_id)}>
                <button
                  type="button"
                  onClick={() => openSession(session.session_id)}
                  className="w-full text-left transition group"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-xs font-semibold text-slate-800 group-hover:text-cyan-700">{session.summary}</div>
                    <div className="flex flex-wrap items-center justify-end gap-1">
                      {currentRepairSession?.session_id === session.session_id && (
                        <span className="rounded-full bg-cyan-500 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide text-white shadow-sm">
                          当前
                        </span>
                      )}
                      <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-slate-600">
                        {sessionStatusText(session.status)}
                      </span>
                    </div>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
                    <span className="rounded bg-slate-100/80 px-1.5 py-0.5 font-medium text-slate-600">
                      {stageText(session.current_stage)}
                    </span>
                    <span className="opacity-70">{new Date(session.updated_at).toLocaleString()}</span>
                  </div>
                </button>
                <div className="mt-2 flex justify-end">
                  <button
                    type="button"
                    onClick={() => removeRepairSession(session.session_id)}
                    className="rounded-lg px-2 py-1 text-[10px] font-bold text-rose-400 transition hover:bg-rose-50 hover:text-rose-600"
                  >
                    删除会话
                  </button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );

  const analysisHistoryContent = (
    <div className="history-surface">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="text-[11px] font-bold uppercase tracking-wider text-slate-600">分析记录</div>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-bold text-slate-600">
          {runHistory.length}
        </span>
      </div>
      {runHistory.length === 0 ? (
        <p className="py-2 text-sm text-slate-500">还没有一次性分析记录。</p>
      ) : (
        <ul className={`${embedded ? "max-h-none" : "max-h-64"} space-y-2 overflow-y-auto pr-1 custom-scrollbar`}>
          {runHistory.map((run) => (
            <li key={run.run_id}>
              <div className={itemCardClass(currentResult?.run_id === run.run_id && !currentRepairSession)}>
                <button
                  onClick={() => openRun(run.run_id)}
                  className="w-full text-left transition group"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-xs font-semibold text-slate-800 group-hover:text-cyan-700">{run.summary}</div>
                    {currentResult?.run_id === run.run_id && !currentRepairSession && (
                      <span className="rounded-full bg-cyan-500 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide text-white shadow-sm">
                        当前
                      </span>
                    )}
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
                    <span className="rounded bg-slate-100/80 px-1.5 py-0.5 font-medium text-slate-600">
                      {verdictText(run.verdict)}
                    </span>
                    <span className="opacity-70">{new Date(run.created_at).toLocaleString()}</span>
                  </div>
                </button>
                <div className="mt-2 flex justify-end">
                  <button
                    type="button"
                    onClick={() => removeRun(run.run_id)}
                    className="rounded-lg px-2 py-1 text-[10px] font-bold text-rose-400 transition hover:bg-rose-50 hover:text-rose-600"
                  >
                    删除记录
                  </button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );

  if (embedded) {
    return (
      <div className="space-y-4">
        {showRepairHistory && repairHistoryContent}
        {showAnalysisHistory && analysisHistoryContent}
      </div>
    );
  }

  return (
    <section className="flex min-h-0 flex-col rounded-[24px] border border-white/80 bg-white/40 p-4 shadow-sm backdrop-blur-[2px]">
      <div className="mb-3 flex items-center justify-between gap-2">
        <div>
          <h2 className="text-xs font-bold uppercase tracking-wider text-slate-700">历史记录</h2>
          <p className="mt-1 text-[11px] text-slate-600">回看最近的修复会话或分析快照。</p>
        </div>
        <button
          type="button"
          onClick={() => setCollapsed((prev) => !prev)}
          className="rounded-xl border border-sky-100 bg-white px-3 py-1 text-[11px] font-bold text-slate-600 shadow-sm transition-all hover:border-cyan-200 hover:text-cyan-600 active:scale-95"
        >
          {collapsed ? "展开" : "折叠"}
        </button>
      </div>
      {collapsed ? (
        <p className="py-1 text-sm italic text-slate-500">历史记录已折叠。</p>
      ) : !hasAnyHistory ? (
        <p className="py-4 text-center text-sm text-slate-500">还没有历史记录。</p>
      ) : (
        <div className="grid min-h-0 flex-1 gap-4 lg:grid-cols-2">
          {showRepairHistory && <div>{repairHistoryContent}</div>}
          {showAnalysisHistory && <div>{analysisHistoryContent}</div>}
        </div>
      )}
    </section>
  );
}
