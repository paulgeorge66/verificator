import { expect, test } from "@playwright/test";

test("start repair renders staged repair workspace", async ({ page }) => {
  await page.addInitScript(() => {
    const okJson = (body: unknown) =>
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });

    const sessionPayload = {
      session_id: "session-e2e-1",
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      status: "paused",
      current_stage: "compile_repair",
      current_source_code: "module demo(input logic a, output logic y); assign y = a; endmodule",
      source_hash: "abc123",
      simulator: "icarus",
      timeout_sec: 8,
      include_dirs: [],
      extra_files: {},
      attempt_count_by_stage: { compile_repair: 1 },
      latest_stage_result: {
        stage: "compile_repair",
        status: "pending_confirmation",
        summary: "Compile failed; review the proposed compile fix before continuing.",
        findings: [
          {
            id: "compile-failed",
            stage: "compile",
            severity: "high",
            title: "Compilation failed",
            detail: "Icarus failed to compile source-only compile stage.",
            evidence_refs: [],
          },
        ],
        evidence: [],
        patch_preview: {
          available: true,
          summary: "compile patch",
          unified_diff: "--- dut.sv\n+++ dut.sv\n",
          target_file: "dut.sv",
          original_source: "module demo(input logic a, output logic y); assign y = a; endmodule",
          proposed_source: "module demo(input logic a, output logic y);\nassign y = a;\nendmodule",
          stage: "compile_repair",
          target: "dut",
          risk_notes: [],
          status: "pending_confirmation",
        },
        analysis_result: null,
        deterministic_verdict_reason: "Compilation failed.",
        judge_verdict_reason: null,
        guardrail_reason: null,
      },
      proposals: [
        {
          proposal_id: "proposal-1",
          stage: "compile_repair",
          target: "dut",
          status: "pending_confirmation",
          summary: "compile patch",
          reason: "Compile stage found blocking compile/lint issues.",
          patch_diff: "--- dut.sv\n+++ dut.sv\n",
          original_source: "module demo(input logic a, output logic y); assign y = a; endmodule",
          proposed_source: "module demo(input logic a, output logic y);\nassign y = a;\nendmodule",
          evidence_refs: [],
          risk_notes: [],
          target_file: "dut.sv",
        },
      ],
      patch_applications: [],
      timeline: ["session: created", "stage: compile_repair"],
    };

    const originalFetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/semantic-health")) {
        return okJson({
          provider: "openrouter",
          enabled: true,
          probe_ran: url.includes("probe=true"),
          status: "ready",
          probe_results: {},
        });
      }
      if (url.includes("/api/repair-sessions?limit=15")) {
        return okJson([]);
      }
      if (url.includes("/api/runs?limit=15")) {
        return okJson([]);
      }
      if (url.endsWith("/api/repair-sessions")) {
        return okJson(sessionPayload);
      }
      return originalFetch(input, init);
    };
  });

  await page.goto("/");
  await page.getByRole("button", { name: /开始修复/i }).click();

  await expect(page.getByRole("heading", { name: "Verificator" })).toBeVisible();
  await expect(page.getByText("当前阶段")).toBeVisible();
  await expect(page.getByText("阶段进度")).toBeVisible();
  await expect(page.getByRole("button", { name: /待处理补丁/i })).toBeVisible();
  await expect(page.getByText("决策栏")).toBeVisible();
  await expect(page.getByText("补丁提议摘要")).toBeVisible();
  await expect(page.getByRole("button", { name: /确认并继续/i })).toBeVisible();
});
