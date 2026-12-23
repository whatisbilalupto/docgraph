import React from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import App from "../App.jsx";
import { docgraphClient, isOfflineProvider } from "../api/docgraphClient.ts";

function installBaseFetchMock() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : input?.url || "";
    const json = (data, status = 200) =>
      new Response(JSON.stringify(data), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    const text = (body, status = 200) =>
      new Response(body, {
        status,
        headers: { "Content-Type": "text/plain" },
      });

    if (url.includes("/api/topics")) {
      return json({
        total: 2,
        topics: [
          {
            node_key: "topics/install.dita|NimbusX|v3.0",
            id: "install",
            title: "Install Guide",
            file_path: "topics/install.dita",
            product: "NimbusX",
            version: "v3.0",
            status: "active",
          },
          {
            node_key: "docs/api.mdx|NimbusX|v3.0",
            id: "api",
            title: "API Quickstart",
            file_path: "docs/api.mdx",
            product: "NimbusX",
            version: "v3.0",
            status: "active",
          },
        ],
      });
    }
    if (url.includes("/api/topic/content")) {
      return json({
        file_path: "topics/install.dita",
        content: `<concept id="install"><title>Install Guide</title><conbody><p>Hello DITA</p></conbody></concept>`,
      });
    }
    if (url.includes("/api/onboarding/status")) {
      return json({ repo_path: "examples/nimbusx-demo", indexed: true, stats: { topics: 10, maps: 2, edges: 12, keys: 3 } });
    }
    if (url.includes("/api/settings/llm")) {
      return json({ provider: "rule-based", base_url: "", model: "none", temperature: 0.1 });
    }
    if (url.includes("/api/settings/dita-ot")) {
      return json({ dita_ot_path: "/opt/dita-ot", default_format: "html5" });
    }
    if (url.includes("/api/settings/rbac")) {
      return json({ users: { alice: "writer" }, block_self_approval: true });
    }
    if (url.includes("/api/guardrails")) {
      return json({ rules: [], provider: "rule-based", audit: { topics_scanned: 10, findings: [], pr_gate_status: "passed" } });
    }
    if (url.includes("/api/activity")) {
      return json({ items: [] });
    }
    if (url.includes("/api/automations/runs")) {
      return json({ runs: [] });
    }
    if (url.includes("/api/automations")) {
      return json({ automations: [] });
    }
    if (url.includes("/api/openapi/specs")) {
      return json({ specs: [] });
    }
    if (url.includes("/api/readiness")) {
      return json({ score: 78, grade: "B", sub_scores: { llms_txt: 80, structure: 75, citations: 70, openapi: 85, freshness: 80 } });
    }
    if (url.includes("/api/analytics/insights")) {
      return json({ page_views: 42, helpful_rate: 0.9, open_feedback: 2, content_gaps: 1 });
    }
    if (url.includes("/api/ask/gaps")) {
      return json({ gaps: [] });
    }
    if (url.includes("/api/llms.txt")) {
      return text("# NimbusX\n> Documentation index");
    }
    if (url.includes("/api/llms-full.txt")) {
      return text("# NimbusX Full Docs\n> Full corpus");
    }
    if (url.includes("/api/graph")) {
      return json({ nodes: [], edges: [] });
    }
    return json({ ok: true });
  });
}

describe("App shell, 7-item Sidebar, and legacy route aliases", () => {
  beforeEach(() => {
    window.history.pushState({}, "", "/");
    installBaseFetchMock();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders exactly 7 primary nav items with no More Tools clutter", async () => {
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Primary" });
    const buttons = nav.querySelectorAll("button[data-nav-id]");
    expect(buttons).toHaveLength(7);
    expect(screen.queryByTestId("more-tools-toggle")).not.toBeInTheDocument();

    const labels = Array.from(buttons).map((b) => b.querySelector("span.truncate")?.textContent?.trim());
    expect(labels).toEqual([
      "Workbench",
      "Graph",
      "Automations",
      "API Playground",
      "Insights",
      "Guardrails",
      "Settings",
    ]);
  });

  it("defaults to WorkbenchPage at / and navigates across all 7 pages", async () => {
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByTestId("workbench-page")).toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: "Primary" });
    await user.click(within(nav).getByRole("button", { name: "Graph" }));
    expect(screen.getByRole("group", { name: "Graph projection" })).toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: "Automations" }));
    expect(await screen.findByTestId("automations-page")).toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: "API Playground" }));
    expect(await screen.findByTestId("playground-page")).toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: "Insights" }));
    expect(await screen.findByTestId("insights-page")).toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: "Guardrails" }));
    expect(await screen.findByTestId("open-guardrail-drawer")).toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: "Settings" }));
    expect(await screen.findByTestId("settings-page")).toBeInTheDocument();
  });

  it("routes /onboarding directly to Settings Connect tab", async () => {
    window.history.pushState({}, "", "/onboarding");
    render(<App />);
    expect(await screen.findByTestId("settings-connect-panel")).toBeInTheDocument();
  });

  it("toggles sidebar collapse and light/dark theme cleanly", async () => {
    const user = userEvent.setup();
    render(<App />);
    const toggle = screen.getByTestId("sidebar-toggle");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");

    const themeBtn = screen.getByRole("button", { name: "Toggle theme" });
    await user.click(themeBtn);
    await waitFor(() => {
      expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    });
  });

  it("routes legacy URLs without 404s", async () => {
    window.history.pushState({}, "", "/changes");
    render(<App />);
    expect(await screen.findByTestId("automations-page")).toBeInTheDocument();
  });

  it("recognizes canonical rule-based offline provider IDs", () => {
    expect(isOfflineProvider("rule-based")).toBe(true);
    expect(isOfflineProvider("rule-based-offline")).toBe(true);
    expect(isOfflineProvider("ollama")).toBe(false);
    expect(typeof docgraphClient.runEditorAi).toBe("function");
    expect(typeof docgraphClient.approveAutomationRun).toBe("function");
    expect(typeof docgraphClient.generateOpenApiDocs).toBe("function");
  });
});
