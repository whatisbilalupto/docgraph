# Fix topic placement

Place new or orphaned DITA topics into compatible DITA maps and validate map hierarchy before committing changes.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/08-placement.png">
    <source src="../../assets/videos/05-feature-placement.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Move a topic

1. Select **Placement** in the **Workbench** section of the left sidebar (or click **Suggest Placement** from **Health**).
2. Enter the **Topic Path**, select a matching **Product** and **Version**, or upload a draft `.dita` file for analysis via `POST /api/placement/upload`.
3. Click **Get Suggestions** (`GET /api/placement`) to rank compatible DITA maps and parent `<topicref>` anchor nodes by structural and keyword similarity.
4. Click **Insert Topicref (Preview)** or approve insertion to insert `<topicref href="..."/>` into the selected `.ditamap` (`POST /api/placement/insert`).

## Validate hierarchy

1. Review the suggested insertion parent node and XML preview diff before confirming approval.
2. Run `docgraph validate` or open **Health** to confirm the topic disappears from **Orphans List** and the map parses with zero errors.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/08-placement.png" alt="Placement suggestion UI ranking compatible DITA maps (4K UHD screenshot)">
  <figcaption>Topic Placement suggestions (<code>./media/screenshots/08-placement.png</code>).</figcaption>
</figure>
