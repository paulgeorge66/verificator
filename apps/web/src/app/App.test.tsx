import React from "react";
import { render, screen } from "@testing-library/react";

import App from "./App";
import { useEditorStore } from "../features/editor/editorStore";

vi.mock("../features/run/RunToolbar", () => ({
  RunToolbar: () => <div data-testid="run-toolbar" />,
}));

vi.mock("../features/editor/CodeWorkspace", () => ({
  CodeWorkspace: () => <div data-testid="code-workspace" />,
}));

vi.mock("../features/results/ResultsPane", () => ({
  ResultsPane: () => <div data-testid="results-pane" />,
}));

describe("App", () => {
  it("keeps module metadata on the Verificator header row", () => {
    useEditorStore.setState({
      dutSourceCode: "module child; endmodule\nmodule top; endmodule",
      topModule: "",
      semanticHealth: { status: "ready", provider: "openrouter", enabled: true, probe_ran: false },
    });

    render(<App />);

    expect(screen.getByText("Verificator")).toBeInTheDocument();
    expect(screen.getByText("模块数：2")).toBeInTheDocument();
    expect(screen.getByText("需要指定 Top")).toBeInTheDocument();
    expect(screen.getByText("语义：正常")).toBeInTheDocument();
  });
});
