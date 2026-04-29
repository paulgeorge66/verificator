import { MonacoEditorPane } from "./MonacoEditorPane";
import { useEditorStore } from "./editorStore";

export function CodeWorkspace() {
  const sourceCode = useEditorStore((s) => s.sourceCode);
  const editTarget = useEditorStore((s) => s.editTarget);
  const dutSourceCode = useEditorStore((s) => s.dutSourceCode);
  const tbSourceCode = useEditorStore((s) => s.tbSourceCode);
  const viewMode = useEditorStore((s) => s.viewMode);
  const repairSession = useEditorStore((s) => s.repairSession);
  const setSourceCode = useEditorStore((s) => s.setSourceCode);
  const setEditTarget = useEditorStore((s) => s.setEditTarget);
  const setViewMode = useEditorStore((s) => s.setViewMode);
  const latestPatch = repairSession?.latest_stage_result?.patch_preview;
  const patchIsAvailable = Boolean(latestPatch?.available);
  const hasTbSource = Boolean(repairSession?.current_tb_source || tbSourceCode);
  const patchMatchesActiveTarget = latestPatch?.target === editTarget;
  const originalValue =
    editTarget === "tb"
      ? patchMatchesActiveTarget && patchIsAvailable
        ? latestPatch?.original_source ?? repairSession?.current_tb_source ?? tbSourceCode
        : repairSession?.current_tb_source ?? tbSourceCode
      : patchMatchesActiveTarget && patchIsAvailable
        ? latestPatch?.original_source ?? repairSession?.current_source_code ?? dutSourceCode
        : repairSession?.current_source_code ?? dutSourceCode;
  const previewValue =
    patchMatchesActiveTarget && patchIsAvailable && latestPatch?.proposed_source !== undefined
      ? latestPatch.proposed_source
      : sourceCode;
  const activeDocumentLabel = editTarget === "tb" ? "测试平台 / 检查器" : "DUT / RTL";
  const compareReady = Boolean(
    patchMatchesActiveTarget &&
      patchIsAvailable &&
      latestPatch?.original_source !== undefined &&
      latestPatch?.proposed_source !== undefined,
  );
  const previewReady = Boolean(
    patchMatchesActiveTarget && patchIsAvailable && latestPatch?.proposed_source !== undefined,
  );
  const sessionLabel = repairSession ? repairSession.current_stage.replaceAll("_", " ") : "无活动会话";
  const patchStatus = patchIsAvailable
    ? `${latestPatch?.target ?? "dut"} 补丁待确认`
    : editTarget === "tb"
      ? "正在编辑 TB"
      : "正在编辑 DUT";

  return (
    <section className="workspace-surface flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold uppercase tracking-[0.18em] text-slate-700">RTL 工作区</h2>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setEditTarget("dut")}
              className={`rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition-all ${
                editTarget === "dut"
                  ? "border-cyan-400/60 bg-cyan-50 text-cyan-700 shadow-[0_10px_22px_rgba(34,211,238,0.14)]"
                  : "border-sky-200 bg-white/85 text-slate-700"
              }`}
            >
              DUT
            </button>
            <button
              type="button"
              onClick={() => setEditTarget("tb")}
              disabled={!hasTbSource}
              className={`rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition-all ${
                editTarget === "tb"
                  ? "border-cyan-400/60 bg-cyan-50 text-cyan-700 shadow-[0_10px_22px_rgba(34,211,238,0.14)]"
                  : "border-sky-200 bg-white/85 text-slate-700"
              } disabled:cursor-not-allowed disabled:opacity-40`}
            >
              TB
            </button>
          </div>
          {[
            ["edit", "编辑"],
            ["diff", "对比"],
            ["preview", "预览"],
          ].map(([mode, label]) => (
            <button
              key={mode}
              type="button"
              onClick={() => setViewMode(mode as "edit" | "diff" | "preview")}
              disabled={(mode === "diff" && !compareReady) || (mode === "preview" && !previewReady)}
              className={`rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition-all ${
                viewMode === mode
                  ? "border-cyan-400/60 bg-cyan-50 text-cyan-700 shadow-[0_10px_22px_rgba(34,211,238,0.14)]"
                  : "border-sky-200 bg-white/85 text-slate-700"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="workspace-meta flex flex-wrap items-center gap-x-4 gap-y-2 rounded-[22px] border border-white/75 bg-white/78 px-3 py-2 text-sm text-slate-700 shadow-[0_18px_44px_rgba(148,163,184,0.16)] backdrop-blur">
        <span>
          <span className="text-slate-600">会话：</span>
          <span className="font-semibold text-slate-800">{sessionLabel}</span>
        </span>
        <span>
          <span className="text-slate-600">编辑：</span>
          <span className="font-semibold text-slate-800">{activeDocumentLabel}</span>
        </span>
        <span>
          <span className="text-slate-600">补丁：</span>
          <span className="font-semibold text-slate-800">{patchStatus}</span>
        </span>
      </div>
      <div className="min-h-0 flex-1">
        <MonacoEditorPane
          value={sourceCode}
          onChange={setSourceCode}
          mode={viewMode}
          originalValue={originalValue}
          previewValue={previewValue}
        />
      </div>
    </section>
  );
}
