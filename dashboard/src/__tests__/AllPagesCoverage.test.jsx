import { describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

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

vi.mock("../api.js", () => ({
  apiGet: vi.fn().mockResolvedValue({
    nodes: [],
    edges: [],
    presets: [],
    items: [],
    activity: [],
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
    unused_keys: [],
    stale_topics: [],
    suggestions: [],
    topics_readability: [],
  }),
  apiPostJson: vi.fn().mockResolvedValue({}),
  apiPutJson: vi.fn().mockResolvedValue({}),
  docgraphClient: {
    getGuardrails: vi.fn().mockResolvedValue({ rules: [], audit: { topics_scanned: 0, block_count: 0, warn_count: 0, pr_gate_status: "passed" }, provider: "ollama" }),
    saveAndReAuditGuardrails: vi.fn().mockResolvedValue({ saved: true, rules: [], audit: { topics_scanned: 0, block_count: 0, warn_count: 0, pr_gate_status: "passed" }, pr_gate_status: "passed" }),
    extractRulesFromDoc: vi.fn().mockResolvedValue({ rules: [] }),
  },
}));

import ActivityLogPage from "../pages/ActivityLogPage.jsx";
import AutofixPage from "../pages/AutofixPage.jsx";
import BotPage from "../pages/BotPage.jsx";
import ChangesPage from "../pages/ChangesPage.jsx";
import CollabPage from "../pages/CollabPage.jsx";
import Diff from "../pages/Diff.jsx";
import Ditaval from "../pages/Ditaval.jsx";
import DuplicatesPage from "../pages/DuplicatesPage.jsx";
import GraphExplorer from "../pages/GraphExplorer.jsx";
import HealthPage from "../pages/HealthPage.jsx";
import MultiRepoPage from "../pages/MultiRepoPage.jsx";
import OnboardingPage from "../pages/OnboardingPage.jsx";
import PlacementPage from "../pages/PlacementPage.jsx";
import RagPage from "../pages/RagPage.jsx";
import RefactorPage from "../pages/RefactorPage.jsx";
import ReviewPage from "../pages/ReviewPage.jsx";
import SettingsPage from "../pages/SettingsPage.jsx";
import TranslationPage from "../pages/TranslationPage.jsx";
import TxnPage from "../pages/TxnPage.jsx";
import TopicContentModal from "../components/TopicContentModal.jsx";

describe("All 19 Dashboard Pages + Modal Component Coverage", () => {
  const pageCases = [
    ["GraphExplorer", <GraphExplorer key="ge" focusedTopicId="" />],
    ["ChangesPage", <ChangesPage key="ch" />],
    ["PlacementPage", <PlacementPage key="pl" initialTopicPath="" />],
    ["RefactorPage", <RefactorPage key="rf" initialMergePlan={null} />],
    ["HealthPage", <HealthPage key="hl" onOpenTopic={vi.fn()} onSuggestPlacement={vi.fn()} />],
    ["DuplicatesPage", <DuplicatesPage key="dp" onOpenTopic={vi.fn()} onPrepareMerge={vi.fn()} />],
    ["TranslationPage", <TranslationPage key="tr" />],
    ["MultiRepoPage", <MultiRepoPage key="mr" />],
    ["BotPage", <BotPage key="bt" />],
    ["ActivityLogPage", <ActivityLogPage key="al" />],
    ["OnboardingPage", <OnboardingPage key="ob" onNavigate={vi.fn()} />],
    ["SettingsPage", <SettingsPage key="st" />],
    ["Ditaval", <Ditaval key="dv" />],
    ["Diff", <Diff key="df" />],
    ["AutofixPage", <AutofixPage key="af" />],
    ["CollabPage", <CollabPage key="co" />],
    ["TxnPage", <TxnPage key="tx" />],
    ["RagPage", <RagPage key="rg" />],
    ["ReviewPage", <ReviewPage key="rv" />],
  ];

  it.each(pageCases)("renders %s cleanly without throwing", (_name, element) => {
    const { container } = render(element);
    expect(container.firstChild).not.toBeNull();
  });

  it("renders TopicContentModal cleanly when open", () => {
    render(<TopicContentModal isOpen filePath="topic.dita" onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(screen.getByText(/topic\.dita/i)).toBeInTheDocument();
  });

  it("validates empty query on RagPage Search Graph (D3, G1)", async () => {
    render(<RagPage />);
    fireEvent.click(screen.getByRole("button", { name: /Search Graph/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Enter a search query first/i);
  });
});
