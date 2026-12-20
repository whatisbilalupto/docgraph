import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { DocGraphProvider, useDocGraph } from "../store/DocGraphContext.jsx";
import { docgraphClient } from "../api/docgraphClient.ts";
import SettingsPage from "../pages/SettingsPage.jsx";
import OwlGraphCanvas from "../components/OwlGraphCanvas.jsx";
import GraphExplorer from "../pages/GraphExplorer.jsx";

vi.mock("@xyflow/react", () => ({
  ReactFlowProvider: ({ children }) => <div data-testid="rf-provider">{children}</div>,
  ReactFlow: ({ nodes }) => <div data-testid="rf-canvas">nodes:{nodes.length}</div>,
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
}));

function ContextHarness() {
  const {
    theme,
    toggleTheme,
    rightDrawerOpen,
    rightDrawerTab,
    openCopilot,
    openInspectorForNode,
    explorationStack,
    stageFixInChanges,
    stagedChangeYaml,
  } = useDocGraph();
  return (
    <div>
      <span data-testid="ctx-theme">{theme}</span>
      <span data-testid="ctx-drawer">{`${rightDrawerOpen}:${rightDrawerTab}`}</span>
      <span data-testid="ctx-stack">{explorationStack.join(">")}</span>
      <span data-testid="ctx-yaml">{stagedChangeYaml}</span>
      <button type="button" onClick={toggleTheme}>Toggle Theme</button>
      <button type="button" onClick={openCopilot}>Open Copilot</button>
      <button
        type="button"
        onClick={() => openInspectorForNode({ id: "t1", node_key: "t1|P|1", file_path: "topics/t1.dita", title: "T1" })}
      >
        Inspect Node
      </button>
      <button type="button" onClick={() => stageFixInChanges("change_id: CHG-1")}>Stage Fix</button>
    </div>
  );
}

