import React, { useState } from "react";
import { docgraphClient, isOfflineProvider } from "../api/docgraphClient.ts";
import { useDocGraph } from "../store/DocGraphContext.jsx";

const QUICK_PROMPTS = [
  "Trace 2-hop conref blast radius",
  "Explain conref lock",
  "Draft deprecation change.yaml for v2.0",
  "List unmapped violet orphans",
];

export default function RightDrawer({ onNavigatePage, onDrillNode, onOpenTopicInWorkbench }) {
  const {
    rightDrawerOpen,
    setRightDrawerOpen,
    rightDrawerTab,
    setRightDrawerTab,
    selectedNode,
    xmlDiffPayload,
    llmStatus,
    stagedChangeYaml,
    stageFixInChanges,
    highlightNodeOnCanvas,
    repoMeta,
  } = useDocGraph();

  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const welcomeText = repoMeta?.connected
    ? `Ask AI grounded in ${repoMeta.name} (${repoMeta.topics} topics, ${repoMeta.maps} maps). Select a node or ask about procedures, APIs, and CONREFS gates.`
    : "Ask AI grounded in the loaded documentation knowledge graph. Select a node or ask a question below.";
  const [messages, setMessages] = useState([
    {
      id: "welcome",
      role: "assistant",
      content: welcomeText,
      confidence: 0.94,
      content_gap: false,
      citations: [
        {
          topic_id: "install_prerequisites",
          file_path: "topics/install-guide/install_prerequisites.dita",
          node_key: "topics/install-guide/install_prerequisites.dita|NimbusX|v3.0",
        },
      ],
    },
  ]);

  if (!rightDrawerOpen) return null;

  const isOffline = isOfflineProvider(llmStatus.provider);
  const activeNode = selectedNode;

  const triples = activeNode
    ? [
        {
          subject: `dita:${activeNode.id}`,
          predicate: "rdf:type",
          object: activeNode.owl_class || "dita:Concept",
        },
        {
          subject: `dita:${activeNode.id}`,
          predicate: "dita:includedIn",
          object: `maps/${activeNode.guide || "install-guide"}.ditamap`,
          target_key: `maps/${activeNode.guide || "install-guide"}.ditamap|${activeNode.product || "NimbusX"}|${activeNode.version || "v3.0"}`,
        },
      ]
    : [];

  const handleAsk = async (textOverride) => {
    const q = String(textOverride ?? prompt).trim();
    if (!q) return;
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", content: q }]);
    if (!textOverride) setPrompt("");
    setBusy(true);
    try {
      let reply = null;
      if (!isOffline) {
        try {
          const askRes = await docgraphClient.askDocs({
            query: q,
            file_path: activeNode?.file_path,
            top_k: 4,
            provider: llmStatus.provider,
          });
          if (askRes && typeof askRes.answer === "string") {
            reply = {
              id: `a-${Date.now()}`,
              role: "assistant",
              content: askRes.answer,
              confidence: askRes.confidence,
              content_gap: Boolean(askRes.content_gap),
              gap_reason: askRes.gap_reason,
              fallbackNotice: askRes.offline_fallback
                ? "Using offline deterministic Ask AI fallback"
                : undefined,
              citations: (askRes.citations || askRes.sources || []).map((c) => ({
                topic_id: c.topic_id || "topic",
                file_path: c.file_path || "",
                node_key: c.node_key,
                title: c.title,
              })),
            };
          }
        } catch {
          // Fall back to deterministic local Ask AI response
        }
      }
      if (!reply) {
        reply = await docgraphClient.askCopilot(q, {
          provider: llmStatus.provider,
          baseUrl: llmStatus.baseUrl,
          model: llmStatus.model,
          activeNode,
          changeYaml: stagedChangeYaml,
        });
      }
      setMessages((prev) => [...prev, reply]);
    } finally {
      setBusy(false);
    }
  };

  const handleMessageFeedback = async (msgId, queryText, helpful) => {
    setMessages((prev) =>
      prev.map((m) => (m.id === msgId ? { ...m, feedbackSubmitted: helpful ? "yes" : "no" } : m))
    );
    try {
      await docgraphClient.submitFeedback({
        file_path: activeNode?.file_path,
        topic_id: activeNode?.id,
        query: queryText,
        helpful,
        source: "ask-ai",
      });
    } catch {
      // Keep UI responsive even when backend feedback log is unreachable
    }
  };

  return (
    <aside
      data-testid="unified-right-drawer"
      className="w-[380px] xl:w-[420px] shrink-0 bg-surface border-l border-outline flex flex-col h-full overflow-hidden"
    >
      <div className="px-3 py-2 border-b border-outline flex items-center justify-between gap-2">
        <div
          role="tablist"
          aria-label="Right drawer panels"
          className="inline-flex rounded border border-outline bg-surface-container p-0.5 text-[11px]"
        >
          {[
            ["inspector", "Inspector"],
            ["xml-diff", "XML Diff"],
            ["copilot", "Ask AI"],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={rightDrawerTab === id}
              onClick={() => setRightDrawerTab(id)}
              className={`px-2.5 py-1 rounded-sm font-medium transition-colors ${
                rightDrawerTab === id
                  ? "bg-primary text-white"
                  : "text-on-surface-muted hover:text-on-surface"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={() => setRightDrawerOpen(false)}
          aria-label="Close right drawer"
          className="dg-btn px-2 py-1 text-[11px]"
        >
          ✕
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {rightDrawerTab === "inspector" && (
          activeNode ? (
            <>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-on-surface">{activeNode.title}</h3>
                  <div className="text-[11px] font-mono text-primary mt-0.5 break-all">
                    {activeNode.file_path}
                  </div>
                </div>
                <span className="dg-badge bg-status-active-bg text-on-status-active-bg">
                  Score {activeNode.health_score ?? 95}
                </span>
              </div>

              {onOpenTopicInWorkbench && (
                <button
                  type="button"
                  onClick={() => onOpenTopicInWorkbench(activeNode)}
                  className="dg-btn-primary w-full text-xs"
                >
                  Open in Workbench Editor
                </button>
              )}

              <div className="grid grid-cols-3 gap-2 text-[11px]">
                <div className="p-2 rounded border border-outline bg-surface-container">
                  <div className="text-on-surface-subtle">Product</div>
                  <div className="font-mono font-medium">{activeNode.product || "—"}</div>
                </div>
                <div className="p-2 rounded border border-outline bg-surface-container">
                  <div className="text-on-surface-subtle">Version</div>
                  <div className="font-mono font-medium">{activeNode.version || "—"}</div>
                </div>
                <div className="p-2 rounded border border-outline bg-surface-container">
                  <div className="text-on-surface-subtle">Class</div>
                  <div className="font-mono font-medium">{activeNode.owl_class || "dita:Topic"}</div>
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-subtle">
                  Relationships (Select to navigate)
                </div>
                {triples.map((t, i) =>
                  t.target_key ? (
                    <button
                      key={`${t.predicate}-${i}`}
                      type="button"
                      onClick={() => onDrillNode && onDrillNode(t.target_key)}
                      className="w-full text-left p-2 rounded border border-outline bg-surface-container hover:bg-surface-container-high font-mono text-[11px] flex flex-wrap gap-1.5"
                    >
                      <span className="text-on-surface-muted">{t.subject}</span>
                      <span className={t.predicate === "dita:conrefs" ? "text-status-review font-semibold" : "text-primary"}>
                        {t.predicate}
                      </span>
                      <span className="text-on-surface truncate">{t.object}</span>
                    </button>
                  ) : (
                    <div
                      key={`${t.predicate}-${i}`}
                      className="w-full text-left p-2 rounded border border-outline bg-surface-container font-mono text-[11px] flex flex-wrap gap-1.5"
                    >
                      <span className="text-on-surface-muted">{t.subject}</span>
                      <span className="text-primary">{t.predicate}</span>
                      <span className="text-on-surface truncate">{t.object}</span>
                    </div>
                  )
                )}
              </div>

              <div className="space-y-1.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-subtle">
                  XML Preview
                </div>
                <pre className="p-3 rounded border border-outline bg-surface-container font-mono text-[11px] text-on-surface overflow-x-auto leading-relaxed">
                  {activeNode.xml_snippet || `<topic id="${activeNode.id}"><title>${activeNode.title}</title></topic>`}
                </pre>
              </div>
            </>
          ) : (
            <div className="p-4 rounded border border-outline bg-surface-container text-xs text-on-surface-muted space-y-2">
              <div className="font-semibold text-on-surface">No topic selected</div>
              <p>Select a topic in Workbench or Graph to inspect its metadata, relationships, and DITA XML preview.</p>
            </div>
          )
        )}

        {rightDrawerTab === "xml-diff" && (
          xmlDiffPayload ? (
            <div className="space-y-3">
              <div className="text-xs font-semibold text-on-surface">
                XML Diff Preview {xmlDiffPayload.changeId ? `· ${xmlDiffPayload.changeId}` : ""}
              </div>
              <div className="rounded border border-outline bg-surface-container p-3 font-mono text-[11px] space-y-1 overflow-x-auto">
                <div className="text-on-surface-subtle">
                  --- a/{xmlDiffPayload.filePath || activeNode?.file_path || "topic.dita"}
                </div>
                <div className="text-on-surface-subtle">
                  +++ b/{xmlDiffPayload.filePath || activeNode?.file_path || "topic.dita"}
                </div>
                <div className="bg-red-500/15 text-red-400 px-1.5 py-0.5 rounded-sm">
                  - {xmlDiffPayload.before || "(no previous line captured)"}
                </div>
                <div className="bg-emerald-500/15 text-emerald-400 px-1.5 py-0.5 rounded-sm">
                  + {xmlDiffPayload.after || "(preview available after running automation)"}
                </div>
              </div>
            </div>
          ) : (
            <div className="p-4 rounded border border-outline bg-surface-container text-xs text-on-surface-muted space-y-2">
              <div className="font-semibold text-on-surface">No diff loaded</div>
              <p>Run an automation draft in Automations to inspect XML/MDX diffs here.</p>
            </div>
          )
        )}

        {rightDrawerTab === "copilot" && (
          <div className="flex flex-col h-full space-y-3">
            <div className="p-2.5 rounded border border-outline bg-surface-container text-[11px]">
              <div className="text-on-surface-subtle">Pinned Context</div>
              <div className="font-mono text-on-surface truncate mt-0.5">
                {activeNode ? activeNode.file_path : "Repository-wide"} · {llmStatus.provider}
              </div>
            </div>

            {isOffline && (
              <div className="p-2.5 rounded border border-outline bg-surface-container text-[11px] text-on-surface-muted">
                <strong>Rule-based Offline</strong> active: free-form LLM generation disabled. Use deterministic templates below.
              </div>
            )}

            <div className="flex flex-wrap gap-1.5">
              {QUICK_PROMPTS.map((tpl) => (
                <button
                  key={tpl}
                  type="button"
                  disabled={busy}
                  onClick={() => handleAsk(tpl)}
                  className="text-left px-2 py-1 rounded border border-outline bg-surface-container hover:bg-surface-container-high text-[11px] text-on-surface-muted"
                >
                  {tpl}
                </button>
              ))}
            </div>

            <div className="flex-1 space-y-2.5 overflow-y-auto">
              {messages.map((m, mIdx) => {
                const prevUser = m.role === "assistant" && mIdx > 0 ? messages[mIdx - 1]?.content : "";
                const confVal = m.confidence !== undefined ? Number(m.confidence) : null;
                const confPct = confVal !== null ? (confVal <= 1 ? Math.round(confVal * 100) : Math.round(confVal)) : null;
                return (
                  <div
                    key={m.id}
                    className={`p-2.5 rounded border text-xs space-y-2 ${
                      m.role === "user"
                        ? "border-primary/40 bg-primary-container/20"
                        : "border-outline bg-surface-container"
                    }`}
                  >
                    {m.fallbackNotice && (
                      <div
                        data-testid="copilot-fallback-banner"
                        className="px-2 py-1 rounded border border-status-review/40 bg-status-review-bg text-on-status-review-bg text-[11px]"
                      >
                        {m.fallbackNotice}
                      </div>
                    )}

                    {m.role === "assistant" && (confPct !== null || m.content_gap) && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        {confPct !== null && (
                          <span
                            data-testid="ask-confidence-badge"
                            className={`dg-badge font-mono text-[10px] ${
                              confPct >= 75
                                ? "bg-status-active-bg text-on-status-active-bg"
                                : confPct >= 45
                                ? "bg-status-review-bg text-on-status-review-bg"
                                : "bg-status-deprecated-bg text-on-status-deprecated-bg"
                            }`}
                          >
                            {confPct}% confidence
                          </span>
                        )}
                        {m.content_gap && (
                          <span
                            data-testid="content-gap-badge"
                            className="dg-badge bg-status-deprecated-bg text-on-status-deprecated-bg text-[10px]"
                          >
                            Content Gap
                          </span>
                        )}
                      </div>
                    )}

                    <div className="text-on-surface leading-relaxed">{m.content}</div>

                    {m.citations && m.citations.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        {m.citations.map((c, idx) => (
                          <button
                            key={`${c.file_path}-${idx}`}
                            type="button"
                            onClick={() => {
                              const cleanPath = String(c.file_path || "").split(":")[0];
                              const target = c.node_key || cleanPath;
                              if (onOpenTopicInWorkbench && cleanPath) {
                                onOpenTopicInWorkbench({
                                  node_key: c.node_key || cleanPath,
                                  id: c.topic_id || cleanPath,
                                  title: c.title || c.topic_id || cleanPath,
                                  file_path: cleanPath,
                                });
                              } else {
                                highlightNodeOnCanvas(target, "1-hop");
                                if (c.node_key && onDrillNode) onDrillNode(c.node_key);
                              }
                            }}
                            className="px-1.5 py-0.5 rounded bg-surface border border-outline font-mono text-[10px] text-primary hover:underline"
                          >
                            {c.file_path}
                          </button>
                        ))}
                      </div>
                    )}

                    {m.handoff && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {m.handoff.node_key && (
                          <>
                            <button
                              type="button"
                              onClick={() => {
                                highlightNodeOnCanvas(m.handoff.node_key, "1-hop");
                                if (onDrillNode) onDrillNode(m.handoff.node_key);
                              }}
                              className="dg-btn px-2 py-0.5 text-[10px]"
                            >
                              Highlight on Canvas
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                highlightNodeOnCanvas(m.handoff.node_key, "2-hop");
                                if (onDrillNode) onDrillNode(m.handoff.node_key);
                              }}
                              className="dg-btn px-2 py-0.5 text-[10px]"
                            >
                              Isolate 2-Hop
                            </button>
                          </>
                        )}
                        {m.handoff.yaml && (
                          <button
                            type="button"
                            onClick={() => stageFixInChanges(m.handoff.yaml || "")}
                            className="dg-btn px-2 py-0.5 text-[10px]"
                          >
                            Open in Automations →
                          </button>
                        )}
                      </div>
                    )}

                    {m.role === "assistant" && (
                      <div className="flex items-center justify-between pt-1.5 border-t border-outline/60 text-[10px] text-on-surface-subtle">
                        <span>Was this helpful?</span>
                        {m.feedbackSubmitted ? (
                          <span className="text-status-active font-medium">
                            Thanks ({m.feedbackSubmitted})
                          </span>
                        ) : (
                          <div className="flex gap-1">
                            <button
                              type="button"
                              aria-label="Helpful response"
                              onClick={() => handleMessageFeedback(m.id, prevUser, true)}
                              className="px-1.5 py-0.5 rounded border border-outline hover:bg-surface-container-high hover:text-status-active"
                            >
                              Yes
                            </button>
                            <button
                              type="button"
                              aria-label="Unhelpful response"
                              onClick={() => handleMessageFeedback(m.id, prevUser, false)}
                              className="px-1.5 py-0.5 rounded border border-outline hover:bg-surface-container-high hover:text-status-deprecated"
                            >
                              No
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!isOffline) handleAsk();
              }}
              className="flex gap-1.5 pt-2 border-t border-outline"
            >
              <input
                type="text"
                aria-label="Ask DocGraph AI"
                value={prompt}
                disabled={isOffline || busy}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder={isOffline ? "Offline mode — select a quick query above" : "Ask DocGraph AI..."}
                className="dg-input flex-1"
              />
              <button type="submit" disabled={isOffline || busy} className="dg-btn-primary">
                Send
              </button>
            </form>
          </div>
        )}
      </div>
    </aside>
  );
}
