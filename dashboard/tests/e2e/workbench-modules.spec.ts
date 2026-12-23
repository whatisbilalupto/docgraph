import { expect, test } from "@playwright/test";

test.describe("Automations, Playground, Insights, Guardrails & Settings", () => {
  test("Automations page switches between Approval Inbox and Triggers", async ({ page }) => {
    await page.goto("/automations");
    await expect(page.getByTestId("approval-inbox")).toBeVisible();
    await page.getByRole("tab", { name: /Triggers/i }).click();
    await expect(page.getByTestId("automations-triggers-list")).toBeVisible();
  });

  test("API Playground exposes OpenAPI import and SSRF-guarded Try It panel", async ({ page }) => {
    await page.goto("/playground");
    await expect(page.getByTestId("playground-page")).toBeVisible();
    await expect(page.getByTestId("openapi-try-panel")).toBeVisible();
    await expect(page.getByTestId("generate-openapi-docs-btn")).toBeVisible();
  });

  test("Insights page shows readiness gauge, KPI grid, and llms.txt tabs", async ({ page }) => {
    await page.goto("/insights");
    await expect(page.getByTestId("readiness-gauge")).toBeVisible();
    await expect(page.getByTestId("insights-kpi-grid")).toBeVisible();
    await page.getByRole("tab", { name: "llms-full.txt" }).click();
    await expect(page.getByRole("tab", { name: "llms-full.txt" })).toHaveAttribute("aria-selected", "true");
  });

  test("Guardrails page opens Update Guardrail Ruleset drawer", async ({ page }) => {
    await page.goto("/guardrails");
    await page.getByTestId("open-guardrail-drawer").click();
    await expect(page.getByTestId("guardrail-drawer")).toBeVisible();
  });

  test("Settings page exposes Dual MCP Config and Repository Connect tabs", async ({ page }) => {
    await page.goto("/settings");
    await page.getByRole("tab", { name: "Dual MCP Config" }).click();
    const mcpPanel = page.getByTestId("dual-mcp-config");
    await expect(mcpPanel).toBeVisible();
    await expect(mcpPanel).toContainText("docgraph-reader");
    await expect(mcpPanel).toContainText("docgraph-authoring");

    await page.getByRole("tab", { name: "Repository Connect" }).click();
    await expect(page.getByTestId("settings-connect-panel")).toBeVisible();
  });
});
