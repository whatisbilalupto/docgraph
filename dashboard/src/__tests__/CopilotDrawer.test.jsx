import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import App from "../App.jsx";
import { docgraphClient } from "../api/docgraphClient.ts";

vi.mock("@xyflow/react", () => ({
  ReactFlowProvider: ({ children }) => <div>{children}</div>,
  ReactFlow: () => <div data-testid="rf-canvas" />,
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
  useReactFlow: () => ({ zoomIn: vi.fn(), zoomOut: vi.fn(), fitView: vi.fn() }),
  useNodesState: () => [[], vi.fn(), vi.fn()],
  useEdgesState: () => [[], vi.fn(), vi.fn()],
}));

describe("AI Copilot Drawer, Ollama Fallback & Handoffs", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.history.pushState({}, "", "/");
  });

  it("opens via [AI Copilot] button and Ctrl+I, switches tabs without closing, and handles Ollama fallback", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("Connection refused"));

    render(<App />);

    // Open via Ctrl+I
    fireEvent.keyDown(window, { key: "i", ctrlKey: true });
    const drawer = await screen.findByTestId("unified-right-drawer");
    expect(drawer).toBeInTheDocument();

    // Switch segmented tabs without closing drawer
    fireEvent.click(screen.getByRole("tab", { name: /^Inspector$/i }));
    expect(screen.getByText(/No topic selected/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /^XML Diff$/i }));
    expect(screen.getByText(/No PR diff loaded/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /^AI Copilot$/i }));
    expect(screen.getByTestId("unified-right-drawer")).toBeInTheDocument();

    // Click quick-prompt chip -> Ollama unreachable fallback banner + handoffs
    fireEvent.click(screen.getByRole("button", { name: /Trace 2-hop conref blast radius/i }));
    expect(await screen.findByTestId("copilot-fallback-banner")).toHaveTextContent(
      /Ollama unreachable — using local deterministic fallback/i
    );

    // Click Open Spec in Changes -> switches to /changes and populates YAML
    fireEvent.click(screen.getByRole("button", { name: /Open Spec in Changes/i }));
    await waitFor(() => expect(window.location.pathname).toBe("/changes"));
    expect(await screen.findByDisplayValue(/CHG-CONREF-AUDIT-01/i)).toBeInTheDocument();
  });

  it("bypasses network in Rule-based Offline mode cleanly", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const res = await docgraphClient.askCopilot("Explain conref lock", {
      provider: "rule-based-offline",
    });
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(res.fallbackNotice).toBeUndefined();
    expect(res.citations?.length).toBeGreaterThan(0);
  });
});
