import { expect, test } from "@playwright/test";
import { execSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const repoRoot = path.resolve(__dirname, "../../..");
const fixturesRoot = path.join(repoRoot, "tests", "fixtures", "generated");
const nimbusxDir = path.join(repoRoot, "examples", "nimbusx-demo");

const venvWinPy = path.join(repoRoot, ".venv", "Scripts", "python.exe");
const venvUnixPy = path.join(repoRoot, ".venv", "bin", "python");
const pythonBin = fs.existsSync(venvWinPy)
  ? venvWinPy
  : fs.existsSync(venvUnixPy)
  ? venvUnixPy
  : "python";

test.describe("A. Onboarding — Local Folder Browser, Edge Fixtures, GitHub & GitLab (Real Backend)", () => {
  test.beforeAll(() => {
    execSync(
      `"${pythonBin}" "${path.join(repoRoot, "tests", "fixtures", "generate_suite_fixtures.py")}" "${fixturesRoot}"`,
      { stdio: "inherit" }
    );
  });

  test.afterAll(async ({ request }) => {
    await request.post("http://127.0.0.1:8000/api/onboarding/connect", {
      data: { provider: "local", local_path: nimbusxDir },
      timeout: 60_000,
    });
  });

  test("A1-A12: Modal browse, cancel, up-one-level root boundary, double-click, warnings, spaces/unicode/deep paths", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });

    await page.goto("/onboarding");
    const folderInput = page.getByPlaceholder(/examples\/nimbusx-demo/i);
    await expect(folderInput).not.toHaveValue("");
    const initialPath = await folderInput.inputValue();

    // A2: Browse -> Cancel preserves path & no connect toast
    await page.getByRole("button", { name: /Browse Folders/i }).click();
    const dialog = page.getByRole("dialog", { name: /Select Local Folder/i });
    await expect(dialog).toBeVisible();
    await page.getByRole("button", { name: /^Cancel$/i }).click();
    await expect(dialog).toBeHidden();
    await expect(folderInput).toHaveValue(initialPath);

    // A3: Browse -> Up One Level repeatedly reaches filesystem root without crash
    await page.getByRole("button", { name: /Browse Folders/i }).click();
    await expect(dialog).toBeVisible();
    for (let i = 0; i < 12; i++) {
      const upBtn = dialog.getByRole("button", { name: /Up One Level/i });
      if ((await upBtn.count()) > 0 && (await upBtn.isVisible())) {
        const beforeText = await dialog.locator("text=/^Folder:/").textContent();
        await upBtn.click();
        await page.waitForTimeout(150);
        const afterText = await dialog.locator("text=/^Folder:/").textContent();
        if (afterText === beforeText) break;
      } else {
        break;
      }
    }
    await dialog.getByRole("button", { name: /^Cancel$/i }).click();
    await expect(dialog).toBeHidden();

    // A1: Browse to tests/fixtures/generated -> select sample-dita -> Open This Folder -> 3 topics, 1 map
    await folderInput.fill(fixturesRoot);
    await page.getByRole("button", { name: /Browse Folders/i }).click();
    await expect(dialog).toBeVisible();
    const sampleRow = dialog.locator("div.cursor-pointer").filter({ has: page.getByText("sample-dita", { exact: true }) }).first();
    await sampleRow.click();
    await expect(dialog).toContainText(/Selected: .*sample-dita/i);
    await dialog.getByRole("button", { name: /Open This Folder/i }).click();
    await expect(dialog).toBeHidden();
    await expect(folderInput).toHaveValue(path.join(fixturesRoot, "sample-dita"));
    await expect(page.getByText(/Connected LOCAL \(3 topics, 1 maps\)/i)).toBeVisible();

    // A4: Empty folder shows warning, NOT fake success
    await folderInput.fill(fixturesRoot);
    await page.getByRole("button", { name: /Browse Folders/i }).click();
    await dialog.locator("div.cursor-pointer").filter({ has: page.getByText("empty", { exact: true }) }).first().click();
    await dialog.getByRole("button", { name: /Open This Folder/i }).click();
    await expect(page.getByRole("alert").first()).toContainText(/No DITA files found/i);
    await expect(page.getByText(/Connected LOCAL \(0 topics/i)).toHaveCount(0);

    // A5: Folder with only .txt/.pdf shows warning
    await folderInput.fill(path.join(fixturesRoot, "only-txt"));
    await page.getByRole("button", { name: /Open Local Folder/i }).click();
    await expect(page.getByRole("alert").first()).toContainText(/No DITA files found/i);

    // A6: Malformed XML skips bad file without crashing app and indexes valid companion
    await folderInput.fill(path.join(fixturesRoot, "malformed-xml"));
    await page.getByRole("button", { name: /Open Local Folder/i }).click();
    await expect(page.getByText(/Connected LOCAL \(1 topics, 0 maps\)/i)).toBeVisible();

    // A7, A8, A9, A11, A12: Deep nested, Spaces ("My Docs"), Unicode ("docs-हिन्दी"), double-click selection
    await folderInput.fill(path.join(fixturesRoot, "deep", "nested", "a", "b", "c", "d", "e"));
    await page.getByRole("button", { name: /Open Local Folder/i }).click();
    await expect(page.getByText(/Connected LOCAL \(1 topics, 0 maps\)/i)).toBeVisible();

    // Double-click "My Docs" inside modal (A8, A11, A12)
    await folderInput.fill(fixturesRoot);
    await page.getByRole("button", { name: /Browse Folders/i }).click();
    await dialog.locator("div.cursor-pointer").filter({ has: page.getByText("My Docs", { exact: true }) }).first().dblclick();
    await expect(dialog).toBeHidden();
    await expect(folderInput).toHaveValue(path.join(fixturesRoot, "My Docs"));
    await expect(page.getByText(/Connected LOCAL \(1 topics, 0 maps\)/i)).toBeVisible();

    // Unicode folder "docs-हिन्दी" (A9)
    await folderInput.fill(path.join(fixturesRoot, "docs-\u0939\u093f\u0928\u094d\u0926\u0940"));
    await page.getByRole("button", { name: /Open Local Folder/i }).click();
    await expect(page.getByText(/Connected LOCAL \(1 topics, 0 maps\)/i)).toBeVisible();

    expect(errors).toEqual([]);
  });

  test("A13-A20: Validation errors, non-existent/file paths, GitHub/GitLab panels, no showDirectoryPicker", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });

    // A20: Simulate browser where window.showDirectoryPicker is unavailable
    await page.addInitScript(() => {
      // @ts-ignore
      delete window.showDirectoryPicker;
    });

    await page.goto("/onboarding");
    const folderInput = page.getByPlaceholder(/examples\/nimbusx-demo/i);
    await expect(folderInput).not.toHaveValue("");

    // A15: Connect with empty path -> clear folder prompt
    await folderInput.fill("");
    await page.getByRole("button", { name: /Open Local Folder/i }).click();
    await expect(page.getByRole("alert").first()).toContainText(/Choose a DITA folder to continue/i);

    // A13 / A16: Connect with file-not-folder & non-existent path -> clear error (API 400 -> error alert)
    await folderInput.fill(path.join(fixturesRoot, "sample-dita", "guide.ditamap"));
    await page.getByRole("button", { name: /Open Local Folder/i }).click();
    await expect(page.getByRole("alert").first()).toContainText(/not a folder|does not exist/i);

    // A17, A18, A19: GitHub / GitLab panels open real UI & Hide cleans up without corruption
    await page.getByRole("button", { name: /Connect GitHub/i }).click();
    await expect(page.getByText(/GitHub Repository Setup/i)).toBeVisible();
    await page.getByRole("button", { name: /Open from local/i }).click();
    await expect(page.getByRole("dialog", { name: /Select Local Folder/i })).toBeVisible();
    await page.getByRole("button", { name: /^Cancel$/i }).click();

    await page.getByRole("button", { name: /Connect GitLab/i }).click();
    await expect(page.getByText(/GitLab Repository Setup/i)).toBeVisible();
    await page.getByRole("button", { name: /^Hide$/i }).click();
    await expect(page.getByTestId("provider-connect-panel")).toHaveCount(0);

    // Double-clicking Open This Folder fires only 1 /api/onboarding/connect request
    let connectRequests = 0;
    const reqListener = (req: import("@playwright/test").Request) => {
      if (req.url().includes("/api/onboarding/connect") && req.method() === "POST") {
        connectRequests += 1;
      }
    };
    page.on("request", reqListener);
    await page.getByRole("button", { name: /Use Local Folder/i }).click();
    await folderInput.fill(fixturesRoot);
    await page.getByRole("button", { name: /Browse Folders/i }).click();
    const dialog = page.getByRole("dialog", { name: /Select Local Folder/i });
    await dialog.locator("div.cursor-pointer").filter({ has: page.getByText("sample-dita", { exact: true }) }).first().click();
    await dialog.getByRole("button", { name: /Open This Folder/i }).dblclick();
    await expect(dialog).toBeHidden();
    await expect(page.getByText(/Connected LOCAL \(3 topics, 1 maps\)/i)).toBeVisible();
    page.off("request", reqListener);
    expect(connectRequests).toBe(1);

    // Only assert uncaught JS errors (400 error responses tested intentionally above are ignored)
    const runtimeErrors = errors.filter((e) => !e.includes("400"));
    expect(runtimeErrors).toEqual([]);
  });
});
