import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  createNimbusXMockSnapshot,
  docgraphClient,
  isOfflineProvider,
} from "../api/docgraphClient.ts";
import { useDocGraph } from "../store/DocGraphContext.jsx";

const SLASH_COMMANDS = [
  {
    id: "callout",
    label: "/callout",
    title: "Callout",
    description: "Highlighted info or warning callout block",
    icon: "campaign",
    dita: `<note type="important">\n  <p>Key callout message for readers.</p>\n</note>\n`,
    mdx: `<Callout type="info">\n  Key callout message for readers.\n</Callout>\n`,
  },
  {
    id: "codegroup",
    label: "/codegroup",
    title: "Code Group",
    description: "Tabbed code snippet block",
    icon: "code",
    dita: `<codeblock outputclass="language-bash">\n# Run command\ndocgraph index --repo .\n</codeblock>\n`,
    mdx: `<CodeGroup>\n\`\`\`bash title="CLI"\ndocgraph index --repo .\n\`\`\`\n\`\`\`json title="Config"\n{ "provider": "rule-based" }\n\`\`\`\n</CodeGroup>\n`,
  },
  {
    id: "steps",
    label: "/steps",
    title: "Steps",
    description: "Numbered procedure steps",
    icon: "format_list_numbered",
    dita: `<steps>\n  <step>\n    <cmd>Verify prerequisites.</cmd>\n  </step>\n  <step>\n    <cmd>Run the configuration command.</cmd>\n  </step>\n</steps>\n`,
    mdx: `<Steps>\n1. Verify prerequisites.\n2. Run the configuration command.\n</Steps>\n`,
  },
  {
    id: "api",
    label: "/api",
    title: "API Reference",
    description: "Embed an OpenAPI endpoint reference",
    icon: "api",
    dita: `<section>\n  <title>GET /api/v1/status</title>\n  <p>Returns the current service health status.</p>\n  <codeblock outputclass="language-http">GET /api/v1/status HTTP/1.1</codeblock>\n</section>\n`,
    mdx: `<ApiEndpoint method="GET" path="/api/v1/status">\n  Returns the current service health status.\n</ApiEndpoint>\n`,
  },
  {
    id: "conref",
    label: "/conref",
    title: "Content Reuse (conref)",
    description: "Insert a reusable snippet or conref",
    icon: "link",
    dita: `<p conref="shared/sys_requirements.dita#req_mem"/>\n`,
    mdx: `<Snippet src="shared/sys_requirements.mdx" id="req_mem" />\n`,
  },
  {
    id: "heading",
    label: "/heading",
    title: "Heading",
    description: "Insert a new section heading",
    icon: "title",
    dita: `<section>\n  <title>Section Heading</title>\n  <p>Describe this section.</p>\n</section>\n`,
    mdx: `## Section Heading\n\nDescribe this section.\n`,
  },
  {
    id: "note",
    label: "/note",
    title: "Note",
    description: "Insert a helpful note admonition",
    icon: "sticky_note_2",
    dita: `<note>\n  <p>Add helpful context or edge-case guidance.</p>\n</note>\n`,
    mdx: `<Note>\n  Add helpful context or edge-case guidance.\n</Note>\n`,
  },
];

const AI_ACTIONS = [
  { mode: "draft", label: "Draft", icon: "edit_note" },
  { mode: "rewrite", label: "Rewrite", icon: "auto_fix_high" },
  { mode: "generate-from-code", label: "Generate from code", icon: "terminal" },
  { mode: "review", label: "Review", icon: "fact_check" },
];

const DEFAULT_DITA_SAMPLE = `<concept id="install_prerequisites">
  <title>Installation Prerequisites</title>
  <shortdesc>Review system requirements before deploying NimbusX v3.0.</shortdesc>
  <conbody>
    <p>Ensure all cluster nodes meet minimum CPU, memory, and networking baselines.</p>
    <note type="important">
      <p>Back up existing configuration manifests prior to upgrading.</p>
    </note>
    <section>
      <title>Hardware Baseline</title>
      <p conref="shared/sys_requirements.dita#req_mem"/>
    </section>
    <codeblock outputclass="language-bash">
docgraph verify --profile production
    </codeblock>
  </conbody>
</concept>`;

const DEFAULT_MDX_SAMPLE = `# Installation Prerequisites

Review system requirements before deploying NimbusX v3.0.

<Callout type="info">
  Back up existing configuration manifests prior to upgrading.
</Callout>

## Hardware Baseline

<Snippet src="shared/sys_requirements.mdx" id="req_mem" />

<CodeGroup>
\`\`\`bash title="Verify"
docgraph verify --profile production
\`\`\`
</CodeGroup>

<Steps>
1. Provision 3 control-plane nodes.
2. Validate TLS certificates.
</Steps>`;

function inferFormat(filePath) {
  const lower = String(filePath || "").toLowerCase();
  if (lower.endsWith(".md") || lower.endsWith(".mdx")) return "mdx";
  return "dita";
}

