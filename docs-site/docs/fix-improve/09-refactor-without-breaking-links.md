# Refactor without breaking links

Split oversized topics into focused subtopics or merge redundant topics into a single canonical topic while automatically updating every incoming `<xref>`, `@conref`, and `<topicref>`.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/09-refactor.png">
    <source src="../../assets/videos/06-feature-refactor.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Rename or split a topic

1. Select **Refactor** in the **Workbench** section of the left sidebar.
2. Under the **Split** mode, specify the **Source Topic** path and define target subtopic sections or new file paths.
3. Click **Preview Split** (`POST /api/split` with `dry_run: true`) to review every new file, updated map `<topicref>`, and rewritten inbound link.
4. Confirm approval and click **Apply Split** to commit the refactored topics and rewrite links safely via `lxml`.

## Move or merge a topic with link updates

1. Switch to **Merge** mode (or click **Prepare Merge** from **Duplicates**).
2. Select the **Canonical Target Topic** and one or more **Source Topics to Merge**.
3. Click **Preview Merge** (`POST /api/merge` with `dry_run: true`) to verify that all incoming `<xref>`, `<topicref>`, and `@conref` references redirect cleanly without leaving broken references.
4. Approve and apply the merge, then verify zero broken links in **Health**.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/09-refactor.png" alt="Refactor Split and Merge workflow previewing updated DITA links (1080p placeholder)">
  <figcaption>Refactor Split/Merge workspace (<code>./media/screenshots/09-refactor.png</code>).</figcaption>
</figure>
