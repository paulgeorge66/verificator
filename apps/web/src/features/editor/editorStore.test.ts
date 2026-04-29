import { describe, expect, it } from "vitest";

import { useEditorStore } from "./editorStore";

describe("editorStore", () => {
  it("clears stale repair/result context when DUT source changes", () => {
    useEditorStore.setState({
      editTarget: "dut",
      sourceCode: "module old; endmodule",
      dutSourceCode: "module old; endmodule",
      tbSourceCode: "`timescale 1ns/1ps\nmodule tb; endmodule\n",
      repairSession: { session_id: "s1" } as any,
      result: { summary: "old summary" } as any,
      error: "old error",
      viewMode: "diff",
      isRunning: false,
      taskProgress: { status: "running", progress: 50, summary: "running" },
    });

    useEditorStore.getState().setSourceCode("module fresh; endmodule");
    const next = useEditorStore.getState();

    expect(next.dutSourceCode).toBe("module fresh; endmodule");
    expect(next.sourceCode).toBe("module fresh; endmodule");
    expect(next.repairSession).toBeUndefined();
    expect(next.result).toBeUndefined();
    expect(next.error).toBeUndefined();
    expect(next.viewMode).toBe("edit");
    expect(next.taskProgress).toBeUndefined();
  });
});
