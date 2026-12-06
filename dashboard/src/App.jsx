import React, { useState } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import GraphExplorer from "./pages/GraphExplorer.jsx";
import ChangesPage from "./pages/ChangesPage.jsx";
import PlacementPage from "./pages/PlacementPage.jsx";
import DuplicatesPage from "./pages/DuplicatesPage.jsx";
import RefactorPage from "./pages/RefactorPage.jsx";
import HealthPage from "./pages/HealthPage.jsx";
import TranslationPage from "./pages/TranslationPage.jsx";
import ActivityLogPage from "./pages/ActivityLogPage.jsx";
import BotPage from "./pages/BotPage.jsx";
import MultiRepoPage from "./pages/MultiRepoPage.jsx";
import SettingsPage from "./pages/SettingsPage.jsx";

const NAV_ITEMS = [
  { id: "GraphExplorer", label: "Graph Explorer" },
  { id: "ChangesPage", label: "Changes" },
  { id: "PlacementPage", label: "Placement" },
  { id: "DuplicatesPage", label: "Duplicates" },
  { id: "RefactorPage", label: "Refactor" },
  { id: "BotPage", label: "PR Bot" },
  { id: "MultiRepoPage", label: "Multi-Repo" },
  { id: "TranslationPage", label: "Translation" },
  { id: "HealthPage", label: "Health" },
  { id: "ActivityLogPage", label: "Activity Log" },
  { id: "SettingsPage", label: "Settings" },
];

export default function App() {
  const initialPr =
    typeof window !== "undefined"
      ? new URLSearchParams(window.location.search).get("pr") || ""
      : "";
  const [activePage, setActivePage] = useState(initialPr ? "BotPage" : "GraphExplorer");
  const [focusedTopicId, setFocusedTopicId] = useState("");
  const [mergeDraft, setMergeDraft] = useState(null);

  const handleOpenTopicInGraph = (topicPath) => {
    setFocusedTopicId(topicPath || "");
    setActivePage("GraphExplorer");
  };

  const handleSuggestMerge = (plan) => {
    setMergeDraft(plan || null);
    setActivePage("RefactorPage");
  };

  return (
    <ReactFlowProvider>
      <div className="app-shell">
        <header className="topbar">
          <div className="brand">
            <span>DocGraph</span>
            <span className="brand-badge">DITA Knowledge Graph</span>
          </div>
          <nav className="nav-tabs" aria-label="Main navigation">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`nav-tab ${activePage === item.id ? "active" : ""}`}
                onClick={() => setActivePage(item.id)}
              >
                {item.label}
              </button>
            ))}
          </nav>
        </header>

        <main className={`main-content ${activePage === "GraphExplorer" ? "full-bleed" : ""}`}>
          {activePage === "GraphExplorer" && <GraphExplorer initialTopicId={focusedTopicId} />}
          {activePage === "ChangesPage" && <ChangesPage onOpenTopic={handleOpenTopicInGraph} />}
          {activePage === "PlacementPage" && <PlacementPage />}
          {activePage === "DuplicatesPage" && (
            <DuplicatesPage
              onOpenTopic={handleOpenTopicInGraph}
              onSuggestMerge={handleSuggestMerge}
            />
          )}
          {activePage === "RefactorPage" && (
            <RefactorPage
              onOpenTopic={handleOpenTopicInGraph}
              initialMergePlan={mergeDraft}
            />
          )}
          {activePage === "BotPage" && <BotPage initialPrNumber={initialPr} />}
          {activePage === "MultiRepoPage" && <MultiRepoPage />}
          {activePage === "TranslationPage" && (
            <TranslationPage onOpenTopic={handleOpenTopicInGraph} />
          )}
          {activePage === "HealthPage" && (
            <HealthPage onOpenTopic={handleOpenTopicInGraph} onNavigate={setActivePage} />
          )}
          {activePage === "ActivityLogPage" && <ActivityLogPage />}
          {activePage === "SettingsPage" && <SettingsPage />}
        </main>
      </div>
    </ReactFlowProvider>
  );
}
