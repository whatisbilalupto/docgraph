import { expect, test } from "@playwright/test";

test.describe("Workbench Block Editor, Slash Commands & Ask AI Drawer", () => {
  test("opens slash-command menu with all 7 blocks and inserts /callout", async ({ page }) => {
    await page.goto("/");
    const editor = page.getByTestId("workbench-editor-textarea");
    await expect(editor).toBeVisible();

    await editor.click();
    await editor.pressSequentially(" /");
    const menu = page.getByTestId("slash-command-menu");
    await expect(menu).toBeVisible();

    for (const cmd of ["callout", "codegroup", "steps", "api", "conref", "heading", "note"]) {
      await expect(menu.locator(`[data-command="${cmd}"]`)).toBeVisible();
    }

    await menu.locator('[data-command="callout"]').click();
    await expect(editor).toHaveValue(/<note type="important">|<Callout type="info">/);
    await expect(page.getByTestId("workbench-preview")).toContainText("Key callout message");
  });

  test("opens persistent right drawer with Inspector, XML Diff, and Ask AI tabs", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: /Ask AI/i }).click();
    const drawer = page.getByTestId("unified-right-drawer");
    await expect(drawer).toBeVisible();

    await expect(drawer.getByRole("tab", { name: "Inspector" })).toBeVisible();
    await expect(drawer.getByRole("tab", { name: "XML Diff" })).toBeVisible();
    await expect(drawer.getByRole("tab", { name: "Ask AI" })).toHaveAttribute("aria-selected", "true");

    await drawer.getByRole("button", { name: "Explain conref lock" }).click();
    await expect(drawer).toContainText(/conref|CONREFS/i);
  });

  test("toggles DITA XML and Markdown / MDX editor modes", async ({ page }) => {
    await page.goto("/");
    const mdxTab = page.getByRole("tab", { name: "Markdown / MDX" });
    await mdxTab.click();
    await expect(mdxTab).toHaveAttribute("aria-selected", "true");
    await expect(page.getByTestId("workbench-preview")).toContainText("Markdown / MDX");
  });
});
