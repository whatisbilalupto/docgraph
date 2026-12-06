# Run a Smart Review

Evaluate documentation clarity, freshness, lexical duplication, and actionable repair items completely offline without external AI APIs.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/13-smart-review.png">
    <source src="../../assets/videos/13-feature-smart-review.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Check readability

1. Select **Smart Review** in the **V3 Governance** navigation section (or navigate to `/review`).
2. Set the **Readability Min** threshold (default `50`) and click **Refresh Analysis**.
3. Open the **Readability** tab (`GET /api/review/readability`) to view pure-Python **Reading Ease** and **Grade Level** scores for every DITA topic alongside word counts.

## Find stale content

1. Adjust **Stale Days** (default `180`) in the filter toolbar and click **Refresh Analysis**.
2. Open the **Stale Topics** tab (`GET /api/review/stale`) to inspect topics whose `<prolog><critdates><revised>` or file modification date exceeds your threshold.
3. Also review the **Duplicates** tab (`GET /api/review/duplicates`) for `difflib` overlap pairs above the **Dup Threshold** (`0.8`).

## Review suggestions

1. Open the **Suggestions** tab (`GET /api/review/suggestions`).
2. Filter visually across `broken_link`, `stale`, and `readability` recommendations and follow each item's suggested remediation step.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/13-smart-review.png" alt="Smart Review KPI summary cards and Suggestions/Readability tabs (4K UHD screenshot)">
  <figcaption>Smart Review quality insights (<code>./media/screenshots/13-smart-review.png</code>).</figcaption>
</figure>
