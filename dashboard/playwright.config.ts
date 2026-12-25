import { defineConfig, devices } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const repoRoot = path.resolve(__dirname, "..");
const venvWinPy = path.join(repoRoot, ".venv", "Scripts", "python.exe");
const venvUnixPy = path.join(repoRoot, ".venv", "bin", "python");
const pythonBin = fs.existsSync(venvWinPy)
  ? venvWinPy
  : fs.existsSync(venvUnixPy)
  ? venvUnixPy
  : "python";

const defaultDemoRepo = path.join(repoRoot, "examples", "nimbusx-demo");
const defaultFedCfg = path.join(repoRoot, "examples", "federation-demo", "repos.yaml");

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 45_000,
  expect: {
    timeout: 10_000,
  },
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: "http://localhost:5173",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
    ...(process.env.PW_CROSS_BROWSER
      ? [
          {
            name: "firefox",
            use: { ...devices["Desktop Firefox"] },
          },
        ]
      : []),
  ],
  webServer: [
    {
      command: `"${pythonBin}" "${path.join(repoRoot, "scripts", "start_ci_backend.py")}"`,
      cwd: repoRoot,
      url: "http://127.0.0.1:8000/api/onboarding/status",
      reuseExistingServer: true,
      timeout: 120_000,
      env: {
        ...process.env,
        DOCGRAPH_REPO: defaultDemoRepo,
        DOCGRAPH_REPOS_CONFIG: defaultFedCfg,
        DITA_OT_MOCK: "true",
      },
    },
    {
      command: "npm run dev -- --port 5173",
      cwd: __dirname,
      url: "http://localhost:5173",
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
});
