import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";

import { CodeWorkspace } from "./CodeWorkspace";
import { useEditorStore } from "./editorStore";

vi.mock("./MonacoEditorPane", () => ({
  MonacoEditorPane: ({
    value,
    mode,
    originalValue,
    previewValue,
  }: {
    value: string;
    mode?: string;
    originalValue?: string;
    previewValue?: string;
  }) => (
    <div data-testid="monaco-pane">
      <div data-testid="monaco-mode">{mode ?? "edit"}</div>
      <div data-testid="monaco-value">{value}</div>
      <div data-testid="monaco-original">{originalValue ?? ""}</div>
      <div data-testid="monaco-preview">{previewValue ?? ""}</div>
    </div>
  ),
}));

describe("CodeWorkspace", () => {
  beforeEach(() => {
    useEditorStore.setState({
      dutSourceCode: "module dut; endmodule",
      tbSourceCode: "",
      sourceCode: "module dut; endmodule",
      editTarget: "dut",
      viewMode: "edit",
      repairSession: undefined,
    });
  });

  it("renders a single-line status bar and keeps TB toggle disabled when no tb source exists", () => {
    render(<CodeWorkspace />);

    expect(screen.getByText(/会话：/i)).toBeInTheDocument();
    expect(screen.getByText(/编辑：/i)).toBeInTheDocument();
    expect(screen.getByText(/补丁：/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "TB" })).toBeDisabled();
  });

  it("allows switching to TB editing when the repair session has testbench source", () => {
    useEditorStore.setState({
      repairSession: {
        session_id: "session-1",
        created_at: "2026-04-10T00:00:00Z",
        updated_at: "2026-04-10T00:00:00Z",
        status: "paused",
        current_stage: "tb_repair",
        current_source_code: "module dut; endmodule",
        current_tb_source: "module tb; endmodule",
        source_hash: "hash",
        simulator: "icarus",
        timeout_sec: 8,
        include_dirs: [],
        extra_files: {},
        attempt_count_by_stage: { tb_repair: 1 },
        latest_stage_result: {
          stage: "tb_repair",
          status: "ready_to_continue",
          summary: "tb ready",
          findings: [],
          evidence: [],
          patch_preview: { available: false },
        },
        proposals: [],
        patch_applications: [],
        timeline: [],
      },
      dutSourceCode: "module dut; endmodule",
      tbSourceCode: "module tb; endmodule",
      sourceCode: "module dut; endmodule",
      editTarget: "dut",
    });

    render(<CodeWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: "TB" }));

    expect(useEditorStore.getState().editTarget).toBe("tb");
    expect(screen.getByTestId("monaco-value")).toHaveTextContent("module tb; endmodule");
  });

  it("falls back to edit mode when the latest patch is unavailable", () => {
    useEditorStore.setState({
      viewMode: "diff",
      sourceCode: "module counter; endmodule",
      dutSourceCode: "module counter; endmodule",
    });
    useEditorStore.getState().setRepairSession({
      session_id: "session-blocked",
      created_at: "2026-04-13T00:00:00Z",
      updated_at: "2026-04-13T00:00:00Z",
      status: "blocked",
      current_stage: "functional_repair",
      current_source_code: "module counter; endmodule",
      current_tb_source: undefined,
      source_hash: "hash",
      simulator: "icarus",
      timeout_sec: 8,
      include_dirs: [],
      extra_files: {},
      attempt_count_by_stage: { functional_repair: 1 },
      latest_stage_result: {
        stage: "functional_repair",
        status: "blocked",
        summary: "No reliable proposal was produced.",
        findings: [],
        evidence: [],
        patch_preview: {
          available: false,
          target: "dut",
          original_source: "module counter; endmodule",
          proposed_source: "module counter;\n\nendmodule",
          unified_diff: "--- dut.sv\n+++ dut.sv\n@@\n-module counter; endmodule\n+module counter;\n+\n+endmodule\n",
        },
      },
      proposals: [],
      patch_applications: [],
      timeline: [],
    });

    render(<CodeWorkspace />);

    expect(screen.getByTestId("monaco-mode")).toHaveTextContent("edit");
    expect(screen.getByTestId("monaco-original")).toHaveTextContent("module counter; endmodule");
    expect(screen.getByTestId("monaco-preview")).toHaveTextContent("module counter; endmodule");
    expect(screen.getByRole("button", { name: "对比" })).toBeDisabled();
  });
});
