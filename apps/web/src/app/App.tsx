import { CodeWorkspace } from "../features/editor/CodeWorkspace";
import { ResultsPane } from "../features/results/ResultsPane";
import { useEditorStore } from "../features/editor/editorStore";
import { RunToolbar } from "../features/run/RunToolbar";

function chipClass(tone: "default" | "info" | "warn" | "danger" = "default") {
  if (tone === "info") {
    return "rounded-full border border-cyan-500/30 bg-cyan-50/90 px-2.5 py-1 text-[11px] font-semibold text-cyan-700 shadow-[inset_0_1px_0_rgba(255,255,255,0.9)]";
  }
  if (tone === "warn") {
    return "rounded-full border border-amber-400/35 bg-amber-50/95 px-2.5 py-1 text-[11px] font-semibold text-amber-700 shadow-[inset_0_1px_0_rgba(255,255,255,0.9)]";
  }
  if (tone === "danger") {
    return "rounded-full border border-rose-400/30 bg-rose-50/95 px-2.5 py-1 text-[11px] font-semibold text-rose-700 shadow-[inset_0_1px_0_rgba(255,255,255,0.9)]";
  }
  return "rounded-full border border-sky-200/80 bg-white/88 px-2.5 py-1 text-[11px] font-semibold text-slate-700 shadow-[0_8px_18px_rgba(148,163,184,0.12)]";
}

export default function App() {
  const dutSourceCode = useEditorStore((s) => s.dutSourceCode);
  const topModule = useEditorStore((s) => s.topModule);
  const semanticHealth = useEditorStore((s) => s.semanticHealth);

  const moduleNames = Array.from(dutSourceCode.matchAll(/\bmodule\s+([a-zA-Z_][a-zA-Z0-9_]*)/g)).map((m) => m[1]);
  const uniqueModules = Array.from(new Set(moduleNames));
  const topMissing = !!topModule.trim() && !uniqueModules.includes(topModule.trim());
  const topSelectionRequired = uniqueModules.length > 1 && !topModule.trim();
  const semanticStatusText =
    semanticHealth?.status === "ready"
      ? "正常"
      : semanticHealth?.status === "disabled"
        ? "已禁用"
        : semanticHealth?.status === "degraded"
          ? "已降级"
          : "正常";

  return (
    <main className="verificator-shell h-screen overflow-hidden p-4 text-slate-800">
      <div className="mx-auto flex h-full max-w-[1680px] flex-col gap-4">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-['Iowan_Old_Style','Palatino_Linotype','Book_Antiqua',serif] text-[2.15rem] font-semibold tracking-[-0.04em] text-slate-900">
              Verificator
            </h1>
          </div>
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <span className={chipClass()}>{uniqueModules.length > 0 ? `模块数：${uniqueModules.length}` : "未识别到模块"}</span>
            <span className={chipClass(topMissing ? "danger" : topSelectionRequired ? "warn" : "info")}>
              {topMissing
                ? "Top 无效"
                : topSelectionRequired
                  ? "需要指定 Top"
                  : topModule.trim()
                    ? `Top：${topModule.trim()}`
                    : "Top：自动"}
            </span>
            <span
              className={chipClass(
                semanticHealth?.status === "ready"
                  ? "info"
                  : semanticHealth?.status === "disabled"
                    ? "danger"
                    : semanticHealth?.status === "degraded"
                      ? "warn"
                      : "info",
              )}
            >
              语义：{semanticStatusText}
            </span>
          </div>
        </header>
        <RunToolbar />
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.22fr)_minmax(420px,0.9fr)]">
          <CodeWorkspace />
          <ResultsPane />
        </div>
      </div>
    </main>
  );
}
