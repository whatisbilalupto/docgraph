import React, { useEffect, useState } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import { apiGet } from "./api.js";
import Sidebar from "./components/Sidebar.jsx";
import Topbar from "./components/Topbar.jsx";
import GraphExplorer from "./pages/GraphExplorer.jsx";
import ChangesPage from "./pages/ChangesPage.jsx";
import PlacementPage from "./pages/PlacementPage.jsx";
import RefactorPage from "./pages/RefactorPage.jsx";
import HealthPage from "./pages/HealthPage.jsx";
import DuplicatesPage from "./pages/DuplicatesPage.jsx";
import TranslationPage from "./pages/TranslationPage.jsx";
import MultiRepoPage from "./pages/MultiRepoPage.jsx";
import BotPage from "./pages/BotPage.jsx";
import ActivityLogPage from "./pages/ActivityLogPage.jsx";
import OnboardingPage from "./pages/OnboardingPage.jsx";
import SettingsPage from "./pages/SettingsPage.jsx";
import Ditaval from "./pages/Ditaval.jsx";
import Diff from "./pages/Diff.jsx";
import AutofixPage from "./pages/AutofixPage.jsx";
import CollabPage from "./pages/CollabPage.jsx";
import TxnPage from "./pages/TxnPage.jsx";
import RagPage from "./pages/RagPage.jsx";
import { DocGraphProvider } from "./store/DocGraphContext.jsx";
import RightDrawer from "./components/RightDrawer.jsx";
import GuardrailsPage from "./pages/GuardrailsPage.jsx";
import ReviewPage from "./pages/ReviewPage.jsx";

const PAGE_ROUTES = {
  GraphExplorer: "/",
  ChangesPage: "/changes",
  PlacementPage: "/placement",
  RefactorPage: "/refactor",
  HealthPage: "/health",
  DuplicatesPage: "/duplicates",
  TranslationPage: "/translation",
  MultiRepoPage: "/federation",
  BotPage: "/bot",
  ActivityLogPage: "/activity",
  OnboardingPage: "/onboarding",
  SettingsPage: "/settings",
  Ditaval: "/ditaval",
  Diff: "/diff",
  AutofixPage: "/autofix",
  CollabPage: "/collab",
  TxnPage: "/txn",
  RagPage: "/rag",
  ReviewPage: "/review",
  GuardrailsPage: "/guardrails",
};

const ROUTE_TO_PAGE = Object.fromEntries(
  Object.entries(PAGE_ROUTES).map(([pageId, route]) => [route.toLowerCase(), pageId])
);

function resolveInitialPage() {
  const path = window.location.pathname.replace(/\/+$/, "").toLowerCase() || "/";
  if (ROUTE_TO_PAGE[path]) return ROUTE_TO_PAGE[path];
  const params = new URLSearchParams(window.location.search);
  if (params.get("pr")) return "BotPage";
  if (params.get("page")) return params.get("page");
  return "GraphExplorer";
}

