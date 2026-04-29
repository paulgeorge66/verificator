import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { RunToolbar } from "./RunToolbar";
import { useEditorStore } from "../editor/editorStore";

const { mockSubmitRepairSession } = vi.hoisted(() => ({
  mockSubmitRepairSession: vi.fn().mockResolvedValue("task-1"),
}));

vi.mock("../../lib/api", () => ({
  checkSemanticHealth: vi.fn().mockResolvedValue({
    provider: "openrouter",
    enabled: true,
    probe_ran: false,
    status: "degraded",
    probe_results: {
      analyst_agent: { available: false, last_failure_reason: "provider_error" },
    },
  }),
  submitRepairSession: mockSubmitRepairSession,
  createRepairSession: vi.fn(),
  listRuns: vi.fn(),
  listRepairSessions: vi.fn(),
  getTaskStatus: vi.fn(),
  getRepairSession: vi.fn(),
}));

describe("RunToolbar", () => {
  beforeEach(() => {
    mockSubmitRepairSession.mockClear();
    useEditorStore.setState({
      dutSourceCode: "module top(input logic a, output logic y); assign y = a; endmodule",
      sourceCode: "module top(input logic a, output logic y); assign y = a; endmodule",
      editTarget: "dut",
      topModule: "",
      userSpec: "",
      simulator: "icarus",
      isRunning: false,
      result: undefined,
      repairSession: undefined,
      error: undefined,
    });
  });

  it("uses a simplified single-row input bar without a simulator selector", async () => {
    render(<RunToolbar />);
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.getByLabelText(/手动模块说明（可选）/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/顶层模块（可选）/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/超时（秒）/i)).toBeInTheDocument();
    expect(await screen.findByText(/语义服务：已降级/i)).toBeInTheDocument();
  });

  it("shows semantic-service degradation banner", async () => {
    render(<RunToolbar />);
    expect(await screen.findByText(/语义服务：已降级/i)).toBeInTheDocument();
  });

  it("renders auto-apply toggle disabled by default and submits false", async () => {
    render(<RunToolbar />);
    const toggle = screen.getByLabelText(/自动应用补丁/i) as HTMLInputElement;
    expect(toggle.checked).toBe(false);

    const controls = screen.getAllByRole("button");
    expect(controls[0]).toHaveTextContent(/开始修复/i);
    fireEvent.click(screen.getByRole("button", { name: /开始修复/i }));

    await waitFor(() => {
      expect(mockSubmitRepairSession).toHaveBeenCalledTimes(1);
    });
    expect(mockSubmitRepairSession).toHaveBeenCalledWith(
      expect.objectContaining({
        auto_apply_proposals: false,
      }),
    );
  });

  it("disables repair start until top module is selected for multi-module input", async () => {
    useEditorStore.setState({
      dutSourceCode: "module child; endmodule\nmodule top; endmodule",
      sourceCode: "module child; endmodule\nmodule top; endmodule",
      topModule: "",
    });
    render(<RunToolbar />);
    expect(screen.getByLabelText(/顶层模块（可选）/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/手动模块说明（可选）/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /开始修复/i })).toBeDisabled();
    expect(await screen.findByText(/语义服务：已降级/i)).toBeInTheDocument();
  });

  it("places auto-apply before start", async () => {
    render(<RunToolbar />);
    expect(await screen.findByText(/语义服务：已降级/i)).toBeInTheDocument();

    const toggle = screen.getByLabelText(/自动应用补丁/i);
    const startButton = screen.getByRole("button", { name: /开始修复/i });
    const toolbarText = toggle.parentElement?.parentElement?.textContent ?? "";
    expect(toolbarText.indexOf("自动应用补丁")).toBeLessThan(toolbarText.indexOf("开始修复"));
    expect(startButton).toBeInTheDocument();
  });
});
