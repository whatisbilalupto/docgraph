import React, { useEffect, useState } from "react";
import {
  acquireCollabLock,
  addCollabComment,
  getCollabPresence,
  listCollabComments,
  releaseCollabLock,
  resolveCollabComment,
} from "../api.js";

export default function CollabPage() {
  const [topicFilter, setTopicFilter] = useState("");
  const [comments, setComments] = useState([]);
  const [presence, setPresence] = useState([]);
  const [commentTopic, setCommentTopic] = useState("");
  const [anchor, setAnchor] = useState("");
  const [author, setAuthor] = useState("alice");
  const [body, setBody] = useState("");
  const [lockTopic, setLockTopic] = useState("");
  const [lockUser, setLockUser] = useState("alice");
  const [lockState, setLockState] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const loadCollab = async (overrideFilter) => {
    setLoading(true);
    setError("");
    const tf = overrideFilter !== undefined ? overrideFilter : topicFilter;
    try {
      const [cRes, pRes] = await Promise.all([
        listCollabComments(tf.trim() ? { topic_id: tf.trim() } : {}),
        getCollabPresence(tf.trim() ? { topic_id: tf.trim() } : {}),
      ]);
      setComments(cRes.comments || []);
      setPresence(pRes.presence || []);
    } catch (err) {
      setError(err.message || "Failed to load collaboration data.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadCollab("");
  }, []);

  const handleAddComment = async (e) => {
    e.preventDefault();
    const tid = (commentTopic || topicFilter).trim();
    if (!tid || !author.trim() || !body.trim()) return;
    setBusy(true);
    setError("");
    try {
      await addCollabComment({
        topic_id: tid,
        anchor: anchor.trim(),
        author: author.trim(),
        body: body.trim(),
      });
      setBody("");
      setAnchor("");
      await loadCollab();
    } catch (err) {
      setError(err.message || "Failed to add comment.");
    } finally {
      setBusy(false);
    }
  };

  const handleResolve = async (commentId) => {
    setBusy(true);
    setError("");
    try {
      await resolveCollabComment({ comment_id: commentId, resolved_by: author.trim() || "human" });
      await loadCollab();
    } catch (err) {
      setError(err.message || "Failed to resolve comment.");
    } finally {
      setBusy(false);
    }
  };

  const handleCheckIn = async () => {
    const tid = (lockTopic || topicFilter).trim();
    const usr = lockUser.trim();
    if (!tid || !usr) return;
    setBusy(true);
    setError("");
    try {
      const res = await getCollabPresence({ topic_id: tid, user: usr, status: "editing" });
      setPresence(res.presence || []);
    } catch (err) {
      setError(err.message || "Failed to update presence.");
    } finally {
      setBusy(false);
    }
  };

  const handleLock = async () => {
    const tid = (lockTopic || topicFilter).trim();
    if (!tid || !lockUser.trim()) return;
    setBusy(true);
    setError("");
    try {
      const res = await acquireCollabLock({ topic_id: tid, user: lockUser.trim(), ttl_seconds: 900 });
      setLockState(res);
    } catch (err) {
      if (err.data) setLockState(err.data);
      setError(err.message || "Failed to acquire lock.");
    } finally {
      setBusy(false);
    }
  };

  const handleUnlock = async () => {
    const tid = (lockTopic || topicFilter).trim();
    if (!tid) return;
    setBusy(true);
    setError("");
    try {
      const res = await releaseCollabLock({ topic_id: tid, user: lockUser.trim() || undefined });
      setLockState({ ...res, locked: false });
    } catch (err) {
      setError(err.message || "Failed to release lock.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-on-surface">Collaboration &amp; Review</h2>
          <p className="text-sm text-on-surface-muted">
            Anchor review comments to DITA elements, inspect live presence, and coordinate 15-minute topic edit locks.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={topicFilter}
            onChange={(e) => setTopicFilter(e.target.value)}
            placeholder="Filter by topic ID..."
            className="rounded border border-border-hairline bg-white px-3 py-1.5 text-xs font-mono"
          />
          <button
            type="button"
            onClick={() => loadCollab()}
            className="px-3 py-1.5 rounded bg-slate-900 text-white text-xs font-medium hover:bg-slate-800"
          >
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="bg-surface border border-border-hairline rounded-lg p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
            Active Presence ({presence.length})
          </span>
          {presence.length === 0 ? (
            <span className="text-xs text-on-surface-muted">No active editors on this scope.</span>
          ) : (
            presence.map((p) => (
              <span
                key={`${p.topic_id}-${p.user}`}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-xs text-emerald-800"
              >
                <span className="w-2 h-2 rounded-full bg-emerald-500" />
                <span className="font-medium">{p.user}</span>
                <span className="font-mono text-[11px] text-emerald-700">
                  {p.topic_id} ({p.status})
                </span>
              </span>
            ))
          )}
        </div>
        <button
          type="button"
          onClick={handleCheckIn}
          disabled={busy || !(lockTopic || topicFilter).trim() || !lockUser.trim()}
          className="px-2.5 py-1 rounded border border-border-hairline bg-white text-xs font-medium hover:bg-slate-50 disabled:opacity-50"
        >
          Broadcast Presence
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-6">
          <div className="bg-surface border border-border-hairline rounded-lg p-5 space-y-3">
            <h3 className="text-sm font-semibold text-on-surface">
              Topic Review Comments ({comments.length})
            </h3>
            {loading ? (
              <p className="text-xs text-on-surface-muted">Loading comments...</p>
            ) : comments.length === 0 ? (
              <p className="text-xs text-on-surface-muted">No comments posted for this filter yet.</p>
            ) : (
              <div className="space-y-3">
                {comments.map((c) => (
                  <div
                    key={c.id}
                    className="rounded border border-border-hairline bg-white p-3.5 space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-semibold text-on-surface">{c.author}</span>
                        <span className="font-mono text-[11px] text-on-surface-muted">
                          {c.topic_id}
                        </span>
                        {c.anchor && (
                          <span className="px-1.5 py-0.5 rounded bg-slate-100 font-mono text-[11px] text-slate-700">
                            #{c.anchor}
                          </span>
                        )}
                      </div>
                      {c.resolved ? (
                        <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 font-medium text-[11px]">
                          Resolved
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => handleResolve(c.id)}
                          disabled={busy}
                          className="px-2 py-0.5 rounded bg-primary/10 text-primary font-medium text-[11px] hover:bg-primary/20"
                        >
                          Resolve
                        </button>
                      )}
                    </div>
                    <p className="text-xs text-on-surface">{c.body}</p>
                  </div>
                ))}
              </div>
            )}
          </div>

          <form
            onSubmit={handleAddComment}
            className="bg-surface border border-border-hairline rounded-lg p-5 space-y-3"
          >
            <h3 className="text-sm font-semibold text-on-surface">Add Review Comment</h3>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <input
                type="text"
                value={commentTopic}
                onChange={(e) => setCommentTopic(e.target.value)}
                placeholder={topicFilter || "Topic ID"}
                className="rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
              />
              <input
                type="text"
                value={anchor}
                onChange={(e) => setAnchor(e.target.value)}
                placeholder="Element anchor (optional)"
                className="rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
              />
              <input
                type="text"
                value={author}
                onChange={(e) => setAuthor(e.target.value)}
                placeholder="Author"
                className="rounded border border-border-hairline bg-white px-3 py-2 text-xs"
              />
            </div>
            <textarea
              rows={2}
              value={body}
              onChange={(e) => setBody(e.target.value)}
              placeholder="Write your DITA review note..."
              className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs"
            />
            <button
              type="submit"
              disabled={busy || !(commentTopic || topicFilter).trim() || !body.trim()}
              className="px-3.5 py-2 rounded bg-primary text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
            >
              Post Comment
            </button>
          </form>
        </div>

        <div className="bg-surface border border-border-hairline rounded-lg p-5 space-y-4 h-fit">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-on-surface">Edit Lock Manager</h3>
            <span className="px-2 py-0.5 rounded bg-slate-100 font-mono text-[11px] text-slate-700">
              15m TTL
            </span>
          </div>
          <div className="space-y-3">
            <input
              type="text"
              value={lockTopic}
              onChange={(e) => setLockTopic(e.target.value)}
              placeholder={topicFilter || "Topic ID to lock"}
              className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
            />
            <input
              type="text"
              value={lockUser}
              onChange={(e) => setLockUser(e.target.value)}
              placeholder="User"
              className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs"
            />
            <div className="flex gap-2">
              <button
                type="button"
                onClick={handleLock}
                disabled={busy || !(lockTopic || topicFilter).trim() || !lockUser.trim()}
                className="flex-1 px-3 py-2 rounded bg-primary text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
              >
                Acquire Lock
              </button>
              <button
                type="button"
                onClick={handleUnlock}
                disabled={busy || !(lockTopic || topicFilter).trim()}
                className="flex-1 px-3 py-2 rounded border border-border-hairline bg-white text-xs font-medium hover:bg-slate-50 disabled:opacity-50"
              >
                Unlock
              </button>
            </div>
          </div>

          {lockState && (
            <div
              className={`rounded border p-3 text-xs space-y-1 ${
                lockState.acquired
                  ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                  : lockState.conflict
                  ? "border-red-200 bg-red-50 text-red-800"
                  : "border-border-hairline bg-white text-on-surface"
              }`}
            >
              <div className="font-semibold">
                {lockState.acquired
                  ? `Locked by ${lockState.owner}`
                  : lockState.conflict || (lockState.released ? "Lock released" : "Unlocked")}
              </div>
              {lockState.expires_at && (
                <div className="font-mono text-[11px]">Expires: {lockState.expires_at}</div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
