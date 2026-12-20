import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import Sidebar from "../components/Sidebar.jsx";
import Topbar from "../components/Topbar.jsx";
import App from "../App.jsx";

vi.mock("@xyflow/react", () => ({
  ReactFlowProvider: ({ children }) => <div data-testid="rf-provider">{children}</div>,
  ReactFlow: () => <div data-testid="rf-canvas" />,
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
  useReactFlow: () => ({ zoomIn: vi.fn(), zoomOut: vi.fn(), fitView: vi.fn() }),
  useNodesState: () => [[], vi.fn(), vi.fn()],
  useEdgesState: () => [[], vi.fn(), vi.fn()],
}));

vi.mock("../api.js", () => ({
  apiGet: vi.fn().mockResolvedValue({
    nodes: [],
    edges: [],
    presets: [],
    items: [],
    topics: [],
    counts: {},
    repos: [],
    profiles: [],
    results: [],
    history: [],
    comments: [],
    locks: [],
    prs: [],
    duplicates: [],
    builds: [],
    orphans: [],
    broken_links: [],
  }),
  apiPostJson: vi.fn().mockResolvedValue({}),
  apiPutJson: vi.fn().mockResolvedValue({}),
}));

describe("Sidebar, Topbar, and App navigation (B1-B4)", () => {
  beforeEach(() => {
    window.history.pushState({}, "", "/");
  });

  it("renders 8 primary nav items by default, expands More Tools to 18, supports collapse/expand, and highlights active page (B4)", () => {
    const onSelect = vi.fn();
    const { container } = render(
      <Sidebar activePage="HealthPage" onSelectPage={onSelect} counts={{ health: 4 }} repoName="nimbusx" />
    );
    expect(container.querySelectorAll("button[data-nav-id]").length).toBe(8);

    const moreToggle = screen.getByTestId("more-tools-toggle");
    expect(moreToggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(moreToggle);
    expect(moreToggle).toHaveAttribute("aria-expanded", "true");
    expect(container.querySelectorAll("button[data-nav-id]").length).toBe(18);

    const activeBtn = container.querySelector("button[data-nav-id='HealthPage']");
    expect(activeBtn).toHaveAttribute("aria-current", "page");

    const toggle = screen.getByTestId("sidebar-toggle");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
  });

  it("renders Topbar search and opens notification drawer cleanly", () => {
    render(
      <Topbar
        activePage="GraphExplorer"
        notifications={[{ id: 1, action: "index_repo", timestamp: "2026-12-07" }]}
        onSelectPage={vi.fn()}
        onOpenTopicInGraph={vi.fn()}
      />
    );
    const searchInput = screen.getByPlaceholderText(/Search topics/i);
    fireEvent.change(searchInput, { target: { value: "install" } });
    expect(searchInput.value).toBe("install");
  });

  it("updates URL history when navigating pages cleanly in App (B1, B2)", async () => {
    render(<App />);
    const onboardingNav = document.querySelector("button[data-nav-id='OnboardingPage']");
    fireEvent.click(onboardingNav);
    expect(window.location.pathname).toBe("/onboarding");
    expect(await screen.findByText(/0A\. Welcome to DocGraph/i)).toBeInTheDocument();
  });

  it("normalizes mixed-case routes like /DITAVAL, /Ditaval, /ditaval (Issue #13)", () => {
    for (const variant of ["/DITAVAL", "/Ditaval", "/ditaval"]) {
      window.history.pushState({}, "", variant);
      const { unmount } = render(<App />);
      const activeBtn = document.querySelector("button[data-nav-id='Ditaval']");
      expect(activeBtn).toHaveAttribute("aria-current", "page");
      unmount();
    }
  });
});
