# Check doc health

Monitor repository integrity with the Health dashboard to catch orphan topics, broken `<xref>` or `@conref` targets, unused keys, and DITA-OT warnings before merging.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/05-health.png">
    <source src="../../assets/videos/02-feature-health.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## View the health score

1. Select **Health** in the **Workbench** navigation section.
2. Wait for `GET /api/health` and `GET /api/builds` to populate the four summary KPI cards: **Orphan Topics**, **Broken Links**, **Unused Keys**, and **Duplicates**.
3. Review the **Build Warnings** panel for recent DITA-OT build statuses (`success`, `warning`, `failed`, or `skipped`).

## Find broken links

1. Scroll to or select the **Broken Links** breakdown on the **Health** page.
2. Inspect each broken `<xref>`, missing `@conref` element ID, undefined `@keyref`, or deprecated topic referenced in an active map along with its file path and line number.
3. Click a topic path to jump to it in **Graph Explorer** or remediate high-confidence links in **Auto-Fix**.

## Find orphan topics

1. Inspect the **Orphans List** table showing `.dita` files not reachable from any active map `INCLUDES` edge.
2. Click **Suggest Placement** on any orphan row to open **Placement** with that topic prefilled.
3. Alternatively, check the **Semantic Duplicates** section on the same page to merge redundant orphan content.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/05-health.png" alt="Health dashboard KPI cards, broken links, and orphan topics list (4K UHD screenshot)">
  <figcaption>DocGraph Health dashboard (<code>./media/screenshots/05-health.png</code>).</figcaption>
</figure>