function parseDitaBlocks(xml) {
  const blocks = [];
  const src = String(xml || "");
  const titleMatch = src.match(/<title>([\s\S]*?)<\/title>/i);
  if (titleMatch) {
    blocks.push({ type: "h1", text: titleMatch[1].trim() });
  }
  const shortMatch = src.match(/<shortdesc>([\s\S]*?)<\/shortdesc>/i);
  if (shortMatch) {
    blocks.push({ type: "lead", text: shortMatch[1].trim() });
  }

  const tokenRe =
    /<note(?:\s+type="([^"]*)")?>([\s\S]*?)<\/note>|<codeblock[^>]*>([\s\S]*?)<\/codeblock>|<steps>([\s\S]*?)<\/steps>|<section>([\s\S]*?)<\/section>|<p\s+conref="([^"]*)"\s*\/>|<p>([\s\S]*?)<\/p>/gi;
  let m;
  while ((m = tokenRe.exec(src)) !== null) {
    if (m[2] !== undefined) {
      blocks.push({
        type: "callout",
        variant: m[1] || "note",
        text: m[2].replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim(),
      });
    } else if (m[3] !== undefined) {
      blocks.push({ type: "code", text: m[3].trim() });
    } else if (m[4] !== undefined) {
      const items = [...m[4].matchAll(/<cmd>([\s\S]*?)<\/cmd>/gi)].map((x) => x[1].trim());
      blocks.push({ type: "steps", items });
    } else if (m[5] !== undefined) {
      const secTitle = m[5].match(/<title>([\s\S]*?)<\/title>/i)?.[1]?.trim();
      if (secTitle) blocks.push({ type: "h2", text: secTitle });
      const conref = m[5].match(/conref="([^"]*)"/i)?.[1];
      if (conref) blocks.push({ type: "conref", ref: conref });
      const bodyPs = [...m[5].matchAll(/<p>([\s\S]*?)<\/p>/gi)].map((x) =>
        x[1].replace(/<[^>]+>/g, "").trim()
      );
      bodyPs.forEach((p) => blocks.push({ type: "p", text: p }));
    } else if (m[6] !== undefined) {
      blocks.push({ type: "conref", ref: m[6] });
    } else if (m[7] !== undefined) {
      blocks.push({ type: "p", text: m[7].replace(/<[^>]+>/g, "").trim() });
    }
  }
  return blocks;
}

function parseMdxBlocks(md) {
  const blocks = [];
  const lines = String(md || "").split(/\r?\n/);
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed) {
      i += 1;
      continue;
    }
    if (trimmed.startsWith("```")) {
      const lang = trimmed.slice(3).trim();
      const buf = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        buf.push(lines[i]);
        i += 1;
      }
      blocks.push({ type: "code", lang, text: buf.join("\n") });
      i += 1;
      continue;
    }
    if (trimmed.startsWith("<Callout") || trimmed.startsWith("<Note")) {
      const isNote = trimmed.startsWith("<Note");
      const endTag = isNote ? "</Note>" : "</Callout>";
      const buf = [];
      i += 1;
      while (i < lines.length && !lines[i].includes(endTag)) {
        buf.push(lines[i].trim());
        i += 1;
      }
      blocks.push({ type: "callout", variant: isNote ? "note" : "important", text: buf.join(" ") });
      i += 1;
      continue;
    }
    if (trimmed.startsWith("<ApiEndpoint")) {
      const method = trimmed.match(/method="([^"]*)"/)?.[1] || "GET";
      const path = trimmed.match(/path="([^"]*)"/)?.[1] || "/api";
      const buf = [];
      i += 1;
      while (i < lines.length && !lines[i].includes("</ApiEndpoint>")) {
        buf.push(lines[i].trim());
        i += 1;
      }
      blocks.push({ type: "api", method, path, text: buf.join(" ") });
      i += 1;
      continue;
    }
    if (trimmed.startsWith("<Snippet")) {
      const ref = trimmed.match(/src="([^"]*)"/)?.[1] || "shared/snippet.mdx";
      blocks.push({ type: "conref", ref });
      i += 1;
      continue;
    }
    if (trimmed.startsWith("<Steps>") || trimmed.startsWith("</Steps>") || trimmed.startsWith("<CodeGroup>") || trimmed.startsWith("</CodeGroup>")) {
      i += 1;
      continue;
    }
    if (trimmed.startsWith("# ")) {
      blocks.push({ type: "h1", text: trimmed.slice(2) });
    } else if (trimmed.startsWith("## ")) {
      blocks.push({ type: "h2", text: trimmed.slice(3) });
    } else if (/^\d+\.\s+/.test(trimmed)) {
      const items = [trimmed.replace(/^\d+\.\s+/, "")];
      while (i + 1 < lines.length && /^\d+\.\s+/.test(lines[i + 1].trim())) {
        i += 1;
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
      }
      blocks.push({ type: "steps", items });
    } else {
      blocks.push({ type: "p", text: trimmed });
    }
    i += 1;
  }
  return blocks;
}

