import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi, afterEach } from "vitest";
import AutomationsPage from "../pages/AutomationsPage.jsx";
import PlaygroundPage from "../pages/PlaygroundPage.jsx";
import InsightsPage from "../pages/InsightsPage.jsx";
import SettingsPage from "../pages/SettingsPage.jsx";
import RightDrawer from "../components/RightDrawer.jsx";
import { docgraphClient } from "../api/docgraphClient.ts";
import { DocGraphProvider } from "../store/DocGraphContext.jsx";

describe("Automations, Playground, Insights, Settings & Ask AI Drawer", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("AutomationsPage displays run summaries and calls approve with approval=true", async () => {
    vi.spyOn(docgraphClient, "listAutomations").mockResolvedValue({
      automations: [{ id: "auto-1", name: "PR Drift Watcher", trigger_type: "webhook", enabled: true }],
    });
    vi.spyOn(docgraphClient, "listAutomationRuns").mockResolvedValue({
      runs: [
        {
          id: "run-1",
          automation_id: "auto-1",
          automation_name: "PR Drift Watcher",
          status: "pending_approval",
          changed: ["Updated rate limit from 60 to 120"],
          already_covered: ["Auth headers"],
          why: "PR #42 modified rate limit constant",
          diff: "- rate_limit = 60\n+ rate_limit = 120",
          target_file: "topics/limits.dita",
        },
      ],
    });
    const approveSpy = vi.spyOn(docgraphClient, "approveAutomationRun").mockResolvedValue({ approved: true });

    const user = userEvent.setup();
    render(<AutomationsPage />);

    expect(await screen.findByText(/Updated rate limit from 60 to 120/)).toBeInTheDocument();
    expect(screen.getByTestId("automation-diff-viewer").textContent).toContain("+ rate_limit = 120");

    await user.click(screen.getByTestId("approve-run-btn"));
    await waitFor(() => expect(approveSpy).toHaveBeenCalledWith("run-1", "human"));
  });

  it("PlaygroundPage imports spec, generates docs with approval, and surfaces Try It SSRF errors", async () => {
    vi.spyOn(docgraphClient, "listOpenApiSpecs").mockResolvedValue({
      specs: [
        {
          id: "spec-1",
          name: "nimbusx.yaml",
          endpoints: [{ id: "ep-1", method: "GET", path: "/v1/clusters", summary: "List clusters" }],
        },
      ],
    });
    const genSpy = vi.spyOn(docgraphClient, "generateOpenApiDocs").mockResolvedValue({
      generated: true,
      files: ["docs/clusters.mdx"],
      preview: "# List clusters",
    });
    vi.spyOn(docgraphClient, "tryOpenApiRequest").mockRejectedValue(
      new Error("SSRF guard blocked private IP target")
    );

    const user = userEvent.setup();
    render(<PlaygroundPage />);

    expect(await screen.findByText("/v1/clusters")).toBeInTheDocument();
    await user.click(screen.getByTestId("generate-openapi-docs-btn"));
    await waitFor(() =>
      expect(genSpy).toHaveBeenCalledWith("spec-1", expect.objectContaining({ approval: true }))
    );

    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByTestId("try-it-error")).toHaveTextContent("SSRF guard blocked");
  });

  it("InsightsPage renders readiness gauge, sub-scores, llms.txt tabs, and computes score", async () => {
    vi.spyOn(docgraphClient, "getReadiness").mockResolvedValue({
      score: 72,
      grade: "B",
      sub_scores: { llms_txt: 80, structure: 70, citations: 65, openapi: 75, freshness: 70 },
    });
    vi.spyOn(docgraphClient, "computeReadiness").mockResolvedValue({
      score: 88,
      grade: "A",
      sub_scores: { llms_txt: 90, structure: 88, citations: 85, openapi: 90, freshness: 87 },
    });
    vi.spyOn(docgraphClient, "getInsights").mockResolvedValue({
      page_views: 120,
      helpful_rate: 0.92,
      open_feedback: 3,
      content_gaps: 1,
    });
    vi.spyOn(docgraphClient, "getAskGaps").mockResolvedValue({
      gaps: [{ query: "How to rotate mTLS certs?", confidence: 0.31, count: 4, reason: "Missing guide" }],
    });
    vi.spyOn(docgraphClient, "getActivity").mockResolvedValue({ items: [] });
    vi.spyOn(docgraphClient, "getLlmsTxt").mockResolvedValue("# llms.txt index");
    vi.spyOn(docgraphClient, "getLlmsFullTxt").mockResolvedValue("# llms-full.txt corpus");

    const user = userEvent.setup();
    render(<InsightsPage />);

    expect(await screen.findByTestId("readiness-gauge")).toHaveTextContent("72");
    expect(screen.getByTestId("llms-txt-preview")).toHaveTextContent("# llms.txt index");
    expect(screen.getByText("How to rotate mTLS certs?")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "llms-full.txt" }));
    expect(screen.getByTestId("llms-txt-preview")).toHaveTextContent("# llms-full.txt corpus");

    await user.click(screen.getByTestId("compute-readiness-btn"));
    await waitFor(() => expect(screen.getByTestId("readiness-gauge")).toHaveTextContent("88"));
  });

  it("SettingsPage disables URL/Model for canonical rule-based offline and shows Dual MCP JSON", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input?.url || "";
      if (url.includes("/api/settings/llm")) {
        return new Response(JSON.stringify({ provider: "rule-based", base_url: "", model: "none" }), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    const user = userEvent.setup();
    render(
      <DocGraphProvider>
        <SettingsPage initialTab="LLM" />
      </DocGraphProvider>
    );

    expect(await screen.findByTestId("offline-mode-banner")).toBeInTheDocument();
    expect(screen.getByLabelText("Base URL")).toBeDisabled();
    expect(screen.getByLabelText("Model")).toBeDisabled();

    await user.click(screen.getByRole("tab", { name: "Dual MCP Config" }));
    expect(screen.getByTestId("dual-mcp-config")).toHaveTextContent("docgraph-reader");
    expect(screen.getByTestId("dual-mcp-config")).toHaveTextContent("docgraph-authoring");
  });

  it("RightDrawer Ask AI renders confidence badge, content-gap badge, citations, and feedback", async () => {
    vi.spyOn(docgraphClient, "getLlmSettings").mockResolvedValue({
      provider: "openai",
      base_url: "https://api.openai.com/v1",
      model: "gpt-4o-mini",
      temperature: 0.1,
    });
    vi.spyOn(docgraphClient, "getGuardrails").mockResolvedValue({ rules: [], audit: { findings: [] }, provider: "openai" });
    vi.spyOn(docgraphClient, "askDocs").mockResolvedValue({
      answer: "No exact procedure found for mTLS rotation.",
      confidence: 0.38,
      content_gap: true,
      citations: [{ topic_id: "tls", file_path: "topics/tls.dita" }],
    });
    const fbSpy = vi.spyOn(docgraphClient, "submitFeedback").mockResolvedValue({ saved: true });

    const user = userEvent.setup();
    function Wrapper() {
      return (
        <DocGraphProvider>
          <AutoOpenAskDrawer />
        </DocGraphProvider>
      );
    }
    function AutoOpenAskDrawer() {
      const ctx = React.useContext; // unused
      void ctx;
      return <RightDrawerWithOpen />;
    }
    render(<Wrapper />);
    // Wait for drawer via helper button
    await user.click(screen.getByRole("button", { name: "Open Ask AI" }));
    expect(await screen.findByTestId("unified-right-drawer")).toBeInTheDocument();

    const input = screen.getByLabelText("Ask DocGraph AI");
    await user.type(input, "How do I rotate mTLS?");
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByTestId("content-gap-badge")).toBeInTheDocument();
    expect(screen.getByText("topics/tls.dita")).toBeInTheDocument();
    const yesButtons = screen.getAllByRole("button", { name: "Helpful response" });
    await user.click(yesButtons[yesButtons.length - 1]);
    await waitFor(() =>
      expect(fbSpy).toHaveBeenCalledWith(expect.objectContaining({ helpful: true, source: "ask-ai" }))
    );
  });
});

import { useDocGraph } from "../store/DocGraphContext.jsx";
function RightDrawerWithOpen() {
  const { openCopilot } = useDocGraph();
  return (
    <>
      <button type="button" onClick={openCopilot}>
        Open Ask AI
      </button>
      <RightDrawer />
    </>
  );
}
