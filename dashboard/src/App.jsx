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

export default function App() {
  const [activePage, setActivePage] = useState("GraphExplorer");
  const [focusedTopicId, setFocusedTopicId] = useState("");
  const [placementTopicPath, setPlacementTopicPath] = useState("");
  const [initialMergePlan, setInitialMergePlan] = useState(null);
  const [sidebarCounts, setSidebarCounts] = useState({});
  const [notifications, setNotifications] = useState([]);
  const [repoName, setRepoName] = useState("docgraph");

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("pr")) {
      setActivePage("BotPage");
    } else if (params.get("page")) {
      setActivePage(params.get("page"));
    }

    apiGet("/health")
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
      <div className="flex h-screen w-screen overflow-hidden bg-surface-container text-on-surface">
        <Sidebar
          activePage={activePage}
          onSelectPage={setActivePage}
          counts={sidebarCounts}
          repoName={repoName}
        />

        <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
          <Topbar
            activePage={activePage}
            onSelectPage={setActivePage}
            onOpenTopic={handleOpenTopicInGraph}
            notifications={notifications}
            alertCount={sidebarCounts.health || 0}
          />

          <main className={`flex-1 min-h-0 ${isFullBleed ? "overflow-hidden" : "overflow-y-auto p-6"}`}>
            {activePage === "GraphExplorer" && (
              <GraphExplorer initialTopicId={focusedTopicId} onNavigate={setActivePage} />
            )}
            {activePage === "ChangesPage" && (
              <ChangesPage onOpenTopic={handleOpenTopicInGraph} onNavigate={setActivePage} />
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
                onNavigate={setActivePage}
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
            {activePage === "OnboardingPage" && <OnboardingPage onNavigate={setActivePage} />}
            {activePage === "SettingsPage" && <SettingsPage />}
          </main>
        </div>
      </div>
    </ReactFlowProvider>
  );
}
