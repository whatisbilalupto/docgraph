import React, { useEffect, useState } from "react";
import { apiGet } from "../api.js";

const PAGE_META = {
  GraphExplorer: { title: "Graph Explorer", subtitle: "Interactive DITA dependency topology" },
  ChangesPage: { title: "Changes & Impact", subtitle: "Blast radius, classification & RBAC approvals" },
  PlacementPage: { title: "Placement", subtitle: "Suggest compatible DITA maps for new topics" },
  RefactorPage: { title: "Refactor (Split / Merge)", subtitle: "AST-aware topic split & canonical merge" },
  HealthPage: { title: "Health", subtitle: "Orphans, broken links, DITA-OT builds & duplicates" },
  DuplicatesPage: { title: "Semantic Duplicates", subtitle: "Vector cosine vs. lexical similarity" },
  TranslationPage: { title: "Translation Impact", subtitle: "Element-level XLIFF invalidation tracking" },
  MultiRepoPage: { title: "Federation", subtitle: "Cross-repository graph & ordered PR batching" },
  BotPage: { title: "PR Bot", subtitle: "Automated GitHub / GitLab webhook checks" },
  ActivityLogPage: { title: "Activity Log", subtitle: "Audited changes, approvals & operations" },
  Ditaval: { title: "DITAVAL & Taxonomy", subtitle: "Per-deliverable filtering and subjectScheme validation" },
  Diff: { title: "Visual Diff", subtitle: "HTML5 PNG baseline comparison and diff approvals" },
  AutofixPage: { title: "Auto-Fix Governance", subtitle: "Confidence-gated link repair & lxml normalization" },
  CollabPage: { title: "Collaboration & Review", subtitle: "Anchored comments, presence & 15m edit locks" },
  TxnPage: { title: "Atomic TXN & Snapshots", subtitle: "All-or-nothing ingest & graph snapshots" },
  RagPage: { title: "GraphRAG Retrieval", subtitle: "SQLite FTS5 + 1-hop graph extractive Q&A" },
  ReviewPage: { title: "Smart Review", subtitle: "Readability, staleness, difflib duplicates & fixes" },
  OnboardingPage: { title: "Connect Repo", subtitle: "Repository connection & indexing setup" },
  SettingsPage: { title: "Settings", subtitle: "LLM, Embeddings, RBAC, PR Bot & DITA-OT" },
};

