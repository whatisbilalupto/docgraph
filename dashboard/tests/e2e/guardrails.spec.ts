import { expect, test } from "@playwright/test";

test.describe("Guardrails Ruleset Drawer & Re-Audit Flow (Real Backend)", () => {
  test("Uploads YAML ruleset, saves & re-audits, updates Changes PR gate and Activity Log", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));

    await page.goto("/guardrails");
    await expect(page.getByTestId("open-guardrail-drawer")).toBeVisible();
    await page.getByTestId("open-guardrail-drawer").click();

    const drawer = page.getByTestId("guardrail-drawer");
    await expect(drawer).toBeVisible();

    const yamlPayload = [
      "rules:",
      '  - id: "no-legacy-cli-flag"',
      '    category: "terminology"',
      '    pattern: "--legacy-init"',
      '    replacement: "--bootstrap"',
      '    severity: warn',
    ].join("\n");

    await page.getByTestId("guardrail-ruleset-upload").setInputFiles({
      name: "guardrails.yaml",
      mimeType: "text/yaml",
      buffer: Buffer.from(yamlPayload, "utf-8"),
    });

    await expect(drawer.getByText(/Merged 1 rule\(s\)/i)).toBeVisible();
    await drawer.getByRole("button", { name: /Save & Re-Audit/i }).click();
    await expect(drawer).toBeHidden({ timeout: 25_000 });
    await expect(page.getByText(/Policy Updated:/i)).toBeVisible();

    await page.goto("/changes");
    await expect(page.getByTestId("changes-pr-gate-banner")).toBeVisible();

    await page.goto("/activity");
    await expect(page.getByText("Policy Updated").first()).toBeVisible();

    expect(errors).toEqual([]);
  });
});
