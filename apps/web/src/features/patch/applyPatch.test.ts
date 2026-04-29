import { applyUnifiedDiff } from "./applyPatch";

describe("applyUnifiedDiff", () => {
  it("applies a single-line replacement", () => {
    const original = "a\nb\nc";
    const diff = `--- dut.sv
+++ dut.sv
@@ -2,1 +2,1 @@
-b
+x`;
    expect(applyUnifiedDiff(original, diff)).toBe("a\nx\nc");
  });

  it("throws for invalid hunk", () => {
    expect(() => applyUnifiedDiff("a", "---\n+++")).toThrow(/No hunk found/i);
  });
});

