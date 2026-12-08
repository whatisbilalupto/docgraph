import React, { useState } from "react";

const NAV_GROUPS = [
  {
    title: "Workbench",
    items: [
      { id: "GraphExplorer", label: "Graph Explorer", icon: "hub" },
      { id: "ChangesPage", label: "Changes", icon: "call_split", badgeKey: "changes" },
      { id: "PlacementPage", label: "Placement", icon: "add_box" },
      { id: "RefactorPage", label: "Refactor", icon: "alt_route" },
      { id: "HealthPage", label: "Health", icon: "monitor_heart", badgeKey: "health" },
      { id: "DuplicatesPage", label: "Duplicates", icon: "difference" },
    ],
  },
  {
    title: "Governance & V2",
    items: [
      { id: "TranslationPage", label: "Translation", icon: "translate" },
      { id: "MultiRepoPage", label: "Federation", icon: "workspaces" },
      { id: "BotPage", label: "PR Bot", icon: "smart_toy" },
      { id: "ActivityLogPage", label: "Activity Log", icon: "history" },
    ],
  },
  {
    title: "V3 Governance",
    items: [
      { id: "Ditaval", label: "DITAVAL", icon: "filter_alt" },
      { id: "Diff", label: "Visual Diff", icon: "compare" },
      { id: "AutofixPage", label: "Auto-Fix", icon: "auto_fix_high" },
      { id: "CollabPage", label: "Collaboration", icon: "forum" },
      { id: "TxnPage", label: "Atomic TXN", icon: "database" },
      { id: "RagPage", label: "GraphRAG", icon: "psychology" },
      { id: "ReviewPage", label: "Smart Review", icon: "fact_check" },
    ],
  },
  {
    title: "Workspace",
    items: [
      { id: "OnboardingPage", label: "Connect Repo", icon: "folder_open" },
      { id: "SettingsPage", label: "Settings", icon: "settings" },
    ],
  },
];

export default function Sidebar({ activePage, onSelectPage, counts = {}, repoName = "nimbusx-demo" }) {
  const [collapsed, setCollapsed] = useState(false);

  return (
    <aside
      data-collapsed={collapsed ? "true" : "false"}
      className={`${
        collapsed ? "w-16" : "w-60"
      } shrink-0 bg-sidebar-bg text-on-sidebar flex flex-col border-r border-sidebar-surface select-none transition-all duration-150`}
    >
      {/* Brand Header */}
      <div className="h-16 px-3 flex items-center justify-between border-b border-sidebar-surface shrink-0 gap-1">
        <button
          type="button"
          onClick={() => onSelectPage("GraphExplorer")}
          className="flex items-center gap-2.5 text-left focus:outline-none min-w-0"
        >
          <span className="w-8 h-8 rounded-md bg-primary flex items-center justify-center text-white font-bold text-sm shadow-sm shrink-0">
            DG
          </span>
          {!collapsed && (
            <div className="min-w-0">
              <div className="text-sm font-semibold tracking-tight text-white leading-tight">
                DocGraph
              </div>
              <div className="text-[11px] font-mono text-on-sidebar-muted truncate max-w-[110px]">
                {repoName}
              </div>
            </div>
          )}
        </button>
        <div className="flex items-center gap-1 shrink-0">
          {!collapsed && (
            <span className="px-1.5 py-0.5 rounded-sm bg-sidebar-surface text-[10px] font-mono text-indigo-300 border border-slate-700">
              V2
            </span>
          )}
          <button
            type="button"
            data-testid="sidebar-toggle"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
            onClick={() => setCollapsed((v) => !v)}
            className="p-1 rounded hover:bg-sidebar-surface text-slate-300 hover:text-white"
          >
            <span className="material-symbols-outlined text-[16px]">
              {collapsed ? "chevron_right" : "chevron_left"}
            </span>
          </button>
        </div>
      </div>

      {/* Navigation Sections */}
      <nav className="flex-1 overflow-y-auto px-2 py-4 space-y-5" aria-label="Main navigation">
        {NAV_GROUPS.map((group) => (
          <div key={group.title}>
            {!collapsed && (
              <div className="px-2.5 mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-on-sidebar-muted">
                {group.title}
              </div>
            )}
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const isActive = activePage === item.id;
                const badgeVal = item.badgeKey ? counts[item.badgeKey] : null;
                return (
                  <button
                    key={item.id}
                    type="button"
                    data-nav-id={item.id}
                    title={item.label}
                    aria-current={isActive ? "page" : undefined}
                    onClick={() => onSelectPage(item.id)}
                    className={`w-full flex items-center ${
                      collapsed ? "justify-center px-1.5" : "justify-between px-2.5"
                    } py-2 rounded text-[13px] font-medium transition-colors ${
                      isActive
                        ? "bg-primary text-white"
                        : "text-slate-300 hover:bg-sidebar-surface hover:text-white"
                    }`}
                  >
                    <span className="flex items-center gap-2.5 min-w-0">
                      <span
                        className={`material-symbols-outlined text-[18px] ${
                          isActive ? "text-white" : "text-on-sidebar-muted"
                        }`}
                        aria-hidden="true"
                      >
                        {item.icon}
                      </span>
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </span>
                    {!collapsed && badgeVal !== null && badgeVal !== undefined && Number(badgeVal) > 0 && (
                      <span
                        className={`px-1.5 py-0.5 rounded-sm text-[10px] font-mono tabular-nums ${
                          isActive
                            ? "bg-white/20 text-white"
                            : "bg-sidebar-surface text-slate-300 border border-slate-700"
                        }`}
                      >
                        {badgeVal}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* Safety Principle Footer */}
      <div className="p-3 border-t border-sidebar-surface text-[11px] text-on-sidebar-muted">
        <div className="flex items-center gap-1.5 font-medium text-slate-300">
          <span className="w-2 h-2 rounded-full bg-status-active inline-block" />
          Human-in-the-Loop Safe
        </div>
        <div className="mt-0.5 text-[10px] text-on-sidebar-muted">
          LLM proposes · Graph validates · Human approves
        </div>
      </div>
    </aside>
  );
}
