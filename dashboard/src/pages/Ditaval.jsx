import React, { useEffect, useState } from "react";
import {
  listDitavalProfiles,
  parseDitaval,
  runProfileHealth,
  validateTaxonomy,
} from "../api.js";

export default function Ditaval() {
  const [profiles, setProfiles] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [filePath, setFilePath] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [healthData, setHealthData] = useState(null);
  const [taxonomyData, setTaxonomyData] = useState(null);

  const loadProfiles = async () => {
    setLoading(true);
    setError("");
    try {
      const list = await listDitavalProfiles(1);
      setProfiles(Array.isArray(list) ? list : []);
      if (Array.isArray(list) && list.length > 0 && !selectedId) {
        setSelectedId(list[0].id);
      }
    } catch (err) {
      setError(err.message || "Failed to load DITAVAL profiles.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadProfiles();
  }, []);

  const handleParse = async (e) => {
    e.preventDefault();
    if (!filePath.trim()) return;
    setBusy(true);
    setError("");
    try {
      const res = await parseDitaval(1, filePath.trim());
      setFilePath("");
      await loadProfiles();
      if (res?.profile_id) {
        setSelectedId(res.profile_id);
      }
    } catch (err) {
      setError(err.message || "Failed to parse DITAVAL file.");
    } finally {
      setBusy(false);
    }
  };

  const handleProfileHealth = async (id) => {
    if (!id) return;
    setBusy(true);
    setError("");
    try {
      const res = await runProfileHealth(id);
      setHealthData(res);
    } catch (err) {
      setError(err.message || "Failed to evaluate profile health.");
    } finally {
      setBusy(false);
    }
  };

  const handleTaxonomy = async () => {
    setBusy(true);
    setError("");
    try {
      const res = await validateTaxonomy(1);
      setTaxonomyData(res);
    } catch (err) {
      setError(err.message || "Failed to validate taxonomy.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-on-surface">
            Conditional Processing (DITAVAL) &amp; Taxonomy
          </h2>
          <p className="text-sm text-on-surface-muted">
            Register `.ditaval` deliverable profiles, detect profile-only broken links, and validate `subjectScheme` attributes.
          </p>
        </div>
        <button
          type="button"
          onClick={handleTaxonomy}
          disabled={busy}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded bg-primary text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
        >
          <span className="material-symbols-outlined text-[16px]">verified</span>
          Validate Taxonomy
        </button>
      </div>

      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="bg-surface border border-border-hairline rounded-lg p-5 space-y-4">
          <h3 className="text-sm font-semibold text-on-surface">Register DITAVAL Profile</h3>
          <form onSubmit={handleParse} className="space-y-3">
            <div>
              <label className="block text-xs font-medium text-on-surface-muted mb-1">
                Repo-relative `.ditaval` path
              </label>
              <input
                type="text"
                value={filePath}
                onChange={(e) => setFilePath(e.target.value)}
                placeholder="profiles/cloud-starter.ditaval"
                className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-sm text-on-surface focus:outline-none focus:border-primary"
              />
            </div>
            <button
              type="submit"
              disabled={busy || !filePath.trim()}
              className="w-full px-3 py-2 rounded bg-slate-900 text-white text-xs font-medium hover:bg-slate-800 disabled:opacity-50"
            >
              Parse &amp; Save Profile
            </button>
          </form>

          <div className="pt-3 border-t border-border-hairline">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted mb-2">
              Saved Profiles ({profiles.length})
            </h4>
            {loading ? (
              <p className="text-xs text-on-surface-muted">Loading profiles...</p>
            ) : profiles.length === 0 ? (
              <p className="text-xs text-on-surface-muted">No DITAVAL profiles saved yet.</p>
            ) : (
              <div className="space-y-2">
                {profiles.map((p) => (
                  <div
                    key={p.id}
                    className={`p-3 rounded border text-xs cursor-pointer transition-colors ${
                      selectedId === p.id
                        ? "border-primary bg-indigo-50/60"
                        : "border-border-hairline bg-white hover:bg-slate-50"
                    }`}
                    onClick={() => setSelectedId(p.id)}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-on-surface">{p.name}</span>
                      <span className="font-mono text-[11px] text-on-surface-muted">#{p.id}</span>
                    </div>
                    <div className="font-mono text-[11px] text-on-surface-muted truncate mt-0.5">
                      {p.file_path}
                    </div>
                    <button
                      type="button"
                      onClick={(ev) => {
                        ev.stopPropagation();
                        setSelectedId(p.id);
                        handleProfileHealth(p.id);
                      }}
                      className="mt-2 px-2 py-1 rounded bg-primary/10 text-primary font-medium hover:bg-primary/20"
                    >
                      Run Deliverable Health Check
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="lg:col-span-2 space-y-6">
          <div className="bg-surface border border-border-hairline rounded-lg p-5">
            <h3 className="text-sm font-semibold text-on-surface mb-3">
              Deliverable Link Health
            </h3>
            {!healthData ? (
              <p className="text-sm text-on-surface-muted">
                Select a profile and click &ldquo;Run Deliverable Health Check&rdquo; to inspect profile-specific broken links.
              </p>
            ) : (
              <div className="space-y-4">
                <div className="grid grid-cols-3 gap-3">
                  <div className="rounded border border-border-hairline p-3 bg-white">
                    <div className="text-xs text-on-surface-muted">Global Broken</div>
                    <div className="text-xl font-semibold tabular-nums">
                      {(healthData.broken_links_global || []).length}
                    </div>
                  </div>
                  <div className="rounded border border-border-hairline p-3 bg-white">
                    <div className="text-xs text-on-surface-muted">In Profile</div>
                    <div className="text-xl font-semibold tabular-nums">
                      {(healthData.broken_links_in_profile || []).length}
                    </div>
                  </div>
                  <div className="rounded border border-amber-200 p-3 bg-amber-50">
                    <div className="text-xs text-amber-800">Broken Only In Profile</div>
                    <div className="text-xl font-semibold text-amber-900 tabular-nums">
                      {(healthData.broken_only_in_profile || []).length}
                    </div>
                  </div>
                </div>
                {(healthData.broken_only_in_profile || []).length > 0 && (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs border-collapse">
                      <thead>
                        <tr className="border-b border-border-hairline text-on-surface-muted">
                          <th className="py-2 pr-3">File</th>
                          <th className="py-2 pr-3">Target</th>
                          <th className="py-2">Message</th>
                        </tr>
                      </thead>
                      <tbody>
                        {healthData.broken_only_in_profile.map((b, idx) => (
                          <tr key={`${b.file_path}-${idx}`} className="border-b border-border-hairline/60">
                            <td className="py-2 pr-3 font-mono">{b.file_path}:{b.line}</td>
                            <td className="py-2 pr-3 font-mono text-amber-700">{b.target}</td>
                            <td className="py-2 text-on-surface">{b.message}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="bg-surface border border-border-hairline rounded-lg p-5">
            <h3 className="text-sm font-semibold text-on-surface mb-3">
              SubjectScheme Taxonomy Validation
            </h3>
            {!taxonomyData ? (
              <p className="text-sm text-on-surface-muted">
                Click &ldquo;Validate Taxonomy&rdquo; to verify attribute values across repository topics.
              </p>
            ) : (taxonomyData.violations || []).length === 0 ? (
              <div className="rounded border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800">
                Taxonomy valid across {taxonomyData.topics_checked} topic(s) and {taxonomyData.schemes_checked} scheme attribute(s).
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-border-hairline text-on-surface-muted">
                      <th className="py-2 pr-3">Topic</th>
                      <th className="py-2 pr-3">Attribute</th>
                      <th className="py-2 pr-3">Invalid Value</th>
                      <th className="py-2">Suggestion</th>
                    </tr>
                  </thead>
                  <tbody>
                    {taxonomyData.violations.map((v, idx) => (
                      <tr key={`${v.topic_id}-${v.value}-${idx}`} className="border-b border-border-hairline/60">
                        <td className="py-2 pr-3 font-mono">{v.topic_id}</td>
                        <td className="py-2 pr-3 font-mono">@{v.attribute}</td>
                        <td className="py-2 pr-3 font-mono text-red-600">{v.value}</td>
                        <td className="py-2 font-mono text-emerald-700">{v.suggestion || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
