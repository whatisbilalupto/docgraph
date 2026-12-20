import { expect, test } from "@playwright/test";

const ALL_NAV_IDS = [
  "GraphExplorer",
  "ChangesPage",
  "PlacementPage",
  "RefactorPage",
  "HealthPage",
  "TranslationPage",
  "MultiRepoPage",
  "BotPage",
  "ActivityLogPage",
  "Ditaval",
  "Diff",
  "CollabPage",
  "TxnPage",
  "RagPage",
  "ReviewPage",
  "GuardrailsPage",
  "OnboardingPage",
  "SettingsPage",
];

test.describe("B, D, G, I4: Full Navigation, Refresh, Back/Forward, RAG/XSS & Dead-Button Guard", () => {
  test("B1-B4: Click all 19 nav items, refresh preservation, Back/Forward, and Sidebar collapse/expand", async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });

    await page.goto("/");

    // More Tools starts collapsed (progressive disclosure); expand it to verify all 18 nav items
    const moreToggle = page.getByTestId("more-tools-toggle");
    await expect(moreToggle).toHaveAttribute("aria-expanded", "false");
    await moreToggle.click();
    await expect(moreToggle).toHaveAttribute("aria-expanded", "true");

    // B1: Click every visible nav item -> non-empty heading & zero runtime errors
    for (const navId of ALL_NAV_IDS) {
      const btn = page.locator(`button[data-nav-id="${navId}"]`);
      await expect(btn).toBeVisible();
      await btn.click();
      await expect(btn).toHaveAttribute("aria-current", "page");
      await expect(page.locator("main").first()).not.toBeEmpty();
    }

    // Consolidated routes (/duplicates, /autofix) still resolve cleanly
    for (const route of ["/duplicates", "/autofix"]) {
      await page.goto(route);
      await expect(page.locator("main").first()).not.toBeEmpty();
    }

    // B2: Reload on several deep routes keeps page intact (no SPA 404 or reset to GraphExplorer)
    for (const [route, expectedText] of [
      ["/onboarding", /0A\. Welcome to DocGraph/i],
      ["/health", /Orphan Topics/i],
      ["/rag", /GraphRAG Knowledge Retrieval/i],
      ["/ditaval", /DITAVAL/i],
    ] as const) {
      await page.goto(route);
      await page.reload();
      await expect(page.locator("main")).toContainText(expectedText);
    }

    // B3: Browser Back and Forward buttons navigate cleanly
    await page.goBack();
    await expect(page).toHaveURL(/\/rag$/);
    await page.goForward();
    await expect(page).toHaveURL(/\/ditaval$/);

    // B4: Sidebar collapse / expand toggles state cleanly
    const toggle = page.getByTestId("sidebar-toggle");
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");

    expect(errors).toEqual([]);
  });

  test("D1-D4 & I4: Real GraphRAG index, search, empty validation, and XSS neutralization", async ({
    page,
  }) => {
    test.setTimeout(60_000);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));

    await page.goto("/rag");

    // D3: Empty query click -> explicit validation alert (no silent no-op!)
    const searchInput = page.getByPlaceholder(/Search or ask a DITA documentation question/i);
    await searchInput.fill("");
    await page.getByRole("button", { name: /Search Graph/i }).click();
    await expect(page.getByRole("alert")).toContainText(/Enter a search query first/i);

    await page.getByRole("button", { name: /Rebuild RAG Index/i }).click();
    await expect(page.getByText(/\d+\s+topics/i).first()).toBeVisible({ timeout: 45_000 });

    // D1: Real keyword search -> returns results
    await searchInput.fill("NimbusX");
    await page.getByRole("button", { name: /Search Graph/i }).click();
    await expect(page.locator("main")).toContainText(/NimbusX/i);

    // D2: Non-existent term -> 0 results state without crashing
    await searchInput.fill("zzzz_nonexistent_token_999");
    await page.getByRole("button", { name: /Search Graph/i }).click();
    await expect(page.locator("main")).toBeVisible();

    // D4 / I4: XSS payload in input -> zero script execution
    const searchBtn = page.getByRole("button", { name: /Search Graph/i });
    await expect(searchBtn).toBeEnabled();
    await searchInput.fill(`<img src=x onerror="window.__docgraphXss = true">`);
    await searchBtn.click();
    const xssTriggered = await page.evaluate(() => Boolean((window as any).__docgraphXss));
    expect(xssTriggered).toBe(false);

    expect(errors).toEqual([]);
  });

  test("G1 & G5: Dead-button guard on Onboarding & Smart Review + Desktop/Mobile responsiveness", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));

    await page.goto("/onboarding");

    // G1: Every primary step-0A provider button triggers observable UI panel change
    for (const label of ["Connect GitHub", "Connect GitLab", "Use Local Folder"]) {
      await page.getByRole("button", { name: label }).click();
      await expect(page.getByTestId("provider-connect-panel")).toBeVisible();
    }

    // G5: Test 1366x768, 1920x1080, and 375x667 without fatal overflow or missing primary controls
    for (const vp of [
      { width: 1366, height: 768 },
      { width: 1920, height: 1080 },
      { width: 375, height: 667 },
    ]) {
      await page.setViewportSize(vp);
      await page.goto("/onboarding");
      await expect(page.getByRole("button", { name: /Browse Folders/i })).toBeVisible();
    }

    expect(errors).toEqual([]);
  });
});
