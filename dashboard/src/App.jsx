import React, { useEffect, useState } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import { apiGet } from "./api.js";
import RightDrawer from "./components/RightDrawer.jsx";
import Sidebar from "./components/Sidebar.jsx";
import Topbar from "./components/Topbar.jsx";
import { DocGraphProvider } from "./store/DocGraphContext.jsx";
import AutomationsPage from "./pages/AutomationsPage.jsx";
import GraphPage from "./pages/GraphPage.jsx";
import GuardrailsPage from "./pages/GuardrailsPage.jsx";
import InsightsPage from "./pages/InsightsPage.jsx";
import PlaygroundPage from "./pages/PlaygroundPage.jsx";
import SettingsPage from "./pages/SettingsPage.jsx";
import WorkbenchPage from "./pages/WorkbenchPage.jsx";

const PAGE_ROUTES = {
  WorkbenchPage: "/",
  GraphPage: "/graph",
  AutomationsPage: "/automations",
  PlaygroundPage: "/playground",
  InsightsPage: "/insights",
  GuardrailsPage: "/guardrails",
  SettingsPage: "/settings",
};

const ROUTE_TO_PAGE = {
  "/": { page: "WorkbenchPage" },
  "/workbench": { page: "WorkbenchPage" },
  "/graph": { page: "GraphPage" },
  "/automations": { page: "AutomationsPage" },
  "/playground": { page: "PlaygroundPage" },
  "/insights": { page: "InsightsPage" },
  "/guardrails": { page: "GuardrailsPage" },
  "/settings": { page: "SettingsPage", settingsTab: "LLM" },
  "/onboarding": { page: "SettingsPage", settingsTab: "Connect" },
  // Graceful legacy route aliases (zero 404s)
  "/changes": { page: "AutomationsPage" },
  "/bot": { page: "AutomationsPage" },
  "/autofix": { page: "AutomationsPage" },
  "/refactor": { page: "AutomationsPage" },
  "/txn": { page: "AutomationsPage" },
  "/review": { page: "AutomationsPage" },
  "/health": { page: "InsightsPage" },
  "/activity": { page: "InsightsPage" },
  "/duplicates": { page: "InsightsPage" },
  "/rag": { page: "InsightsPage" },
  "/translation": { page: "InsightsPage" },
  "/diff": { page: "InsightsPage" },
  "/placement": { page: "GraphPage" },
  "/federation": { page: "GraphPage" },
  "/ditaval": { page: "GraphPage" },
  "/collab": { page: "GraphPage" },
};

const LEGACY_PAGE_PARAM_MAP = {
  GraphExplorer: "GraphPage",
  ChangesPage: "AutomationsPage",
  BotPage: "AutomationsPage",
  AutofixPage: "AutomationsPage",
  RefactorPage: "AutomationsPage",
  TxnPage: "AutomationsPage",
  ReviewPage: "AutomationsPage",
  HealthPage: "InsightsPage",
  ActivityLogPage: "InsightsPage",
  DuplicatesPage: "InsightsPage",
  RagPage: "InsightsPage",
  TranslationPage: "InsightsPage",
  Diff: "InsightsPage",
  PlacementPage: "GraphPage",
  MultiRepoPage: "GraphPage",
  Ditaval: "GraphPage",
  CollabPage: "GraphPage",
  OnboardingPage: "SettingsPage",
};

function resolveInitialRoute() {
  const path = window.location.pathname.replace(/\/+$/, "").toLowerCase() || "/";
  if (ROUTE_TO_PAGE[path]) return ROUTE_TO_PAGE[path];
  const params = new URLSearchParams(window.location.search);
  if (params.get("pr")) return { page: "AutomationsPage" };
  const qPage = params.get("page");
  if (qPage) {
    if (PAGE_ROUTES[qPage]) return { page: qPage };
    if (LEGACY_PAGE_PARAM_MAP[qPage]) {
      return {
        page: LEGACY_PAGE_PARAM_MAP[qPage],
        settingsTab: qPage === "OnboardingPage" ? "Connect" : "LLM",
      };
    }
  }
  return { page: "WorkbenchPage" };
}

