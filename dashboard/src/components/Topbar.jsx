import React, { useState } from "react";
import { apiGet } from "../api.js";
import { isOfflineProvider } from "../api/docgraphClient.ts";
import { useDocGraph } from "../store/DocGraphContext.jsx";

export default function Topbar({
  notifications = [],
  onSelectPage,
  onOpenTopicInGraph,
  onOpenTopicInWorkbench,
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);

  const { theme, toggleTheme, llmStatus, openCopilot, repoMeta } = useDocGraph();
  const isOffline = isOfflineProvider(llmStatus.provider);

  const handleSearch = async (val) => {
    setQuery(val);
    if (!val.trim()) {
      setResults([]);
      setSearchOpen(false);
      return;
    }
    try {
      const res = await apiGet("/graph", { q: val, limit: 8 });
      setResults(res.nodes || []);
      setSearchOpen(true);
    } catch {
      setResults([]);
    }
  };

  return (
    <header className="h-12 bg-surface border-b border-outline px-4 flex items-center justify-between gap-3 shrink-0">
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={() => onSelectPage && onSelectPage("WorkbenchPage")}
          className="flex items-center gap-2 shrink-0 text-left"
        >
          <span className="w-6 h-6 rounded bg-primary flex items-center justify-center text-white text-xs font-bold">
            DG
          </span>
          <span className="text-sm font-semibold text-on-surface tracking-tight">DocGraph</span>
          <span className="text-xs text-on-surface-subtle hidden sm:inline">
            Documentation.AI
          </span>
        </button>
        <button
          type="button"
          onClick={() => onSelectPage && onSelectPage("SettingsPage", { tab: "Connect" })}
          title="Click to connect or switch repository"
          className="hidden md:inline-flex items-center px-2 py-0.5 rounded-full border border-outline bg-surface-container hover:bg-surface-container-high text-[11px] font-mono text-on-surface-muted transition-colors"
        >
          {repoMeta?.connected
            ? `${repoMeta.name} • ${repoMeta.topics} topics • ${repoMeta.maps} maps`
            : "No repository connected"}
        </button>
      </div>

      <div className="flex items-center gap-2">
        <div className="relative w-52 hidden lg:block">
          <input
            type="text"
            aria-label="Search topics"
            value={query}
            onChange={(e) => handleSearch(e.target.value)}
            onFocus={() => results.length > 0 && setSearchOpen(true)}
            onBlur={() => setTimeout(() => setSearchOpen(false), 180)}
            placeholder="Search topics..."
            className="dg-input font-mono h-8"
          />
          {searchOpen && results.length > 0 && (
            <div className="absolute left-0 right-0 mt-1 bg-surface border border-outline rounded-md shadow-xl z-50 max-h-64 overflow-y-auto">
              {results.map((node) => (
                <button
                  key={node.node_key}
                  type="button"
                  onMouseDown={() => {
                    if (onOpenTopicInWorkbench) onOpenTopicInWorkbench(node);
                    else if (onOpenTopicInGraph) onOpenTopicInGraph(node);
                    setSearchOpen(false);
                  }}
                  className="w-full text-left px-3 py-2 text-xs hover:bg-surface-container-high border-b border-outline last:border-b-0"
                >
                  <div className="font-medium text-on-surface truncate">
                    {node.title || node.id || node.file_path}
                  </div>
                  <div className="text-[11px] font-mono text-on-surface-subtle truncate">
                    {node.file_path}
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        <span
          data-testid="llm-status-pill"
          className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-outline bg-surface-container text-[11px] font-mono text-on-surface-muted"
        >
          <span
            className={`w-2 h-2 rounded-full ${
              isOffline ? "bg-status-archived" : "bg-status-active"
            }`}
          />
          {isOffline ? "Rule-based Offline" : `${llmStatus.provider}: ${llmStatus.model}`}
        </span>

        <button
          type="button"
          onClick={toggleTheme}
          aria-label="Toggle theme"
          className="dg-btn h-8 px-2 text-xs"
          title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
        >
          <span className="material-symbols-outlined text-[15px]">
            {theme === "dark" ? "light_mode" : "dark_mode"}
          </span>
        </button>

        <div className="relative">
          <button
            type="button"
            onClick={() => setNotifOpen((v) => !v)}
            aria-label="Notifications"
            className="dg-btn h-8 px-2"
          >
            <span className="material-symbols-outlined text-[15px]">notifications</span>
            {notifications.length > 0 && (
              <span className="text-[10px] font-mono text-primary">{notifications.length}</span>
            )}
          </button>
          {notifOpen && (
            <div className="absolute right-0 mt-1 w-72 bg-surface border border-outline rounded-md shadow-xl z-50 p-2">
              <div className="flex items-center justify-between px-2 py-1 border-b border-outline mb-1">
                <span className="text-xs font-semibold">Recent Activity</span>
                <button
                  type="button"
                  onClick={() => {
                    setNotifOpen(false);
                    onSelectPage && onSelectPage("InsightsPage");
                  }}
                  className="text-[11px] text-primary hover:underline"
                >
                  View all
                </button>
              </div>
              {notifications.length === 0 ? (
                <div className="px-2 py-3 text-xs text-on-surface-subtle">No recent events.</div>
              ) : (
                notifications.slice(0, 5).map((n, i) => (
                  <div
                    key={n.id || i}
                    className="px-2 py-1.5 text-xs border-b border-outline last:border-b-0"
                  >
                    <div className="font-medium text-on-surface">{n.action}</div>
                    <div className="text-[11px] text-on-surface-subtle truncate">
                      {n.ai_suggestion || n.change_id}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={openCopilot}
          className="dg-btn-primary h-8 px-2.5 text-xs"
        >
          Ask AI
          <kbd className="hidden md:inline text-[10px] opacity-80 font-mono ml-1">⌘I</kbd>
        </button>
      </div>
    </header>
  );
}
