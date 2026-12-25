/**
 * Playwright demo recorder for DocGraph v4 (Documentation.AI Workbench).
 * Records 6 narrated scenes (1280x720 .webm) + poster PNGs + narration scripts.
 *
 * Usage:
 *   BASE_URL=http://localhost:5173 OUT_DIR=media/v4 node dashboard/tests/demo/record-v4-demos.mjs
 */

import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const BASE_URL = process.env.BASE_URL || "http://localhost:5173";
const OUT_DIR = path.resolve(process.env.OUT_DIR || "media/v4");
const RAW_DIR = path.join(OUT_DIR, "raw");
const POSTER_DIR = path.join(OUT_DIR, "posters");

fs.mkdirSync(RAW_DIR, { recursive: true });
fs.mkdirSync(POSTER_DIR, { recursive: true });

const SCENES = [
  {
    id: "01-workbench-editor-ai",
    title: "Workbench Block Editor & In-Editor AI",
    narration:
      "Welcome to DocGraph v4, an AI-native documentation workbench built on a version-aware DITA knowledge graph. In the Workbench editor, writers switch seamlessly between DITA XML and Markdown MDX, type slash commands to insert reusable blocks like callouts and steps, and run the built-in AI assistant to draft, rewrite, or review content offline or with local Ollama. Every save requires explicit human approval.",
    async run(page) {
      await page.goto(`${BASE_URL}/`, { waitUntil: "networkidle" });
      await page.waitForTimeout(1200);
      const mdxBtn = page.getByRole("button", { name: /Markdown|MDX/i }).first();
      if (await mdxBtn.isVisible().catch(() => false)) {
        await mdxBtn.click();
        await page.waitForTimeout(800);
      }
      const ditaBtn = page.getByRole("button", { name: /DITA XML/i }).first();
      if (await ditaBtn.isVisible().catch(() => false)) {
        await ditaBtn.click();
        await page.waitForTimeout(700);
      }
      const editor = page.locator("textarea").first();
      if (await editor.isVisible().catch(() => false)) {
        await editor.click();
        await editor.press("End");
        await editor.type("\n/");
        await page.waitForTimeout(1500);
        const calloutItem = page.getByRole("button", { name: /callout/i }).first();
        if (await calloutItem.isVisible().catch(() => false)) {
          await calloutItem.click();
          await page.waitForTimeout(1000);
        }
      }
      const splitBtn = page.getByRole("button", { name: /^Split$/i }).first();
      if (await splitBtn.isVisible().catch(() => false)) {
        await splitBtn.click();
        await page.waitForTimeout(1200);
      }
    },
  },
  {
    id: "02-knowledge-graph",
    title: "Composite Knowledge Graph Explorer",
    narration:
      "In the Knowledge Graph view, every node is keyed by file path, product, and version so shared topics across releases never collide. Explore dependencies across three interactive projections: an OWL ontology view with isolated violet orphans, a 3D globe cluster projection, and a flat React Flow graph.",
    async run(page) {
      await page.goto(`${BASE_URL}/graph`, { waitUntil: "networkidle" });
      await page.waitForTimeout(1600);
      const globeBtn = page.getByRole("button", { name: "Globe", exact: true });
      if (await globeBtn.isVisible().catch(() => false)) {
        await globeBtn.click();
        await page.waitForTimeout(2000);
      }
      const flatBtn = page.getByRole("button", { name: "2D Flat", exact: true });
      if (await flatBtn.isVisible().catch(() => false)) {
        await flatBtn.click();
        await page.waitForTimeout(1800);
      }
      const owlBtn = page.getByRole("button", { name: "OWL Graph", exact: true });
      if (await owlBtn.isVisible().catch(() => false)) {
        await owlBtn.click();
        await page.waitForTimeout(1200);
      }
    },
  },
  {
    id: "03-automations-inbox",
    title: "Self-Updating Automations & Approval Inbox",
    narration:
      "DocGraph keeps docs up to date automatically. Configure cron schedules, webhook code-diff triggers, user-feedback self-heal pipelines, and changelog generators. Every run lands in the Approval Inbox with a clear summary of what changed, what was already covered, and why, requiring explicit human approval before publishing.",
    async run(page) {
      await page.goto(`${BASE_URL}/automations`, { waitUntil: "networkidle" });
      await page.waitForTimeout(1500);
      const triggersTab = page.getByRole("tab", { name: /Triggers/i }).first();
      if (await triggersTab.isVisible().catch(() => false)) {
        await triggersTab.click();
        await page.waitForTimeout(1800);
      }
      const inboxTab = page.getByRole("tab", { name: /Approval Inbox|Inbox/i }).first();
      if (await inboxTab.isVisible().catch(() => false)) {
        await inboxTab.click();
        await page.waitForTimeout(1600);
      }
    },
  },
  {
    id: "04-openapi-playground",
    title: "OpenAPI Import & Interactive API Playground",
    narration:
      "Import OpenAPI YAML or JSON specs to generate structured DITA reference topics or MDX API documentation. Writers and developers can test endpoints directly inside the SSRF-guarded Try It playground.",
    async run(page) {
      await page.goto(`${BASE_URL}/playground`, { waitUntil: "networkidle" });
      await page.waitForTimeout(2200);
      const tryIt = page.getByRole("tab", { name: /Try It/i }).first();
      if (await tryIt.isVisible().catch(() => false)) {
        await tryIt.click();
        await page.waitForTimeout(1600);
      }
    },
  },
  {
    id: "05-insights-readiness-llms",
    title: "Agent Readiness Score, llms.txt & AI Insights",
    narration:
      "The Insights dashboard computes an Agent Readiness Score from zero to one hundred across retrievability, structure, llms.txt coverage, link health, and freshness. Export auto-generated llms.txt and llms-full.txt files for AI crawlers, and track low-confidence Ask AI queries as actionable content gaps.",
    async run(page) {
      await page.goto(`${BASE_URL}/insights`, { waitUntil: "networkidle" });
      await page.waitForTimeout(1800);
      const fullTab = page.getByRole("tab", { name: /llms-full\.txt/i }).first();
      if (await fullTab.isVisible().catch(() => false)) {
        await fullTab.click();
        await page.waitForTimeout(1500);
      }
      const shortTab = page.getByRole("tab", { name: /^llms\.txt$/i }).first();
      if (await shortTab.isVisible().catch(() => false)) {
        await shortTab.click();
        await page.waitForTimeout(1200);
      }
    },
  },
  {
    id: "06-ask-ai-guardrails-settings",
    title: "Cited Ask AI, Guardrails & Dual MCP Settings",
    narration:
      "From any page, open the cited Ask AI drawer with Command-I for version-scoped answers and one-click helpfulness feedback. Enforce style, accessibility, and inclusiveness policies in Guardrails, and copy Dual MCP configs in Settings for both read-only Reader chatbots and full Authoring coding agents.",
    async run(page) {
      await page.goto(`${BASE_URL}/guardrails`, { waitUntil: "networkidle" });
      await page.waitForTimeout(1400);
      await page.goto(`${BASE_URL}/settings`, { waitUntil: "networkidle" });
      await page.waitForTimeout(1200);
      const mcpTab = page.getByRole("tab", { name: /MCP/i }).first();
      if (await mcpTab.isVisible().catch(() => false)) {
        await mcpTab.click();
        await page.waitForTimeout(1400);
      }
      const askBtn = page.getByRole("button", { name: /Ask AI|AI Copilot/i }).first();
      if (await askBtn.isVisible().catch(() => false)) {
        await askBtn.click();
        await page.waitForTimeout(1600);
      }
    },
  },
];

