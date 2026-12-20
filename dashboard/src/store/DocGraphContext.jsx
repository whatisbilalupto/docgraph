import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { docgraphClient } from "../api/docgraphClient.ts";

const DocGraphContext = createContext(null);

export function DocGraphProvider({ children, onNavigatePage }) {
  const [theme, setTheme] = useState("dark");
  const [rightDrawerOpen, setRightDrawerOpen] = useState(false);
  const [rightDrawerTab, setRightDrawerTab] = useState("inspector");
  const [selectedNode, setSelectedNode] = useState(null);
  const [explorationStack, setExplorationStack] = useState(["NimbusX"]);
  const [xmlDiffPayload, setXmlDiffPayload] = useState(null);
  const [stagedChangeYaml, setStagedChangeYaml] = useState("");
  const [llmStatus, setLlmStatus] = useState({
    provider: "ollama",
    baseUrl: "http://localhost:11434/v1",
    model: "llama3.1:8b",
  });
  const [guardrailAudit, setGuardrailAudit] = useState(null);
  const [highlightedHopDepth, setHighlightedHopDepth] = useState("2-hop");
  const [repoMeta, setRepoMeta] = useState({ name: "docgraph", topics: 0, maps: 0, connected: false });

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    docgraphClient
      .getLlmSettings()
      .then((s) => {
        if (s?.provider) {
          setLlmStatus({
            provider: s.provider,
            baseUrl: s.base_url || "http://localhost:11434/v1",
            model: s.model || "llama3.1:8b",
          });
        }
      })
      .catch(() => {});

    docgraphClient
      .getGuardrails()
      .then((res) => {
        if (res?.audit) setGuardrailAudit(res.audit);
      })
      .catch(() => {});

    fetch("/api/onboarding/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((st) => {
        if (st && st.repo_path) {
          const parts = String(st.repo_path).replace(/\\/g, "/").split("/").filter(Boolean);
          setRepoMeta({
            name: parts[parts.length - 1] || "docgraph",
            topics: st.stats?.topics ?? 0,
            maps: st.stats?.maps ?? 0,
            connected: true,
          });
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const onKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "i") {
        e.preventDefault();
        setRightDrawerTab("copilot");
        setRightDrawerOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  const openInspectorForNode = useCallback((node) => {
    setSelectedNode(node);
    if (node?.id) {
      setExplorationStack((prev) => {
        const label = node.file_path || node.id;
        return prev[prev.length - 1] === label ? prev : [...prev, label];
      });
    }
    setRightDrawerTab("inspector");
    setRightDrawerOpen(true);
  }, []);

  const openXmlDiff = useCallback((diffData) => {
    setXmlDiffPayload(diffData);
    setRightDrawerTab("xml-diff");
    setRightDrawerOpen(true);
  }, []);

  const openCopilot = useCallback(() => {
    setRightDrawerTab("copilot");
    setRightDrawerOpen(true);
  }, []);

  const highlightNodeOnCanvas = useCallback(
    (nodeOrKey, hops = "2-hop") => {
      if (nodeOrKey && typeof nodeOrKey === "object") {
        setSelectedNode(nodeOrKey);
      } else if (typeof nodeOrKey === "string" && nodeOrKey.trim()) {
        const cleanPath = nodeOrKey.split(":")[0];
        setSelectedNode({
          node_key: nodeOrKey,
          id: cleanPath.split("/").pop()?.replace(/\.dita$/, "") || nodeOrKey,
          title: cleanPath.split("/").pop() || nodeOrKey,
          file_path: cleanPath,
        });
      }
      setHighlightedHopDepth(hops);
      if (onNavigatePage) onNavigatePage("GraphExplorer");
    },
    [onNavigatePage]
  );

  const stageFixInChanges = useCallback(
    (yamlText) => {
      setStagedChangeYaml(yamlText);
      if (onNavigatePage) onNavigatePage("ChangesPage");
    },
    [onNavigatePage]
  );

  return (
    <DocGraphContext.Provider
      value={{
        theme,
        toggleTheme,
        rightDrawerOpen,
        setRightDrawerOpen,
        rightDrawerTab,
        setRightDrawerTab,
        selectedNode,
        setSelectedNode,
        explorationStack,
        setExplorationStack,
        xmlDiffPayload,
        setXmlDiffPayload,
        openInspectorForNode,
        openXmlDiff,
        openCopilot,
        highlightedHopDepth,
        setHighlightedHopDepth,
        highlightNodeOnCanvas,
        stagedChangeYaml,
        setStagedChangeYaml,
        stageFixInChanges,
        llmStatus,
        setLlmStatus,
        guardrailAudit,
        setGuardrailAudit,
        repoMeta,
        setRepoMeta,
      }}
    >
      {children}
    </DocGraphContext.Provider>
  );
}

export function useDocGraph() {
  const ctx = useContext(DocGraphContext);
  return (
    ctx || {
      theme: "dark",
      toggleTheme: () => {},
      rightDrawerOpen: false,
      setRightDrawerOpen: () => {},
      rightDrawerTab: "inspector",
      setRightDrawerTab: () => {},
      selectedNode: null,
      setSelectedNode: () => {},
      explorationStack: ["NimbusX"],
      setExplorationStack: () => {},
      xmlDiffPayload: null,
      setXmlDiffPayload: () => {},
      openInspectorForNode: () => {},
      openXmlDiff: () => {},
      openCopilot: () => {},
      highlightedHopDepth: "2-hop",
      setHighlightedHopDepth: () => {},
      highlightNodeOnCanvas: () => {},
      stagedChangeYaml: "",
      setStagedChangeYaml: () => {},
      stageFixInChanges: () => {},
      llmStatus: { provider: "ollama", model: "llama3.1:8b" },
      setLlmStatus: () => {},
      guardrailAudit: null,
      setGuardrailAudit: () => {},
      repoMeta: { name: "docgraph", topics: 0, maps: 0, connected: false },
      setRepoMeta: () => {},
    }
  );
}
