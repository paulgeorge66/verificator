import { create } from "zustand";
import type {
  AnalysisResult,
  EditorViewMode,
  RepairSession,
  RepairSessionListItem,
  RunSummary,
  SemanticHealthSnapshot,
  SimulatorKind,
} from "../../lib/types";

interface EditorState {
  dutSourceCode: string;
  tbSourceCode: string;
  sourceCode: string;
  editTarget: "dut" | "tb";
  topModule: string;
  userSpec: string;
  simulator: SimulatorKind;
  viewMode: EditorViewMode;
  isRunning: boolean;
  activeTaskId?: string;
  taskProgress?: {
    status: "pending" | "running" | "completed" | "failed";
    progress: number;
    current_stage?: string;
    summary?: string;
  };
  result?: AnalysisResult;
  repairSession?: RepairSession;
  runHistory: RunSummary[];
  repairSessionHistory: RepairSessionListItem[];
  semanticHealth: SemanticHealthSnapshot | null;
  error?: string;
  setSourceCode: (sourceCode: string) => void;
  setEditTarget: (editTarget: "dut" | "tb") => void;
  setTopModule: (topModule: string) => void;
  setUserSpec: (userSpec: string) => void;
  setSimulator: (simulator: SimulatorKind) => void;
  setViewMode: (viewMode: EditorViewMode) => void;
  setRunState: (isRunning: boolean) => void;
  setActiveTaskId: (taskId?: string) => void;
  setTaskProgress: (progress?: any) => void;
  setResult: (result?: AnalysisResult) => void;
  setRepairSession: (repairSession?: RepairSession) => void;
  setRunHistory: (runHistory: RunSummary[]) => void;
  setRepairSessionHistory: (repairSessionHistory: RepairSessionListItem[]) => void;
  setSemanticHealth: (semanticHealth: SemanticHealthSnapshot | null) => void;
  setError: (error?: string) => void;
}

const DEFAULT_CODE = `module counter (
  input        clk,
  input        rst_n,
  output reg [3:0] count
);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      count <= 4'd0;
    end else if (count == 4'd15) begin
      count <= 4'd0;
    end else begin
      count <= count + 4'd1;
    end
  end
endmodule
`;

export const useEditorStore = create<EditorState>((set) => ({
  dutSourceCode: DEFAULT_CODE,
  tbSourceCode: "",
  sourceCode: DEFAULT_CODE,
  editTarget: "dut",
  topModule: "counter",
  userSpec: "4 位计数器，rst_n 为低时异步清零；复位释放后每个时钟上升沿 count 加 1，计到 15 后下一个周期回到 0。",
  simulator: "icarus",
  viewMode: "edit",
  isRunning: false,
  activeTaskId: undefined,
  taskProgress: undefined,
  result: undefined,
  repairSession: undefined,
  runHistory: [],
  repairSessionHistory: [],
  semanticHealth: null,
  error: undefined,
  setSourceCode: (sourceCode) =>
    set((state) =>
      state.editTarget === "tb"
        ? { sourceCode, tbSourceCode: sourceCode }
        : {
            sourceCode,
            dutSourceCode: sourceCode,
            // Editing DUT means prior staged repair context may no longer apply.
            repairSession: undefined,
            result: undefined,
            error: undefined,
            viewMode: "edit",
            taskProgress: state.isRunning ? state.taskProgress : undefined,
          },
    ),
  setEditTarget: (editTarget) =>
    set((state) => ({
      editTarget,
      sourceCode: editTarget === "tb" ? state.tbSourceCode : state.dutSourceCode,
    })),
  setTopModule: (topModule) => set({ topModule }),
  setUserSpec: (userSpec) => set({ userSpec }),
  setSimulator: (simulator) => set({ simulator }),
  setViewMode: (viewMode) => set({ viewMode }),
  setRunState: (isRunning) => set({ isRunning }),
  setActiveTaskId: (activeTaskId) => set({ activeTaskId }),
  setTaskProgress: (taskProgress) => set({ taskProgress }),
  setResult: (result) => set({ result }),
  setRepairSession: (repairSession) =>
    set((state) => {
      const patchTarget = repairSession?.latest_stage_result?.patch_preview?.target;
      const hasAvailablePatch = Boolean(repairSession?.latest_stage_result?.patch_preview?.available);
      const hasTbSource = Boolean(repairSession?.current_tb_source);
      const nextEditTarget =
        patchTarget === "tb" || (repairSession?.current_stage === "tb_repair" && hasTbSource)
          ? "tb"
          : "dut";
      const nextDutSource = repairSession?.current_source_code ?? state.dutSourceCode;
      const nextTbSource =
        repairSession?.current_tb_source ??
        (patchTarget === "tb"
          ? repairSession?.latest_stage_result?.patch_preview?.original_source ?? state.tbSourceCode
          : state.tbSourceCode);
      return {
        repairSession,
        dutSourceCode: nextDutSource,
        tbSourceCode: nextTbSource,
        editTarget: nextEditTarget,
        sourceCode: nextEditTarget === "tb" ? nextTbSource : nextDutSource,
        viewMode: hasAvailablePatch ? "diff" : "edit",
      };
    }),
  setRunHistory: (runHistory) => set({ runHistory }),
  setRepairSessionHistory: (repairSessionHistory) => set({ repairSessionHistory }),
  setSemanticHealth: (semanticHealth) => set({ semanticHealth }),
  setError: (error) => set({ error }),
}));
