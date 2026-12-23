import { expect, test } from "@playwright/test";

test.describe("Documentation.AI 7-Page Workbench Navigation & Layout", () => {
  test("renders exactly 7 primary nav items with no More Tools clutter", async ({ page }) => {
    await page.goto("/");
    const nav = page.getByRole("navigation", { name: "Primary" });
    await expect(nav).toBeVisible();
    await expect(nav.locator("button[data-nav-id]")).toHaveCount(7);
    await expect(page.getByTestId("more-tools-toggle")).toHaveCount(0);
    await expect(page.getByTestId("workbench-page")).toBeVisible();
  });

  test("navigates across all 7 workbench pages and legacy aliases cleanly", async ({ page }) => {
    await page.goto("/");
    const nav = page.getByRole("navigation", { name: "Primary" });

    await nav.getByRole("button", { name: "Graph" }).click();
    await expect(page.getByRole("group", { name: "Graph projection" })).toBeVisible();

    await nav.getByRole("button", { name: "Automations" }).click();
    await expect(page.getByTestId("automations-page")).toBeVisible();

    await nav.getByRole("button", { name: "API Playground" }).click();
    await expect(page.getByTestId("playground-page")).toBeVisible();

    await nav.getByRole("button", { name: "Insights" }).click();
    await expect(page.getByTestId("insights-page")).toBeVisible();

    await nav.getByRole("button", { name: "Guardrails" }).click();
    await expect(page.getByTestId("open-guardrail-drawer")).toBeVisible();

    await nav.getByRole("button", { name: "Settings" }).click();
    await expect(page.getByTestId("settings-page")).toBeVisible();

    // Legacy route redirects cleanly
    await page.goto("/onboarding");
    await expect(page.getByTestId("settings-connect-panel")).toBeVisible();

    await page.goto("/changes");
    await expect(page.getByTestId("automations-page")).toBeVisible();
  });

  test("supports sidebar collapse and dark/light theme toggle", async ({ page }) => {
    await page.goto("/");
    const toggle = page.getByTestId("sidebar-toggle");
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "false");

    await page.getByRole("button", { name: "Toggle theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  });
});