export default function App() {
  const initial = resolveInitialRoute();
  const [activePage, setActivePage] = useState(initial.page);
  const [settingsTab, setSettingsTab] = useState(initial.settingsTab || "LLM");
  const [workbenchTopic, setWorkbenchTopic] = useState(null);
  const [focusedTopicId, setFocusedTopicId] = useState("");
  const [sidebarCounts, setSidebarCounts] = useState({});
  const [notifications, setNotifications] = useState([]);
  const [repoName, setRepoName] = useState("docgraph");

  useEffect(() => {
    const onPopState = () => {
      const next = resolveInitialRoute();
      setActivePage(next.page);
      if (next.settingsTab) setSettingsTab(next.settingsTab);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const handleSelectPage = (pageId, opts = {}) => {
    const resolved = PAGE_ROUTES[pageId]
      ? pageId
      : LEGACY_PAGE_PARAM_MAP[pageId] || "WorkbenchPage";
    if (pageId === "OnboardingPage" || opts.tab === "Connect") {
      setSettingsTab("Connect");
    } else if (opts.tab) {
      setSettingsTab(opts.tab);
    } else if (resolved === "SettingsPage" && !opts.preserveTab) {
      setSettingsTab("LLM");
    }
    setActivePage(resolved);
    const nextPath =
      pageId === "OnboardingPage" || opts.tab === "Connect"
        ? "/onboarding"
        : PAGE_ROUTES[resolved] || "/";
    if (window.location.pathname !== nextPath) {
      window.history.pushState({}, "", nextPath);
    }
  };

  useEffect(() => {
    apiGet("/activity", { limit: 10 })
      .then((res) => {
        setNotifications(res.items || res.activity || []);
      })
      .catch(() => {});

    apiGet("/onboarding/status")
      .then((res) => {
        if (res.repo_path) {
          const parts = String(res.repo_path).replace(/\\/g, "/").split("/").filter(Boolean);
          setRepoName(parts[parts.length - 1] || "docgraph");
        }
      })
      .catch(() => {});
  }, []);

  const handleOpenTopicInGraph = (topicOrKey) => {
    setFocusedTopicId(topicOrKey || "");
    handleSelectPage("GraphPage");
  };

  const handleOpenTopicInWorkbench = (topic) => {
    setWorkbenchTopic(topic || null);
    handleSelectPage("WorkbenchPage");
  };

  const isFullBleed = activePage === "GraphPage" || activePage === "WorkbenchPage";

  return (
    <ReactFlowProvider>
      <DocGraphProvider onNavigatePage={handleSelectPage}>
        <div className="flex flex-col h-screen w-screen overflow-hidden bg-surface-container text-on-surface">
          <Topbar
            activePage={activePage}
            onSelectPage={handleSelectPage}
            onOpenTopicInGraph={handleOpenTopicInGraph}
            onOpenTopicInWorkbench={handleOpenTopicInWorkbench}
            notifications={notifications}
          />
          <div className="flex-1 min-h-0 flex overflow-hidden">
            <Sidebar
              activePage={activePage}
              onSelectPage={handleSelectPage}
              counts={sidebarCounts}
              repoName={repoName}
            />
            <main
              className={`flex-1 min-h-0 ${
                isFullBleed ? "overflow-hidden p-3" : "overflow-y-auto p-6"
              }`}
            >
              {activePage === "WorkbenchPage" && (
                <WorkbenchPage
                  initialTopic={workbenchTopic}
                  onOpenInGraph={handleOpenTopicInGraph}
                />
              )}
              {activePage === "GraphPage" && (
                <GraphPage initialTopicId={focusedTopicId} onNavigate={handleSelectPage} />
              )}
              {activePage === "AutomationsPage" && (
                <AutomationsPage
                  onOpenPendingCount={(count) =>
                    setSidebarCounts((prev) => ({ ...prev, automations: count }))
                  }
                />
              )}
              {activePage === "PlaygroundPage" && <PlaygroundPage />}
              {activePage === "InsightsPage" && <InsightsPage />}
              {activePage === "GuardrailsPage" && <GuardrailsPage />}
              {activePage === "SettingsPage" && <SettingsPage initialTab={settingsTab} />}
            </main>
            <RightDrawer
              onNavigatePage={handleSelectPage}
              onDrillNode={(nk) => handleOpenTopicInGraph({ node_key: nk })}
              onOpenTopicInWorkbench={handleOpenTopicInWorkbench}
            />
          </div>
        </div>
      </DocGraphProvider>
    </ReactFlowProvider>
  );
}