describe("Hardening Suite: DocGraphContext, docgraphClient, SettingsPage, Graph canvases", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
    document.documentElement.setAttribute("data-theme", "dark");
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it("manages DocGraphContext theme, drawer tabs, exploration stack, and Ctrl+I shortcut", () => {
    global.fetch = vi.fn().mockResolvedValue({ ok: true, text: async () => "{}", json: async () => ({}) });
    const onNav = vi.fn();
    render(
      <DocGraphProvider onNavigatePage={onNav}>
        <ContextHarness />
      </DocGraphProvider>
    );

    expect(screen.getByTestId("ctx-theme")).toHaveTextContent("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");

    fireEvent.click(screen.getByRole("button", { name: "Toggle Theme" }));
    expect(screen.getByTestId("ctx-theme")).toHaveTextContent("light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");

    fireEvent.click(screen.getByRole("button", { name: "Inspect Node" }));
    expect(screen.getByTestId("ctx-drawer")).toHaveTextContent("true:inspector");
    expect(screen.getByTestId("ctx-stack")).toHaveTextContent("topics/t1.dita");

    fireEvent.click(screen.getByRole("button", { name: "Open Copilot" }));
    expect(screen.getByTestId("ctx-drawer")).toHaveTextContent("true:copilot");

    fireEvent.keyDown(window, { key: "i", ctrlKey: true });
    expect(screen.getByTestId("ctx-drawer")).toHaveTextContent("false:copilot");

    fireEvent.click(screen.getByRole("button", { name: "Stage Fix" }));
    expect(screen.getByTestId("ctx-yaml")).toHaveTextContent("change_id: CHG-1");
    expect(onNav).toHaveBeenCalledWith("ChangesPage");
  });

  it("parses 4xx, 5xx, non-JSON error text, and network drops in docgraphClient", async () => {
    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: false,
      status: 400,
      text: async () => JSON.stringify({ detail: "Bad path traversal" }),
    });
    await expect(docgraphClient.getGraph()).rejects.toThrow("Bad path traversal");

    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: false,
      status: 500,
      text: async () => "Internal Server Error",
    });
    await expect(docgraphClient.getHealth()).rejects.toThrow("Internal Server Error");

    global.fetch = vi.fn().mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(docgraphClient.getGuardrails()).rejects.toThrow("Failed to fetch");
  });

  it("askCopilot falls back gracefully when Ollama fails and bypasses fetch in rule-based mode", async () => {
    global.fetch = vi.fn().mockRejectedValue(new Error("Connection refused"));
    const reply = await docgraphClient.askCopilot("Explain conref lock", {
      provider: "ollama",
      baseUrl: "http://127.0.0.1:11434/v1",
      model: "llama3.1:8b",
    });
    expect(reply.fallbackNotice).toMatch(/Ollama unreachable/i);
    expect(reply.citations?.length).toBeGreaterThan(0);

    const fetchSpy = vi.fn();
    global.fetch = fetchSpy;
    const offlineReply = await docgraphClient.askCopilot("Trace 2-hop conref blast radius", {
      provider: "rule-based",
    });
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(offlineReply.fallbackNotice).toBeUndefined();
    expect(offlineReply.content).toMatch(/CONREFS/i);
  });

  it("SettingsPage disables Base URL/Model in Rule-based Offline mode and uses accessible tabs", async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      text: async () => JSON.stringify({ provider: "ollama", base_url: "http://localhost:11434/v1", model: "llama3.1:8b" }),
      json: async () => ({ provider: "ollama", base_url: "http://localhost:11434/v1", model: "llama3.1:8b" }),
    });
    render(
      <DocGraphProvider>
        <SettingsPage />
      </DocGraphProvider>
    );

    const tablist = screen.getByRole("tablist", { name: /Settings sections/i });
    expect(tablist).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "LLM" })).toHaveAttribute("aria-selected", "true");

    const select = screen.getByLabelText(/Provider/i);
    fireEvent.change(select, { target: { value: "rule-based" } });
    expect(screen.getByText(/Offline mode active/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Base URL/i)).toBeDisabled();
    expect(screen.getByLabelText(/Model/i)).toBeDisabled();

    fireEvent.click(screen.getByRole("tab", { name: "DITA-OT" }));
    expect(screen.getByRole("heading", { name: "DITA-OT Publishing Bridge" })).toBeInTheDocument();
  });

  it("renders OwlGraphCanvas empty state and handles cyclic edges without crashing", () => {
    const { rerender } = render(<OwlGraphCanvas nodes={[]} edges={[]} />);
    expect(screen.getByText(/No graph nodes match the active filters/i)).toBeInTheDocument();

    const cyclicNodes = [
      { node_key: "a", id: "a", title: "A", health: "healthy" },
      { node_key: "b", id: "b", title: "B", health: "warning" },
    ];
    const cyclicEdges = [
      { id: "e1", source: "a", target: "b", edge_type: "CONREFS", owl_property: "dita:conrefs" },
      { id: "e2", source: "b", target: "a", edge_type: "XREFS", owl_property: "dita:xrefs" },
    ];
    rerender(
      <OwlGraphCanvas nodes={cyclicNodes} edges={cyclicEdges} selectedNodeKey="a" hopDepth="2-hop" />
    );
    expect(screen.getByTestId("owl-graph-svg")).toBeInTheDocument();
  });

  it("GraphExplorer switches projections with aria-pressed and shows empty state on unmatched filter", async () => {
    global.fetch = vi.fn().mockResolvedValue({ ok: true, text: async () => "{}", json: async () => ({}) });
    render(
      <DocGraphProvider>
        <GraphExplorer />
      </DocGraphProvider>
    );

    const owlBtn = screen.getByRole("button", { name: "OWL Graph" });
    const globeBtn = screen.getByRole("button", { name: "Globe" });
    const flatBtn = screen.getByRole("button", { name: "2D Flat" });

    expect(owlBtn).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(globeBtn);
    expect(globeBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("globe-canvas")).toBeInTheDocument();

    fireEvent.click(flatBtn);
    expect(flatBtn).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(screen.getByTestId("rf-canvas")).toBeInTheDocument());

    const showFiltersBtn = screen.queryByRole("button", { name: "Show Filters" });
    if (showFiltersBtn) fireEvent.click(showFiltersBtn);
    const search = screen.getByLabelText(/Search topics or OWL class/i);
    fireEvent.change(search, { target: { value: "___no_match_zzz___" } });
    expect(screen.getByTestId("graph-empty-state")).toBeInTheDocument();
    expect(screen.getByText("Showing 0 of 0 topics")).toBeInTheDocument();
  });
});
