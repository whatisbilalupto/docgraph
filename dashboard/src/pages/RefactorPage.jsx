import React, { useEffect, useState } from "react";
import { apiPostJson } from "../api.js";

const DEFAULT_SECTIONS = [
  "sec-1",
  "sec-2",
  "sec-3",
  "sec-4",
  "sec-5",
  "sec-6",
  "sec-7",
  "sec-8",
  "sec-9",
  "sec-10",
];

export default function RefactorPage({ initialMergePlan = null, onOpenTopic }) {
  const [tab, setTab] = useState(initialMergePlan ? "merge" : "split");

  // Split state
  const [sourceTopic, setSourceTopic] = useState("huge-topic.dita");
  const [groupASections, setGroupASections] = useState(new Set(["sec-1", "sec-2", "sec-3", "sec-4", "sec-5"]));
  const [titleA, setTitleA] = useState("Cluster Prerequisites & Setup");
  const [titleB, setTitleB] = useState("Cluster Tuning & Verification");
  const [splitPreview, setSplitPreview] = useState(null);

  // Merge state
  const [canonicalTopic, setCanonicalTopic] = useState(
    initialMergePlan?.canonical_topic || "install-k8s.dita"
  );
  const [deprecatedText, setDeprecatedText] = useState(
    (initialMergePlan?.deprecated_topics || ["install-k8s-old.dita", "install-k8s-v2.dita"]).join("\n")
  );
  const [mergePreview, setMergePreview] = useState(null);

  const [role, setRole] = useState("lead");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (initialMergePlan) {
      setTab("merge");
      if (initialMergePlan.canonical_topic) setCanonicalTopic(initialMergePlan.canonical_topic);
      if (initialMergePlan.deprecated_topics) {
        setDeprecatedText(initialMergePlan.deprecated_topics.join("\n"));
      }
    }
  }, [initialMergePlan]);

  const toggleSectionA = (secId) => {
    setGroupASections((prev) => {
      const next = new Set(prev);
      if (next.has(secId)) next.delete(secId);
      else next.add(secId);
      return next;
    });
  };

  const buildSplitPlanPayload = (approve) => {
    const elemsA = DEFAULT_SECTIONS.filter((s) => groupASections.has(s));
    const elemsB = DEFAULT_SECTIONS.filter((s) => !groupASections.has(s));
    return {
      source_topic: sourceTopic,
      plan: {
        source_topic: sourceTopic,
        new_topic_1: { title: titleA, elements: elemsA },
        new_topic_2: { title: titleB, elements: elemsB },
      },
      dry_run: !approve,
      approval: approve,
      role,
    };
  };

  const runSplit = async (approve) => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const res = await apiPostJson("/split", buildSplitPlanPayload(approve));
      setSplitPreview(res);
      setNotice(
        approve
          ? "Split approved and executed safely on PR branch."
          : "Split preview generated (dry-run, zero files changed)."
      );
    } catch (err) {
      setError(err.message || "Split operation failed");
    } finally {
      setLoading(false);
    }
  };

  const buildMergePayload = (approve) => ({
    plan: {
      canonical_topic: canonicalTopic,
      deprecated_topics: deprecatedText
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean),
      redirect: true,
    },
    dry_run: !approve,
    approval: approve,
    role,
  });

  const runMerge = async (approve) => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const res = await apiPostJson("/merge", buildMergePayload(approve));
      setMergePreview(res);
      setNotice(
        approve
          ? "Merge approved and executed safely on PR branch."
          : "Merge preview generated (dry-run, zero files changed)."
      );
    } catch (err) {
      setError(err.message || "Merge operation blocked");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      {error && (
        <div className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {error}
        </div>
      )}
      {notice && (
        <div className="px-3 py-2 rounded border border-status-active/40 bg-status-active-bg text-on-status-active-bg text-xs">
          {notice}
        </div>
      )}

      {/* Sub-tabs & Role */}
      <div className="dg-card flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "split"}
            onClick={() => setTab("split")}
            className={tab === "split" ? "dg-btn-primary" : "dg-btn"}
          >
            Split Topic
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "merge"}
            onClick={() => setTab("merge")}
            className={tab === "merge" ? "dg-btn-primary" : "dg-btn"}
          >
            Merge Topics
          </button>
        </div>

        <select value={role} onChange={(e) => setRole(e.target.value)} className="dg-select font-mono">
          <option value="lead">Role: lead (required)</option>
          <option value="admin">Role: admin</option>
          <option value="writer">Role: writer (blocked)</option>
        </select>
      </div>

      {tab === "split" ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <section className="dg-card space-y-3">
            <h2 className="text-sm font-semibold text-on-surface">Source Topic &amp; Sections</h2>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                Source Topic Path
              </span>
              <input
                type="text"
                value={sourceTopic}
                onChange={(e) => setSourceTopic(e.target.value)}
                className="dg-input font-mono"
              />
            </label>
            <div className="text-[11px] font-medium text-on-surface-muted">
              Checked → New Topic A · Unchecked → New Topic B
            </div>
            <div className="grid grid-cols-2 gap-2">
              {DEFAULT_SECTIONS.map((sec) => (
                <label
                  key={sec}
                  className="flex items-center gap-2 p-2 rounded bg-surface-container border border-outline text-xs font-mono cursor-pointer"
                >
                  <input
                    type="checkbox"
                    checked={groupASections.has(sec)}
                    onChange={() => toggleSectionA(sec)}
                    className="rounded border-outline text-primary"
                  />
                  {sec}
                </label>
              ))}
            </div>
          </section>

          <section className="dg-card space-y-3">
            <h2 className="text-sm font-semibold text-on-surface">New Split Targets</h2>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                New Topic 1 Title
              </span>
              <input
                type="text"
                value={titleA}
                onChange={(e) => setTitleA(e.target.value)}
                className="dg-input"
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                New Topic 2 Title
              </span>
              <input
                type="text"
                value={titleB}
                onChange={(e) => setTitleB(e.target.value)}
                className="dg-input"
              />
            </label>
            <div className="flex gap-2 pt-2">
              <button type="button" onClick={() => runSplit(false)} disabled={loading} className="dg-btn">
                Preview Split
              </button>
              <button
                type="button"
                onClick={() => runSplit(true)}
                disabled={loading}
                className="dg-btn-primary"
              >
                Approve Split
              </button>
            </div>
            {splitPreview && (
              <pre className="p-2.5 rounded bg-surface-container border border-outline font-mono text-[11px] max-h-48 overflow-auto">
                {JSON.stringify(splitPreview, null, 2)}
              </pre>
            )}
          </section>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <section className="dg-card space-y-3">
            <h2 className="text-sm font-semibold text-on-surface">Canonical Topic</h2>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                Canonical Topic (keeps ID &amp; prolog)
              </span>
              <input
                type="text"
                value={canonicalTopic}
                onChange={(e) => setCanonicalTopic(e.target.value)}
                className="dg-input font-mono"
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                Deprecated Topics (one per line)
              </span>
              <textarea
                rows={4}
                value={deprecatedText}
                onChange={(e) => setDeprecatedText(e.target.value)}
                className="dg-input font-mono"
              />
            </label>
            <div className="flex gap-2">
              <button type="button" onClick={() => runMerge(false)} disabled={loading} className="dg-btn">
                Preview Merge
              </button>
              <button
                type="button"
                onClick={() => runMerge(true)}
                disabled={loading}
                className="dg-btn-primary"
              >
                Approve Merge
              </button>
            </div>
          </section>

          <section className="dg-card space-y-2">
            <h2 className="text-sm font-semibold text-on-surface">Merge Verification Preview</h2>
            {mergePreview ? (
              <pre className="p-2.5 rounded bg-surface-container border border-outline font-mono text-[11px] max-h-64 overflow-auto">
                {JSON.stringify(mergePreview, null, 2)}
              </pre>
            ) : (
              <div className="text-xs text-on-surface-subtle">
                Click Preview Merge to check xrefs, keyrefs, and blocking conref element IDs.
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
