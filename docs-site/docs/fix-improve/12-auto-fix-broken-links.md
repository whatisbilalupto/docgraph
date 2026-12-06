# Auto-fix broken links

Repair typoed DITA `<xref>` or `@conref` targets and normalize XML structure using strict confidence gating so risky edits stay suggestion-only.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/12-autofix.png">
    <source src="../../assets/videos/09-feature-autofix.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Preview an auto-fix

1. Select **Auto-Fix** in the **V3 Governance** navigation section (or navigate to `/autofix`).
2. Enter the **Topic File Path**, optional **Broken Href / Conref**, **Confidence Threshold** (default `0.85`), and **Actor**.
3. Keep **Normalize whitespace, heading hierarchy & empty elements via lxml** checked if you also want formatting cleanup.
4. Click **Preview Fix** (`POST /api/autofix/preview`) to inspect the suggested target path, `difflib` confidence score, and normalization counts without modifying files or the database.

## Apply an auto-fix

1. Confirm that the preview reports a confidence score `&gt;= 0.85` (low-confidence candidates automatically stay `suggestion_only` and refuse mutation).
2. Click **Apply Safe Fix** (`POST /api/autofix/apply`) to rewrite matching XML attributes safely via `lxml` and record an audit row.

## View auto-fix history

1. Review the **Audited Auto-Fix History** table (`GET /api/autofix/history`) below the governance form.
2. Inspect each logged mutation's `File Path`, `Original -> Fixed` transition, `Confidence`, `Actor`, and `Status`.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/12-autofix.png" alt="Auto-Fix Governance view with preview confidence gate and audit table (4K UHD screenshot)">
  <figcaption>Auto-Fix Governance workspace (<code>./media/screenshots/12-autofix.png</code>).</figcaption>
</figure>
