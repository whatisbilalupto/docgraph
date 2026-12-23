import React, { useState } from "react";

const NAV_ITEMS = [
  { id: "WorkbenchPage", label: "Workbench", icon: "edit_document" },
  { id: "GraphPage", label: "Graph", icon: "hub" },
  { id: "AutomationsPage", label: "Automations", icon: "auto_fix_high", badgeKey: "automations" },
  { id: "PlaygroundPage", label: "API Playground", icon: "api" },
  { id: "InsightsPage", label: "Insights", icon: "insights" },
  { id: "GuardrailsPage", label: "Guardrails", icon: "policy", badgeKey: "guardrails" },
  { id: "SettingsPage", label: "Settings", icon: "settings" },
];

export default function Sidebar({ activePage, onSelectPage, counts = {}, repoName = "docgraph" }) {
  const [collapsed, setCollapsed] = useState(false);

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

      <nav className="flex-1 overflow-y-auto py-3 px-1.5 space-y-1" aria-label="Primary">
        {NAV_ITEMS.map((item) => {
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
              className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded text-xs font-medium transition-colors ${
                isActive
                  ? "bg-primary text-white"
                  : "text-on-surface-muted hover:text-on-surface hover:bg-surface-container-high"
              }`}
            >
              <span className="flex items-center gap-2.5 min-w-0">
                <span aria-hidden="true" className="material-symbols-outlined text-[18px] shrink-0">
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
      </nav>
    </aside>
  );
}
