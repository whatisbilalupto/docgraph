import React, { useEffect, useState } from "react";

const NAV_GROUPS = [
  {
    title: "Explore",
    items: [
      { id: "GraphExplorer", label: "Graph Explorer", icon: "hub" },
      { id: "HealthPage", label: "Health", icon: "monitor_heart", badgeKey: "health" },
    ],
  },
  {
    title: "Change & Ship",
    items: [
      { id: "ChangesPage", label: "Changes", icon: "call_split", badgeKey: "changes" },
      { id: "PlacementPage", label: "Placement", icon: "add_box" },
      { id: "GuardrailsPage", label: "Guardrails", icon: "policy" },
    ],
  },
  {
    title: "Audit & Setup",
    items: [
      { id: "ActivityLogPage", label: "Activity Log", icon: "history" },
      { id: "OnboardingPage", label: "Connect Repo", icon: "folder_open" },
      { id: "SettingsPage", label: "Settings", icon: "settings" },
    ],
  },
  {
    title: "More Tools",
    collapsible: true,
    items: [
      { id: "RefactorPage", label: "Refactor", icon: "alt_route" },
      { id: "TranslationPage", label: "Translation", icon: "translate" },
      { id: "MultiRepoPage", label: "Multi-Repo Links", icon: "workspaces" },
      { id: "BotPage", label: "PR Bot", icon: "smart_toy" },
      { id: "Ditaval", label: "DITAVAL", icon: "filter_alt" },
      { id: "Diff", label: "Visual Diff", icon: "compare" },
      { id: "CollabPage", label: "Collaboration", icon: "forum" },
      { id: "TxnPage", label: "Snapshots & Rollback", icon: "database" },
      { id: "RagPage", label: "GraphRAG", icon: "psychology" },
      { id: "ReviewPage", label: "Smart Review", icon: "fact_check" },
    ],
  },
];

const MORE_TOOLS_IDS = new Set(
  NAV_GROUPS.find((g) => g.collapsible)?.items.map((item) => item.id) || []
);

export default function Sidebar({ activePage, onSelectPage, counts = {}, repoName = "docgraph" }) {
  const [collapsed, setCollapsed] = useState(false);
  const [moreToolsOpen, setMoreToolsOpen] = useState(() => MORE_TOOLS_IDS.has(activePage));

  useEffect(() => {
    if (MORE_TOOLS_IDS.has(activePage)) {
      setMoreToolsOpen(true);
    }
  }, [activePage]);

  return (
    <aside
      data-collapsed={collapsed ? "true" : "false"}
      className={`${
        collapsed ? "w-14" : "w-[220px]"
      } bg-surface border-r border-outline text-on-surface flex flex-col shrink-0 transition-all duration-150 select-none`}
    >
      <div className="px-3 py-2 border-b border-outline flex items-center justify-between gap-2">
        {!collapsed && (
          <div className="min-w-0">
            <div className="text-[11px] font-mono text-on-surface-subtle truncate">{repoName}</div>
          </div>
        )}
        <button
          type="button"
          data-testid="sidebar-toggle"
          onClick={() => setCollapsed((v) => !v)}
          aria-expanded={!collapsed}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="w-7 h-7 rounded flex items-center justify-center text-on-surface-muted hover:text-on-surface hover:bg-surface-container-high transition-colors shrink-0"
        >
          <span className="material-symbols-outlined text-[18px]">
            {collapsed ? "chevron_right" : "chevron_left"}
          </span>
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto py-2 px-1.5 space-y-3" aria-label="Primary">
        {NAV_GROUPS.map((group) => {
          const isHidden = group.collapsible && !moreToolsOpen && !collapsed;
          return (
          <div key={group.title}>
            {!collapsed && (
              group.collapsible ? (
                <button
                  type="button"
                  data-testid="more-tools-toggle"
                  onClick={() => setMoreToolsOpen((v) => !v)}
                  aria-expanded={moreToolsOpen}
                  className="w-full px-2 pb-1 flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-on-surface-subtle hover:text-on-surface"
                >
                  <span>{group.title}</span>
                  <span className="material-symbols-outlined text-[14px]">
                    {moreToolsOpen ? "expand_less" : "expand_more"}
                  </span>
                </button>
              ) : (
                <div className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-on-surface-subtle">
                  {group.title}
                </div>
              )
            )}
            {!isHidden && (
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const isActive = activePage === item.id;
                const badgeCount = item.badgeKey ? counts[item.badgeKey] : null;
                return (
                  <button
                    key={item.id}
                    type="button"
                    data-nav-id={item.id}
                    onClick={() => onSelectPage(item.id)}
                    aria-current={isActive ? "page" : undefined}
                    title={collapsed ? item.label : undefined}
                    className={`w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded text-xs font-medium transition-colors ${
                      isActive
                        ? "bg-primary text-white"
                        : "text-on-surface-muted hover:text-on-surface hover:bg-surface-container-high"
                    }`}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <span className="material-symbols-outlined text-[16px] shrink-0">
                        {item.icon}
                      </span>
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </span>
                    {!collapsed && badgeCount > 0 && (
                      <span
                        className={`px-1.5 py-0.5 rounded-full text-[10px] font-mono tabular-nums ${
                          isActive
                            ? "bg-white/20 text-white"
                            : "bg-surface-container text-on-surface-muted"
                        }`}
                      >
                        {badgeCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
            )}
          </div>
          );
        })}
      </nav>
    </aside>
  );
}
