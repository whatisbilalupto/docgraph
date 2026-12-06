# Compare visual output

Detect layout regressions in rendered HTML5 documentation by saving PNG baselines per topic and viewport, computing pixel diff scores, and approving intentional visual updates.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/07-visual-diff.png">
    <source src="../../assets/videos/04-feature-visual-diff.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Create a visual baseline

1. Select **Visual Diff** in the **V3 Governance** navigation section (or browse to `/diff`).
2. Under **Save Visual Baseline**, enter the **Topic ID** (for example, `install-v3`), keep or adjust the **Viewport** (`1280x800`), and provide the **Baseline PNG path** (or HTML output path when Playwright is enabled).
3. Click **Save Baseline** to persist the reference image in SQLite `visual_baselines` (`POST /api/diff/baseline`).

## Compare against a baseline

1. In the **Compare Current Render** card, enter the **Current PNG path** matching the same **Topic ID** and **Viewport**.
2. Set the **Threshold** (default `0.1`, meaning `diff_pixels / total_pixels <= 0.1` passes).
3. Click **Run Visual Diff** to invoke `POST /api/diff/compare` and generate a `.diff.png` highlight overlay alongside the pixel diff score.

## Approve a visual diff

1. Inspect the **Baselines & Diff Results** table (`GET /api/diff/results`) to review `Diff Score`, pixel count, and `Passed` / `Changed` status badges.
2. When an intentional styling or content change triggers a `Changed` badge, click **Approve Diff** on that row (`POST /api/diff/approve`).
3. Confirm the approval badge updates to `Approved (human)`.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/07-visual-diff.png" alt="Visual Diff dashboard showing baseline save form, pixel diff score, and approve button (4K UHD screenshot)">
  <figcaption>Visual Diff comparison and approval view (<code>./media/screenshots/07-visual-diff.png</code>).</figcaption>
</figure>