function RenderedPreview({ content, format }) {
  const blocks = useMemo(
    () => (format === "dita" ? parseDitaBlocks(content) : parseMdxBlocks(content)),
    [content, format]
  );

  if (blocks.length === 0) {
    return (
      <div className="text-xs text-on-surface-subtle italic">
        Start typing or type <code>/</code> to insert structured documentation blocks.
      </div>
    );
  }

  return (
    <div className="space-y-3 text-sm leading-relaxed text-on-surface">
      {blocks.map((b, idx) => {
        if (b.type === "h1") {
          return (
            <h1 key={idx} className="text-xl font-bold tracking-tight text-on-surface border-b border-outline pb-2">
              {b.text}
            </h1>
          );
        }
        if (b.type === "h2") {
          return (
            <h2 key={idx} className="text-base font-semibold text-on-surface pt-1">
              {b.text}
            </h2>
          );
        }
        if (b.type === "lead") {
          return (
            <p key={idx} className="text-xs text-on-surface-muted font-medium">
              {b.text}
            </p>
          );
        }
        if (b.type === "callout") {
          const isImportant = b.variant === "important" || b.variant === "warning";
          return (
            <div
              key={idx}
              className={`p-3 rounded border text-xs flex gap-2 ${
                isImportant
                  ? "border-primary/40 bg-primary-container/25 text-on-surface"
                  : "border-status-review/40 bg-status-review-bg/30 text-on-surface"
              }`}
            >
              <span className="material-symbols-outlined text-[16px] shrink-0 text-primary">
                {isImportant ? "info" : "sticky_note_2"}
              </span>
              <div>
                <div className="text-[10px] font-mono uppercase tracking-wider text-on-surface-muted mb-0.5">
                  {b.variant || "note"}
                </div>
                <div>{b.text}</div>
              </div>
            </div>
          );
        }
        if (b.type === "code") {
          return (
            <pre
              key={idx}
              className="p-3 rounded border border-outline bg-surface-container font-mono text-[11px] overflow-x-auto text-on-surface"
            >
              {b.text}
            </pre>
          );
        }
        if (b.type === "steps") {
          return (
            <ol key={idx} className="space-y-1.5 pl-1">
              {(b.items || []).map((item, sIdx) => (
                <li key={sIdx} className="flex items-start gap-2.5 text-xs">
                  <span className="w-5 h-5 rounded-full bg-primary/20 text-primary font-mono text-[10px] font-semibold flex items-center justify-center shrink-0">
                    {sIdx + 1}
                  </span>
                  <span className="pt-0.5">{item}</span>
                </li>
              ))}
            </ol>
          );
        }
        if (b.type === "conref") {
          return (
            <div
              key={idx}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded border border-status-orphan/40 bg-status-orphan/10 text-xs font-mono text-on-surface"
            >
              <span className="material-symbols-outlined text-[14px] text-status-orphan">link</span>
              <span>Reuse: {b.ref}</span>
            </div>
          );
        }
        if (b.type === "api") {
          return (
            <div key={idx} className="p-3 rounded border border-outline bg-surface-container space-y-1">
              <div className="flex items-center gap-2 font-mono text-xs">
                <span className="px-1.5 py-0.5 rounded bg-status-active-bg text-on-status-active-bg text-[10px] font-bold">
                  {b.method}
                </span>
                <span className="text-on-surface font-medium">{b.path}</span>
              </div>
              {b.text && <p className="text-xs text-on-surface-muted">{b.text}</p>}
            </div>
          );
        }
        return (
          <p key={idx} className="text-xs text-on-surface-muted leading-relaxed">
            {b.text}
          </p>
        );
      })}
    </div>
  );
}

