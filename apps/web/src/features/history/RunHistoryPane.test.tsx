import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { useEditorStore } from "../editor/editorStore";
import { RunHistoryPane } from "./RunHistoryPane";

const listRunsMock = vi.fn();
const listRepairSessionsMock = vi.fn();
const getRunMock = vi.fn();
const getRepairSessionMock = vi.fn();
const deleteRunMock = vi.fn();
const deleteRepairSessionMock = vi.fn();

vi.mock("../../lib/api", () => ({
  listRepairSessions: (...args: unknown[]) => listRepairSessionsMock(...args),
  listRuns: (...args: unknown[]) => listRunsMock(...args),
  getRepairSession: (...args: unknown[]) => getRepairSessionMock(...args),
  getRun: (...args: unknown[]) => getRunMock(...args),
  deleteRun: (...args: unknown[]) => deleteRunMock(...args),
  deleteRepairSession: (...args: unknown[]) => deleteRepairSessionMock(...args),
}));

describe("RunHistoryPane", () => {
  beforeEach(() => {
    listRepairSessionsMock.mockClear();
    listRunsMock.mockClear();
    getRepairSessionMock.mockClear();
    getRunMock.mockClear();
    deleteRunMock.mockClear();
    deleteRepairSessionMock.mockClear();
    listRepairSessionsMock.mockResolvedValue([
      {
        session_id: "s1",
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        status: "paused",
        current_stage: "compile_repair",
        summary: "compile fix pending",
      },
    ]);
    listRunsMock.mockResolvedValue([
      {
        run_id: "r1",
        created_at: new Date().toISOString(),
        verdict: "inconclusive",
        simulator: "icarus",
        summary: "first run",
      },
    ]);
    getRepairSessionMock.mockResolvedValue(undefined);
    getRunMock.mockResolvedValue(undefined);
    deleteRunMock.mockResolvedValue(undefined);
    deleteRepairSessionMock.mockResolvedValue(undefined);
    useEditorStore.setState({ runHistory: [], repairSessionHistory: [], error: undefined });
  });

  it("supports collapse and delete", async () => {
    render(<RunHistoryPane />);
    await waitFor(() => expect(screen.getByText("compile fix pending")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByText("first run")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /折叠/i }));
    expect(screen.getByText("历史记录已折叠。")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /展开/i }));
    await waitFor(() => expect(screen.getByRole("button", { name: /删除会话/i })).toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("button", { name: /删除记录/i })).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /删除会话/i }));
    await waitFor(() => expect(deleteRepairSessionMock).toHaveBeenCalledWith("s1"));

    fireEvent.click(screen.getByRole("button", { name: /删除记录/i }));
    await waitFor(() => expect(deleteRunMock).toHaveBeenCalledWith("r1"));
  });

  it("does not auto-load in embedded mode unless explicitly requested", async () => {
    render(<RunHistoryPane mode="analysis" embedded />);
    await waitFor(() => expect(listRunsMock).not.toHaveBeenCalled());
    expect(screen.getByText(/还没有一次性分析记录/i)).toBeInTheDocument();
  });
});