export default function Topbar({
  activePage,
  onSelectPage,
  onOpenTopic,
  notifications = [],
  alertCount = 0,
}) {
  const meta = PAGE_META[activePage] || { title: activePage, subtitle: "" };
  const [searchText, setSearchText] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [topics, setTopics] = useState([]);
  const [loadingTopics, setLoadingTopics] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);

  useEffect(() => {
    const onKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(true);
      } else if (e.key === "Escape") {
        setSearchOpen(false);
        setNotifOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    if (!searchOpen || topics.length > 0) return;
    setLoadingTopics(true);
    apiGet("/topics", { limit: 200, offset: 0 })
      .then((res) => setTopics(res.topics || []))
      .catch(() => {})
      .finally(() => setLoadingTopics(false));
  }, [searchOpen, topics.length]);

  const filteredTopics = searchText.trim()
    ? topics
        .filter((t) => {
          const q = searchText.toLowerCase();
          return (
            String(t.id || "").toLowerCase().includes(q) ||
            String(t.title || "").toLowerCase().includes(q) ||
            String(t.file_path || "").toLowerCase().includes(q)
          );
        })
        .slice(0, 12)
    : topics.slice(0, 8);

  return (
    <header className="h-16 shrink-0 bg-surface border-b border-outline px-6 flex items-center justify-between gap-4 relative z-20">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <h1 className="text-sm font-semibold text-on-surface truncate">{meta.title}</h1>
          <span className="hidden sm:inline-block text-xs text-on-surface-subtle">
            · {meta.subtitle}
          </span>
        </div>
      </div>

      <div className="flex items-center gap-3">
        {/* Global Command Search (⌘K) */}
        <label className="relative flex items-center w-64 sm:w-80 cursor-pointer">
          <span
            className="material-symbols-outlined text-[16px] text-on-surface-subtle absolute left-2.5 pointer-events-none"
            aria-hidden="true"
          >
            search
          </span>
          <input
            type="search"
            value={searchText}
            onFocus={() => setSearchOpen(true)}
            onChange={(e) => {
              setSearchText(e.target.value);
              setSearchOpen(true);
            }}
            placeholder="Search topics, commands, IDs..."
            className="w-full pl-8 pr-12 py-1.5 rounded border border-outline bg-surface-container text-on-surface placeholder:text-on-surface-subtle font-mono text-xs focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
          />
          <kbd className="absolute right-2 px-1.5 py-0.5 rounded-sm bg-surface-container-high border border-outline text-on-surface-muted font-mono text-[10px]">
            ⌘K
          </kbd>
        </label>

        {/* Notifications Bell */}
        <div className="relative">
          <button
            type="button"
            aria-label="Notifications"
            onClick={() => setNotifOpen((v) => !v)}
            className="relative inline-flex items-center justify-center w-9 h-9 rounded border border-outline bg-surface hover:bg-surface-container-high text-on-surface-muted transition-colors"
          >
            <span className="material-symbols-outlined text-[18px]">notifications</span>
            {alertCount > 0 && (
              <span className="absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full bg-status-deprecated text-white text-[10px] font-mono font-semibold flex items-center justify-center tabular-nums">
                {alertCount}
              </span>
            )}
          </button>

          {notifOpen && (
            <div className="absolute right-0 mt-2 w-80 bg-surface border border-outline rounded-md shadow-lg p-3 z-50">
              <div className="flex items-center justify-between pb-2 border-b border-outline">
                <span className="text-xs font-semibold text-on-surface">Recent Activity & Alerts</span>
                <button
                  type="button"
                  onClick={() => {
                    setNotifOpen(false);
                    onSelectPage("ActivityLogPage");
                  }}
                  className="text-[11px] font-medium text-primary hover:underline"
                >
                  Open Log
                </button>
              </div>
              <div className="mt-2 max-h-64 overflow-y-auto divide-y divide-outline">
                {notifications.length === 0 ? (
                  <div className="py-4 text-center text-xs text-on-surface-subtle">
                    No recent notifications.
                  </div>
                ) : (
                  notifications.slice(0, 6).map((n, idx) => (
                    <div key={n.id || idx} className="py-2 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-medium text-on-surface">
                          {n.action || n.title}
                        </span>
                        <span className="text-[10px] text-on-surface-subtle font-mono">
                          {n.actor || "system"}
                        </span>
                      </div>
                      <div className="text-[11px] text-on-surface-muted truncate mt-0.5">
                        {n.ai_suggestion || n.change_id || n.detail || ""}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Quick Search Palette Dropdown */}
      {searchOpen && (
        <div
          className="fixed inset-0 bg-slate-900/30 z-50 flex items-start justify-center pt-20 px-4"
          onClick={() => setSearchOpen(false)}
        >
          <div
            className="w-full max-w-xl bg-surface border border-outline rounded-md shadow-xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="p-3 border-b border-outline flex items-center gap-2">
              <span className="material-symbols-outlined text-[18px] text-on-surface-subtle">
                search
              </span>
              <input
                type="text"
                autoFocus
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="Jump to topic by topic_id, title, or file path..."
                className="flex-1 bg-transparent text-xs font-mono text-on-surface focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setSearchOpen(false)}
                className="text-[11px] text-on-surface-subtle hover:text-on-surface px-1.5 py-0.5 border border-outline rounded-sm"
              >
                ESC
              </button>
            </div>
            <div className="max-h-72 overflow-y-auto divide-y divide-outline">
              {loadingTopics ? (
                <div className="p-4 text-xs text-on-surface-subtle">Loading indexed topics...</div>
              ) : filteredTopics.length === 0 ? (
                <div className="p-4 text-xs text-on-surface-subtle">No matching topics found.</div>
              ) : (
                filteredTopics.map((t) => (
                  <button
                    key={t.node_key || t.key || t.file_path}
                    type="button"
                    onClick={() => {
                      setSearchOpen(false);
                      onOpenTopic(t.id || t.file_path);
                    }}
                    className="w-full px-3 py-2 text-left hover:bg-surface-container flex items-center justify-between gap-3"
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-medium text-on-surface truncate">
                        {t.title || t.id}
                      </div>
                      <div className="text-[11px] font-mono text-on-surface-subtle truncate">
                        {t.file_path}
                      </div>
                    </div>
                    <span className="px-1.5 py-0.5 rounded-sm bg-surface-container-high border border-outline font-mono text-[10px] text-on-surface-muted shrink-0">
                      {t.version || "3.0"}
                    </span>
                  </button>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </header>
  );
}