export default function WorkbenchPage({ initialTopic, onOpenInGraph }) {
  const { llmStatus, setSelectedNode, repoMeta } = useDocGraph();
  const isOffline = isOfflineProvider(llmStatus.provider);

  const [topics, setTopics] = useState([]);
  const [treeSearch, setTreeSearch] = useState("");
  const [formatFilter, setFormatFilter] = useState("all");
  const [activeTopic, setActiveTopic] = useState(null);
  const [editorFormat, setEditorFormat] = useState("dita"); // dita | mdx
  const [viewMode, setViewMode] = useState("split"); // edit | split | preview
  const [content, setContent] = useState(DEFAULT_DITA_SAMPLE);
  const [savedContent, setSavedContent] = useState(DEFAULT_DITA_SAMPLE);
  const [loadingTopic, setLoadingTopic] = useState(false);

  // Slash command menu state
  const [slashOpen, setSlashOpen] = useState(false);
  const [slashFilter, setSlashFilter] = useState("");
  const [slashIndex, setSlashIndex] = useState(0);
  const [slashAnchorPos, setSlashAnchorPos] = useState(null);
  const textareaRef = useRef(null);

  // Approval-gated save state
  const [confirmSaveOpen, setConfirmSaveOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveNotice, setSaveNotice] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  // In-Editor AI Agent state
  const [aiPrompt, setAiPrompt] = useState("");
  const [aiPromptOpen, setAiPromptOpen] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [aiSuggestion, setAiSuggestion] = useState(null);

  // Feedback widget state
  const [feedbackChoice, setFeedbackChoice] = useState(null);
  const [feedbackComment, setFeedbackComment] = useState("");
  const [feedbackSent, setFeedbackSent] = useState(false);

  const loadTopicList = useCallback(async () => {
    try {
      const res = await docgraphClient.listTopics({ limit: 150 });
      const items = Array.isArray(res?.topics) ? res.topics : [];
      if (items.length > 0) {
        setTopics(items);
        return items;
      }
    } catch {
      // Fallback to mock tree when backend has no indexed topics yet
    }
    const mock = createNimbusXMockSnapshot().nodes.slice(0, 60);
    setTopics(mock);
    return mock;
  }, []);

  const selectTopic = useCallback(
    async (topic) => {
      if (!topic?.file_path) return;
      setActiveTopic(topic);
      setSelectedNode(topic);
      setFeedbackChoice(null);
      setFeedbackComment("");
      setFeedbackSent(false);
      setAiSuggestion(null);
      setSaveNotice("");
      setErrorMsg("");
      setConfirmSaveOpen(false);

      const fmt = inferFormat(topic.file_path);
      setEditorFormat(fmt);
      setLoadingTopic(true);

      docgraphClient
        .recordPageView({
          file_path: topic.file_path,
          topic_id: topic.id,
          title: topic.title,
        })
        .catch(() => {});

      try {
        const res = await docgraphClient.getTopicContent(topic.file_path);
        const text = typeof res?.content === "string" ? res.content : "";
        setContent(text);
        setSavedContent(text);
        if (res?.format === "mdx" || res?.format === "markdown") setEditorFormat("mdx");
      } catch {
        const fallback =
          topic.xml_snippet ||
          (fmt === "mdx" ? DEFAULT_MDX_SAMPLE : DEFAULT_DITA_SAMPLE);
        setContent(fallback);
        setSavedContent(fallback);
      } finally {
        setLoadingTopic(false);
      }
    },
    [setSelectedNode]
  );

  useEffect(() => {
    loadTopicList().then((items) => {
      if (initialTopic?.file_path) {
        selectTopic(initialTopic);
      } else if (items.length > 0) {
        const firstDoc = items.find((t) => String(t.file_path).endsWith(".dita") || String(t.file_path).endsWith(".mdx")) || items[0];
        selectTopic(firstDoc);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (initialTopic?.file_path && initialTopic.file_path !== activeTopic?.file_path) {
      selectTopic(initialTopic);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialTopic?.file_path]);

  const filteredTopics = useMemo(() => {
    const q = treeSearch.trim().toLowerCase();
    return topics.filter((t) => {
      const fmt = inferFormat(t.file_path);
      if (formatFilter !== "all" && fmt !== formatFilter) return false;
      if (!q) return true;
      return `${t.title || ""} ${t.id || ""} ${t.file_path || ""}`.toLowerCase().includes(q);
    });
  }, [topics, treeSearch, formatFilter]);

  const filteredSlashCommands = useMemo(() => {
    const q = slashFilter.trim().toLowerCase();
    if (!q) return SLASH_COMMANDS;
    return SLASH_COMMANDS.filter(
      (c) =>
        c.id.includes(q) ||
        c.label.includes(q) ||
        c.title.toLowerCase().includes(q) ||
        c.description.toLowerCase().includes(q)
    );
  }, [slashFilter]);

  const isDirty = content !== savedContent;
  const wordCount = useMemo(() => content.trim().split(/\s+/).filter(Boolean).length, [content]);

  const insertSlashCommand = (cmd) => {
    const snippet = editorFormat === "dita" ? cmd.dita : cmd.mdx;
    const el = textareaRef.current;
    if (el && slashAnchorPos !== null) {
      const cursor = el.selectionStart ?? content.length;
      const before = content.slice(0, slashAnchorPos);
      const after = content.slice(cursor);
      const next = `${before}${snippet}${after}`;
      setContent(next);
      requestAnimationFrame(() => {
        el.focus();
        const pos = before.length + snippet.length;
        el.setSelectionRange(pos, pos);
      });
    } else if (el) {
      const start = el.selectionStart ?? content.length;
      const end = el.selectionEnd ?? start;
      const next = `${content.slice(0, start)}\n${snippet}${content.slice(end)}`;
      setContent(next);
    } else {
      setContent((prev) => `${prev}\n${snippet}`);
    }
    setSlashOpen(false);
    setSlashFilter("");
    setSlashAnchorPos(null);
    setSlashIndex(0);
  };

  const handleEditorChange = (e) => {
    const val = e.target.value;
    const cursor = e.target.selectionStart ?? val.length;
    setContent(val);

    // Detect active "/" slash command token right before cursor
    const textBefore = val.slice(0, cursor);
    const match = textBefore.match(/(?:^|\s)\/([a-z-]*)$/i);
    if (match) {
      const slashPos = textBefore.lastIndexOf("/");
      setSlashAnchorPos(slashPos);
      setSlashFilter(match[1] || "");
      setSlashIndex(0);
      setSlashOpen(true);
    } else {
      setSlashOpen(false);
      setSlashFilter("");
      setSlashAnchorPos(null);
    }
  };

  const handleEditorKeyDown = (e) => {
    if (!slashOpen) return;
    if (e.key === "Escape") {
      e.preventDefault();
      setSlashOpen(false);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSlashIndex((idx) => (idx + 1) % Math.max(filteredSlashCommands.length, 1));
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      setSlashIndex(
        (idx) =>
          (idx - 1 + Math.max(filteredSlashCommands.length, 1)) %
          Math.max(filteredSlashCommands.length, 1)
      );
      return;
    }
    if (e.key === "Enter" && filteredSlashCommands.length > 0) {
      e.preventDefault();
      insertSlashCommand(filteredSlashCommands[slashIndex] || filteredSlashCommands[0]);
    }
  };

  const handleSwitchFormat = (fmt) => {
    setEditorFormat(fmt);
    if (!activeTopic && content === (fmt === "mdx" ? DEFAULT_DITA_SAMPLE : DEFAULT_MDX_SAMPLE)) {
      setContent(fmt === "mdx" ? DEFAULT_MDX_SAMPLE : DEFAULT_DITA_SAMPLE);
    }
  };

  const handleConfirmSave = async () => {
    const filePath = activeTopic?.file_path || (editorFormat === "mdx" ? "docs/untitled.mdx" : "topics/untitled.dita");
    setSaving(true);
    setErrorMsg("");
    setSaveNotice("");
    try {
      await docgraphClient.saveTopicContent({
        file_path: filePath,
        content,
        approval: true,
        actor: "human",
      });
      setSavedContent(content);
      setConfirmSaveOpen(false);
      setSaveNotice(`Saved ${filePath} with human approval.`);
    } catch (err) {
      setErrorMsg(err?.message || "Failed to save topic.");
    } finally {
      setSaving(false);
    }
  };

  const handleRunAi = async (mode) => {
    setAiBusy(true);
    setErrorMsg("");
    setAiSuggestion(null);
    try {
      const res = await docgraphClient.runEditorAi({
        mode,
        content,
        format: editorFormat,
        prompt: aiPrompt.trim() || undefined,
        file_path: activeTopic?.file_path,
        code_context: mode === "generate-from-code" ? aiPrompt.trim() : undefined,
        provider: llmStatus.provider,
      });
      setAiSuggestion({
        mode,
        suggestion: res?.suggestion || content,
        diff: res?.diff || "",
        rationale: res?.rationale || `AI ${mode} suggestion ready for review.`,
        issues: res?.issues || [],
        offline_fallback: Boolean(res?.offline_fallback),
      });
    } catch (err) {
      setErrorMsg(err?.message || `Editor AI (${mode}) failed.`);
    } finally {
      setAiBusy(false);
    }
  };

  const handleSubmitFeedback = async (helpful, commentText = "") => {
    setFeedbackChoice(helpful ? "yes" : "no");
    if (helpful || commentText) {
      try {
        await docgraphClient.submitFeedback({
          file_path: activeTopic?.file_path || "docs/overview.dita",
          topic_id: activeTopic?.id,
          helpful,
          comment: commentText || undefined,
          source: "page",
        });
        setFeedbackSent(true);
      } catch (err) {
        setErrorMsg(err?.message || "Could not submit feedback.");
      }
    }
  };

  return (
    <div className="flex h-full min-h-0 gap-3 overflow-hidden" data-testid="workbench-page">
      {/* Left Topic Tree */}
      <aside
        data-testid="workbench-topic-tree"
        className="w-[240px] shrink-0 bg-surface border border-outline rounded-md flex flex-col overflow-hidden"
      >
        <div className="p-2.5 border-b border-outline space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-subtle">
              Topics ({filteredTopics.length})
            </span>
            <span className="text-[10px] font-mono text-on-surface-subtle truncate max-w-[90px]">
              {repoMeta?.name || "docgraph"}
            </span>
          </div>
          <input
            type="search"
            aria-label="Filter topics"
            value={treeSearch}
            onChange={(e) => setTreeSearch(e.target.value)}
            placeholder="Filter topics..."
            className="dg-input font-mono h-7 text-[11px]"
          />
          <div className="flex gap-1" role="group" aria-label="Filter by format">
            {[
              ["all", "All"],
              ["dita", "DITA"],
              ["mdx", "MDX"],
            ].map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setFormatFilter(id)}
                className={`flex-1 py-0.5 rounded text-[10px] font-mono border ${
                  formatFilter === id
                    ? "border-primary bg-primary-container/40 text-primary"
                    : "border-outline text-on-surface-muted hover:text-on-surface"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto py-1 divide-y divide-outline/40">
          {filteredTopics.length === 0 ? (
            <div className="p-3 text-xs text-on-surface-subtle">No matching topics.</div>
          ) : (
            filteredTopics.map((topic) => {
              const isSelected = activeTopic?.file_path === topic.file_path;
              const isMdx = inferFormat(topic.file_path) === "mdx";
              return (
                <button
                  key={topic.node_key || topic.file_path}
                  type="button"
                  onClick={() => selectTopic(topic)}
                  className={`w-full text-left px-3 py-2 text-xs transition-colors flex flex-col gap-0.5 ${
                    isSelected
                      ? "bg-primary-container/40 border-l-2 border-l-primary text-on-surface"
                      : "hover:bg-surface-container-high text-on-surface-muted"
                  }`}
                >
                  <div className="flex items-center gap-1.5 min-w-0">
                    <span className="material-symbols-outlined text-[14px] shrink-0 text-primary">
                      {isMdx ? "markdown" : "description"}
                    </span>
                    <span className="truncate font-medium text-on-surface">
                      {topic.title || topic.id || topic.file_path}
                    </span>
                  </div>
                  <div className="text-[10px] font-mono text-on-surface-subtle truncate pl-5">
                    {topic.file_path}
                  </div>
                </button>
              );
            })
          )}
        </div>
      </aside>

      {/* Main Editor & Preview Surface */}
      <div className="flex-1 min-w-0 flex flex-col bg-surface border border-outline rounded-md overflow-hidden">
        {/* Top Toolbar */}
        <div className="px-3 py-2 border-b border-outline bg-surface flex flex-wrap items-center justify-between gap-2 shrink-0">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-xs font-mono text-on-surface truncate max-w-[260px]" title={activeTopic?.file_path}>
              {activeTopic?.file_path || "topics/untitled.dita"}
            </span>
            {isDirty && (
              <span className="dg-badge bg-status-review-bg text-on-status-review-bg text-[10px]">
                Unsaved
              </span>
            )}
            <span className="text-[10px] font-mono text-on-surface-subtle hidden xl:inline">
              {wordCount} words
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Format Toggle */}
            <div
              role="tablist"
              aria-label="Document format"
              className="inline-flex rounded border border-outline bg-surface-container p-0.5 text-[11px]"
            >
              {[
                ["dita", "DITA XML"],
                ["mdx", "Markdown / MDX"],
              ].map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={editorFormat === id}
                  onClick={() => handleSwitchFormat(id)}
                  className={`px-2 py-0.5 rounded-sm font-medium ${
                    editorFormat === id ? "bg-primary text-white" : "text-on-surface-muted hover:text-on-surface"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            {/* View Toggle */}
            <div
              role="group"
              aria-label="Editor view mode"
              className="inline-flex rounded border border-outline bg-surface-container p-0.5 text-[11px]"
            >
              {[
                ["edit", "Edit"],
                ["split", "Split"],
                ["preview", "Preview"],
              ].map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={viewMode === id}
                  onClick={() => setViewMode(id)}
                  className={`px-2 py-0.5 rounded-sm ${
                    viewMode === id ? "bg-surface-container-high text-on-surface font-medium" : "text-on-surface-subtle"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => {
                setSlashAnchorPos(textareaRef.current?.selectionStart ?? content.length);
                setSlashFilter("");
                setSlashOpen((v) => !v);
              }}
              title="Insert block (/)"
              className="dg-btn px-2 py-1 text-[11px] font-mono"
            >
              / Blocks
            </button>

            {onOpenInGraph && activeTopic && (
              <button
                type="button"
                onClick={() => onOpenInGraph(activeTopic)}
                className="dg-btn px-2 py-1 text-[11px]"
              >
                <span className="material-symbols-outlined text-[14px]">hub</span>
                Graph
              </button>
            )}

            <button
              type="button"
              data-testid="workbench-save-btn"
              onClick={() => setConfirmSaveOpen(true)}
              disabled={saving}
              className="dg-btn-primary px-2.5 py-1 text-[11px]"
            >
              <span className="material-symbols-outlined text-[14px]">save</span>
              Save Topic
            </button>
          </div>
        </div>

        {/* In-Editor AI Agent Bar */}
        <div
          data-testid="editor-ai-bar"
          className="px-3 py-1.5 border-b border-outline bg-surface-container flex flex-wrap items-center justify-between gap-2 shrink-0"
        >
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-on-surface-subtle flex items-center gap-1 mr-1">
              <span className="material-symbols-outlined text-[14px] text-primary">auto_awesome</span>
              AI Agent
            </span>
            {AI_ACTIONS.map((act) => (
              <button
                key={act.mode}
                type="button"
                disabled={aiBusy}
                onClick={() => handleRunAi(act.mode)}
                className="dg-btn px-2 py-1 text-[11px]"
              >
                <span className="material-symbols-outlined text-[13px]">{act.icon}</span>
                {act.label}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setAiPromptOpen((v) => !v)}
              className="text-[11px] text-primary hover:underline px-1"
            >
              {aiPromptOpen ? "Hide prompt" : "+ Prompt / Code"}
            </button>
          </div>
          {isOffline && (
            <span className="text-[10px] font-mono text-on-surface-subtle">
              Rule-based Offline mode
            </span>
          )}
        </div>

        {aiPromptOpen && (
          <div className="px-3 py-2 border-b border-outline bg-surface-container/60">
            <input
              type="text"
              aria-label="AI prompt or code context"
              value={aiPrompt}
              onChange={(e) => setAiPrompt(e.target.value)}
              placeholder="Optional instructions or code snippet for Draft / Generate from code..."
              className="dg-input font-mono text-xs"
            />
          </div>
        )}

        {/* Explicit Approval Save Gate Banner */}
        {confirmSaveOpen && (
          <div
            role="dialog"
            aria-label="Approve topic save"
            className="px-3 py-2 border-b border-status-review/40 bg-status-review-bg/30 flex flex-wrap items-center justify-between gap-2 text-xs"
          >
            <div className="flex items-center gap-2 text-on-surface">
              <span className="material-symbols-outlined text-[16px] text-status-review">verified_user</span>
              <span>
                Human approval required to write{" "}
                <strong className="font-mono">{activeTopic?.file_path || "topic"}</strong> (<code>approval=true</code>).
              </span>
            </div>
            <div className="flex items-center gap-2">
              <button type="button" onClick={() => setConfirmSaveOpen(false)} className="dg-btn px-2 py-1 text-[11px]">
                Cancel
              </button>
              <button
                type="button"
                data-testid="workbench-confirm-save"
                disabled={saving}
                onClick={handleConfirmSave}
                className="dg-btn-primary px-2.5 py-1 text-[11px]"
              >
                {saving ? "Saving..." : "Approve & Save"}
              </button>
            </div>
          </div>
        )}

        {/* Status / Error / AI Suggestion Diff */}
        {(saveNotice || errorMsg) && (
          <div className="px-3 pt-2 shrink-0 space-y-1.5">
            {saveNotice && (
              <div role="status" className="px-3 py-1.5 rounded border border-status-active/40 bg-status-active-bg text-on-status-active-bg text-xs">
                {saveNotice}
              </div>
            )}
            {errorMsg && (
              <div role="alert" className="px-3 py-1.5 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
                {errorMsg}
              </div>
            )}
          </div>
        )}

        {aiSuggestion && (
          <div
            data-testid="ai-suggestion-panel"
            className="mx-3 mt-2 p-3 rounded border border-primary/40 bg-primary-container/20 space-y-2 shrink-0"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs font-semibold text-on-surface flex items-center gap-1.5">
                <span className="material-symbols-outlined text-[15px] text-primary">difference</span>
                AI Suggestion ({aiSuggestion.mode})
                {aiSuggestion.offline_fallback && (
                  <span className="dg-badge bg-status-review-bg text-on-status-review-bg text-[10px]">
                    offline fallback
                  </span>
                )}
              </div>
              <div className="flex gap-1.5">
                <button
                  type="button"
                  onClick={() => setAiSuggestion(null)}
                  className="dg-btn px-2 py-0.5 text-[11px]"
                >
                  Dismiss
                </button>
                <button
                  type="button"
                  data-testid="apply-ai-suggestion"
                  onClick={() => {
                    setContent(aiSuggestion.suggestion);
                    setAiSuggestion(null);
                    setSaveNotice("Applied AI suggestion. Review and click Save Topic to persist.");
                  }}
                  className="dg-btn-primary px-2 py-0.5 text-[11px]"
                >
                  Apply Suggestion
                </button>
              </div>
            </div>
            <p className="text-[11px] text-on-surface-muted">{aiSuggestion.rationale}</p>
            {aiSuggestion.issues?.length > 0 && (
              <ul className="space-y-0.5 text-[11px] text-status-review font-mono">
                {aiSuggestion.issues.map((iss, i) => (
                  <li key={i}>• [{iss.severity || "warn"}] {iss.message}</li>
                ))}
              </ul>
            )}
            <pre className="max-h-32 overflow-y-auto p-2 rounded border border-outline bg-surface-container font-mono text-[11px] text-on-surface">
              {aiSuggestion.diff || aiSuggestion.suggestion}
            </pre>
          </div>
        )}

        {/* Editor / Preview Split Area */}
        <div className="flex-1 min-h-0 flex overflow-hidden relative">
          {(viewMode === "edit" || viewMode === "split") && (
            <div className={`relative flex flex-col min-w-0 ${viewMode === "split" ? "w-1/2 border-r border-outline" : "w-full"}`}>
              <textarea
                ref={textareaRef}
                aria-label="Block editor content"
                data-testid="workbench-editor-textarea"
                value={loadingTopic ? "Loading topic..." : content}
                disabled={loadingTopic}
                onChange={handleEditorChange}
                onKeyDown={handleEditorKeyDown}
                spellCheck={false}
                placeholder='Start writing, or type "/" to open the block command menu...'
                className="flex-1 w-full p-4 bg-surface-container text-on-surface font-mono text-xs leading-relaxed resize-none focus:outline-none"
              />

              {/* Slash-Command Menu */}
              {slashOpen && (
                <div
                  role="menu"
                  aria-label="Slash commands"
                  data-testid="slash-command-menu"
                  className="absolute left-4 bottom-12 z-30 w-72 max-h-72 overflow-y-auto rounded-md border border-outline bg-surface shadow-2xl p-1"
                >
                  <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-on-surface-subtle border-b border-outline mb-1">
                    Insert Block {slashFilter ? `· /${slashFilter}` : ""}
                  </div>
                  {filteredSlashCommands.length === 0 ? (
                    <div className="px-2 py-2 text-xs text-on-surface-subtle">No matching blocks.</div>
                  ) : (
                    filteredSlashCommands.map((cmd, idx) => (
                      <button
                        key={cmd.id}
                        type="button"
                        role="menuitem"
                        data-command={cmd.id}
                        onClick={() => insertSlashCommand(cmd)}
                        className={`w-full text-left px-2 py-1.5 rounded flex items-start gap-2 transition-colors ${
                          idx === slashIndex
                            ? "bg-primary text-white"
                            : "text-on-surface hover:bg-surface-container-high"
                        }`}
                      >
                        <span className="material-symbols-outlined text-[16px] mt-0.5 shrink-0">
                          {cmd.icon}
                        </span>
                        <div className="min-w-0">
                          <div className="text-xs font-mono font-medium">{cmd.label}</div>
                          <div className={`text-[10px] truncate ${idx === slashIndex ? "text-white/80" : "text-on-surface-subtle"}`}>
                            {cmd.description}
                          </div>
                        </div>
                      </button>
                    ))
                  )}
                </div>
              )}
            </div>
          )}

          {(viewMode === "preview" || viewMode === "split") && (
            <div
              data-testid="workbench-preview"
              className={`overflow-y-auto p-5 bg-surface ${viewMode === "split" ? "w-1/2" : "w-full"}`}
            >
              <div className="text-[10px] font-mono uppercase tracking-wider text-on-surface-subtle mb-3">
                Live Preview · {editorFormat === "dita" ? "DITA XML" : "Markdown / MDX"}
              </div>
              <RenderedPreview content={content} format={editorFormat} />
            </div>
          )}
        </div>

        {/* Bottom "Was this page helpful?" Feedback Bar */}
        <div
          data-testid="page-feedback-widget"
          className="px-4 py-2 border-t border-outline bg-surface-container flex flex-wrap items-center justify-between gap-2 shrink-0"
        >
          {feedbackSent ? (
            <div className="text-xs text-status-active flex items-center gap-1.5">
              <span className="material-symbols-outlined text-[15px]">check_circle</span>
              Thanks for your feedback! Logged to Insights.
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-on-surface-muted font-medium">Was this page helpful?</span>
              <button
                type="button"
                aria-label="Yes, page was helpful"
                onClick={() => handleSubmitFeedback(true)}
                className={`dg-btn px-2 py-0.5 text-[11px] ${
                  feedbackChoice === "yes" ? "border-status-active text-status-active" : ""
                }`}
              >
                <span className="material-symbols-outlined text-[14px]">thumb_up</span>
                Yes
              </button>
              <button
                type="button"
                aria-label="No, page was not helpful"
                onClick={() => setFeedbackChoice("no")}
                className={`dg-btn px-2 py-0.5 text-[11px] ${
                  feedbackChoice === "no" ? "border-status-deprecated text-status-deprecated" : ""
                }`}
              >
                <span className="material-symbols-outlined text-[14px]">thumb_down</span>
                No
              </button>
              {feedbackChoice === "no" && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    handleSubmitFeedback(false, feedbackComment.trim() || "Needs improvement");
                  }}
                  className="flex items-center gap-1.5"
                >
                  <input
                    type="text"
                    aria-label="Feedback comment"
                    value={feedbackComment}
                    onChange={(e) => setFeedbackComment(e.target.value)}
                    placeholder="What was missing?"
                    className="dg-input h-7 w-52 text-[11px]"
                  />
                  <button type="submit" className="dg-btn-primary h-7 px-2 text-[11px]">
                    Send
                  </button>
                </form>
              )}
            </div>
          )}
          <span className="text-[10px] font-mono text-on-surface-subtle">
            Type <kbd className="px-1 border border-outline rounded">/</kbd> for blocks · <kbd className="px-1 border border-outline rounded">⌘I</kbd> Ask AI
          </span>
        </div>
      </div>
    </div>
  );
}