export default function App() {
  const [activePage, setActivePage] = useState(resolveInitialPage);
  const [focusedTopicId, setFocusedTopicId] = useState("");
  const [placementTopicPath, setPlacementTopicPath] = useState("");
  const [initialMergePlan, setInitialMergePlan] = useState(null);
  const [sidebarCounts, setSidebarCounts] = useState({});
  const [notifications, setNotifications] = useState([]);
  const [repoName, setRepoName] = useState("docgraph");

  useEffect(() => {
    const onPopState = () => {
      setActivePage(resolveInitialPage());
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const handleSelectPage = (pageId) => {
    setActivePage(pageId);
    const nextPath = PAGE_ROUTES[pageId] || "/";
    if (window.location.pathname !== nextPath) {
      window.history.pushState({}, "", nextPath);
    }
  };

  useEffect(() => {
    apiGet("/health", { include_duplicates: false })
      .then((h) => {
        const c = h?.counts || {};
        const healthAlerts =
          Number(c.orphans || 0) + Number(c.broken_links || 0);
        setSidebarCounts((prev) => ({ ...prev, health: healthAlerts }));
      })
      .catch(() => {});

    apiGet("/changes/presets")
      .then((res) => {
        const n = (res.presets || []).length;
        setSidebarCounts((prev) => ({ ...prev, changes: n }));
      })
      .catch(() => {});

    apiGet("/activity", { limit: 10 })
      .then((res) => {
        setNotifications(res.items || res.activity || []);
      })
      .catch(() => {});

    apiGet("/onboarding/status")
      .then((res) => {
        if (res.repo_path) {
          const parts = String(res.repo_path).replace(/\\/g, "/").split("/");
          setRepoName(parts[parts.length - 1] || "docgraph");
        }
      })
      .catch(() => {});
  }, []);

  const handleOpenTopicInGraph = (topicPath) => {
    setFocusedTopicId(topicPath || "");
    setActivePage("GraphExplorer");
  };

  const handleSuggestPlacement = (topicPath) => {
    setPlacementTopicPath(topicPath || "");
    setActivePage("PlacementPage");
  };

  const handlePrepareMerge = (plan) => {
    setInitialMergePlan(plan || null);
    setActivePage("RefactorPage");
  };

  const isFullBleed = activePage === "GraphExplorer";

  return (
    <ReactFlowProvider>
      <DocGraphProvider onNavigatePage={handleSelectPage}>
        <div className="flex flex-col h-screen w-screen overflow-hidden bg-surface-container text-on-surface">
          <Topbar
            activePage={activePage}
            onSelectPage={handleSelectPage}
            onOpenTopicInGraph={handleOpenTopicInGraph}
            notifications={notifications}
          />
          <div className="flex-1 min-h-0 flex overflow-hidden">
            <Sidebar
              activePage={activePage}
              onSelectPage={handleSelectPage}
              counts={sidebarCounts}
              repoName={repoName}
            />
            <main className={`flex-1 min-h-0 ${isFullBleed ? "overflow-hidden p-3" : "overflow-y-auto p-6"}`}>
            {activePage === "GraphExplorer" && (
              <GraphExplorer initialTopicId={focusedTopicId} onNavigate={handleSelectPage} />
            )}
            {activePage === "ChangesPage" && (
              <ChangesPage onOpenTopic={handleOpenTopicInGraph} onNavigate={handleSelectPage} />
            )}
            {activePage === "PlacementPage" && (
              <PlacementPage initialTopicPath={placementTopicPath} />
            )}
            {activePage === "RefactorPage" && (
              <RefactorPage
                initialMergePlan={initialMergePlan}
                onOpenTopic={handleOpenTopicInGraph}
              />
            )}
            {activePage === "HealthPage" && (
              <HealthPage
                onOpenTopic={handleOpenTopicInGraph}
                onNavigate={handleSelectPage}
                onSuggestPlacement={handleSuggestPlacement}
                onPrepareMerge={handlePrepareMerge}
              />
            )}
            {activePage === "DuplicatesPage" && (
              <DuplicatesPage
                onOpenTopic={handleOpenTopicInGraph}
                onPrepareMerge={handlePrepareMerge}
              />
            )}
            {activePage === "TranslationPage" && (
              <TranslationPage onOpenTopic={handleOpenTopicInGraph} />
            )}
            {activePage === "MultiRepoPage" && <MultiRepoPage />}
            {activePage === "BotPage" && <BotPage />}
            {activePage === "ActivityLogPage" && <ActivityLogPage />}
            {activePage === "Ditaval" && <Ditaval />}
            {activePage === "Diff" && <Diff />}
            {activePage === "AutofixPage" && <AutofixPage />}
            {activePage === "CollabPage" && <CollabPage />}
            {activePage === "TxnPage" && <TxnPage />}
            {activePage === "RagPage" && <RagPage />}
            {activePage === "ReviewPage" && <ReviewPage />}
            {activePage === "GuardrailsPage" && <GuardrailsPage />}
            {activePage === "OnboardingPage" && <OnboardingPage onNavigate={handleSelectPage} />}
            {activePage === "SettingsPage" && <SettingsPage />}
            </main>
            <RightDrawer
              onNavigatePage={handleSelectPage}
              onDrillNode={(nk) => handleOpenTopicInGraph({ node_key: nk })}
            />
          </div>
        </div>
      </DocGraphProvider>
    </ReactFlowProvider>
  );
}
