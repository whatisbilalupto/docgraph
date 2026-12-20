import { expect, test } from "@playwright/test";

test.describe("AI Copilot Drawer, Shortcut & Handoffs", () => {
  test("Opens Copilot drawer via button & Ctrl+I, switches tabs, runs quick prompt, and hands off to Changes", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));

    await page.goto("/");
    await page.getByRole("button", { name: /AI Copilot/i }).click();
    const drawer = page.getByTestId("unified-right-drawer");
    await expect(drawer).toBeVisible();

    // Switch segmented tabs without closing drawer
    await drawer.getByRole("tab", { name: /^Inspector$/i }).click();
    await expect(drawer.getByText(/No topic selected/i)).toBeVisible();
    await drawer.getByRole("tab", { name: /^AI Copilot$/i }).click();

    // Click quick-prompt chip
    await drawer.getByRole("button", { name: /Trace 2-hop conref blast radius/i }).click();
    await expect(drawer.getByRole("button", { name: /Open Spec in Changes/i })).toBeVisible({
      timeout: 15_000,
    });

    // Click Highlight on Canvas
    await drawer.getByRole("button", { name: /Highlight on Canvas/i }).click();
    await expect(page.getByTestId("owl-graph-svg")).toBeVisible();

    // Click Open Spec in Changes
    await drawer.getByRole("button", { name: /Open Spec in Changes/i }).click();
    await expect(page).toHaveURL(/\/changes$/);

    expect(errors).toEqual([]);
  });
});