async function main() {
  const browser = await chromium.launch({ headless: true });
  const manifest = [];

  for (const scene of SCENES) {
    console.log(`Recording scene: ${scene.id}`);
    const context = await browser.newContext({
      viewport: { width: 1280, height: 720 },
      recordVideo: {
        dir: RAW_DIR,
        size: { width: 1280, height: 720 },
      },
    });
    const page = await context.newPage();
    try {
      await scene.run(page);
      const posterPath = path.join(POSTER_DIR, `${scene.id}.png`);
      await page.screenshot({ path: posterPath, fullPage: false });
      const video = page.video();
      await context.close();
      const rawPath = await video.path();
      const destWebm = path.join(RAW_DIR, `${scene.id}.webm`);
      if (rawPath !== destWebm) {
        fs.copyFileSync(rawPath, destWebm);
        fs.unlinkSync(rawPath);
      }
      manifest.push({
        id: scene.id,
        title: scene.title,
        narration: scene.narration,
        webm: destWebm,
        poster: posterPath,
      });
    } catch (err) {
      await context.close();
      throw err;
    }
  }

  await browser.close();
  const manifestPath = path.join(OUT_DIR, "scenes.json");
  fs.writeFileSync(manifestPath, JSON.stringify({ base_url: BASE_URL, scenes: manifest }, null, 2));
  console.log(`Wrote ${manifest.length} scenes to ${manifestPath}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
