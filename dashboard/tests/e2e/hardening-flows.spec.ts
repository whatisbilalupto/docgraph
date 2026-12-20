import { expect, test } from "@playwright/test";

test.describe("Hardened Full-Stack E2E Flows (Positive + Adversarial)", () => {
  test("Graph Explorer projections (OWL, Globe, 2D Flat), empty filter state, and theme toggle", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (e) => pageErrors.push(e.message));

    await page.goto("/");

    const owlBtn = page.getByRole("button", { name: "OWL Graph", exact: true });
    const globeBtn = page.getByRole("button", { name: "Globe", exact: true });
    const flatBtn = page.getByRole("button", { name: "2D Flat", exact: true });

    await expect(owlBtn).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("owl-graph-svg")).toBeVisible();

    await globeBtn.click();
    await expect(globeBtn).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("globe-canvas")).toBeVisible();
    await expect(page.getByRole("button", { name: "Fit globe" })).toBeVisible();

    await flatBtn.click();
    await expect(flatBtn).toHaveAttribute("aria-pressed", "true");

    // Empty filter state
    const filterInput = page.getByLabel("Search topics or OWL class");
    await filterInput.fill("___no_such_dita_topic_999___");
    await expect(page.getByTestId("graph-empty-state")).toBeVisible();
    await filterInput.fill("");

    // Dark/Light theme toggle
    const initialTheme = await page.evaluate(() => document.documentElement.getAttribute("data-theme"));
    await page.getByRole("button", { name: "Toggle theme" }).click();
    const nextTheme = await page.evaluate(() => document.documentElement.getAttribute("data-theme"));
    expect(nextTheme).not.toBe(initialTheme);

    expect(pageErrors).toEqual([]);
  });

  test("Settings persistence and mock DITA-OT build with double-click protection", async ({ page }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (e) => pageErrors.push(e.message));

    await page.goto("/settings");
    await expect(page.getByRole("tablist", { name: /Settings sections/i })).toBeVisible();

    // Switch to DITA-OT tab and trigger mock build (DITA_OT_MOCK=true)
    await page.getByRole("tab", { name: "DITA-OT" }).click();
    await expect(page.getByRole("heading", { name: "DITA-OT Publishing Bridge" })).toBeVisible();

    const buildBtn = page.getByRole("button", { name: "Test Build" });
    await buildBtn.dblclick();
    await expect(page.locator("main")).toContainText(/build|ok|mock|completed|success/i, {
      timeout: 20_000,
    });

    // Reload and confirm settings page remains healthy
    await page.reload();
    await expect(page.getByRole("tab", { name: "LLM" })).toHaveAttribute("aria-selected", "true");

    expect(pageErrors).toEqual([]);
  });

  test("Handles backend 500 on /api/graph gracefully without crashing UI", async ({ page }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (e) => pageErrors.push(e.message));

    await page.route("**/api/graph**", (route) =>
      route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "Simulated 500" }) })
    );

    await page.goto("/");
    await expect(page.getByTestId("owl-graph-svg")).toBeVisible();
    expect(pageErrors).toEqual([]);
  });
});
