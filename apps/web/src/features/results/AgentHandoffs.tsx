import type { AgentContract } from "../../lib/types";

interface AgentHandoffsProps {
  handoffs: AgentContract[];
}

export function AgentHandoffs({ handoffs }: AgentHandoffsProps) {
  if (handoffs.length === 0) {
    return <p className="text-slate-500 italic py-2">没有代理交接记录。</p>;
  }

  return (
    <div className="space-y-2 mt-2">
      <h3 className="mb-2 font-semibold text-slate-700">代理交接 (Agent Handoffs)</h3>
      {handoffs.map((handoff, index) => (
        <details key={`${handoff.role}-${index}`} className="group rounded-xl border border-sky-100 bg-white/80 p-3 shadow-sm transition-all">
          <summary className="cursor-pointer font-medium text-slate-700 hover:text-cyan-600">
            {handoff.role.replaceAll("_", " ")} | 置信度 {handoff.confidence.toFixed(2)}
          </summary>
          <div className="mt-3 space-y-2 text-xs text-slate-600">
            <div className="rounded-lg bg-slate-50 p-2 border border-slate-100 leading-relaxed">{handoff.output_summary}</div>
            {handoff.assumptions.length > 0 && (
              <div className="flex gap-2"><span className="font-semibold text-slate-400">假设：</span> <span className="text-slate-700">{handoff.assumptions.join("; ")}</span></div>
            )}
            {handoff.blocking_issues.length > 0 && (
              <div className="flex gap-2"><span className="font-semibold text-rose-400">阻塞：</span> <span className="text-rose-700">{handoff.blocking_issues.join("; ")}</span></div>
            )}
            {handoff.input_refs.length > 0 && <div className="flex gap-2"><span className="font-semibold text-slate-400">输入：</span> <span className="text-slate-700">{handoff.input_refs.join(", ")}</span></div>}
            {handoff.output_ref && <div className="flex gap-2"><span className="font-semibold text-slate-400">输出：</span> <span className="text-slate-700">{handoff.output_ref}</span></div>}
          </div>
        </details>
      ))}
    </div>
  );
}
