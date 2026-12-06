# Audit activity

Track every schema edit, change application, RBAC approval, topic split/merge, and auto-fix event in an immutable SQLite audit trail.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/19-activity-log.png">
    <source src="../../assets/videos/17-feature-activity-log.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## View the activity log

1. Select **Activity Log** in the **Governance & V2** navigation section (or click **Open Log** from the topbar **Notifications** bell).
2. Inspect the chronological feed loaded from `GET /api/activity` showing **Timestamp**, **Action**, **Change ID**, **Actor**, **Approved**, **AI Suggestion**, and **Human Override** columns.

## Filter by user and action

1. Use the search and action filter controls at the top of **Activity Log** to isolate specific actors (for example, `alice` or `bob`) or action types (`apply_change`, `edit_topic`, `split_topic`, `approve_change`).
2. Expand event details to review exact affected file paths and counts before releasing changes.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/19-activity-log.png" alt="Activity Log audit trail table filtered by actor and action (1080p placeholder)">
  <figcaption>Activity Log audit trail (<code>./media/screenshots/19-activity-log.png</code>).</figcaption>
</figure>
