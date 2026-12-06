# Find and merge duplicates

Identify semantically or lexically overlapping DITA topics and consolidate them into one authoritative topic without losing inbound links.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/10-duplicates.png">
    <source src="../../assets/videos/07-feature-duplicates.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## View duplicate topics

1. Select **Duplicates** in the **Workbench** section of the left sidebar.
2. Wait for `GET /api/duplicates` to score topic pairs (using Ollama vector cosine embeddings when available, or automatic lexical similarity fallback offline).
3. Adjust the **Mode** (`semantic` or `lexical`) and **Threshold** slider (for example, `0.85`) to focus on high-overlap pairs.
4. Click **Re-index Embeddings** if new topics were added while local Ollama embeddings were enabled.

## Merge duplicates

1. Locate a redundant pair in the **Duplicate Pairs** table and review both titles and file paths.
2. Click **Open in Graph** to inspect inbound references or click **Prepare Merge** to send the pair straight to **Refactor**.
3. Preview the merge plan and apply the canonical consolidation after review.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/10-duplicates.png" alt="Semantic Duplicates comparison table with similarity scores (1080p placeholder)">
  <figcaption>Duplicates detection view (<code>./media/screenshots/10-duplicates.png</code>).</figcaption>
</figure>
