# Explore your doc graph

Search for any topic across your repository, inspect 1-hop or 2-hop dependency neighborhoods, and filter the React Flow canvas by edge or topic type.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/04-graph-explorer.png">
    <source src="../../assets/videos/01-feature-graph-explorer.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Search for a topic

1. Click the topbar search input or press `Ctrl+K` (`Cmd+K` on macOS) to open the quick-jump command palette.
2. Type part of a topic ID, title, or file path (for example, `install` or `admin-api.dita`).
3. Click the matching topic result to focus that node on the **Graph Explorer** canvas and open the **Topic Inspector**.

## View 1-hop neighbours

1. Click any topic or map node directly on the **Graph Explorer** canvas.
2. In the **Topic Inspector** drawer on the right, inspect **Incoming** and **Outgoing** dependencies grouped by edge type.
3. Click **2-hop** or **1-hop** in the canvas toolbar to expand or tighten neighborhood depth around the selected node, and click **View Content** to inspect or edit the underlying DITA XML.

## Filter by topic type

1. Use the **Filters** panel on the left side of **Graph Explorer**.
2. Filter by **Product**, **Version**, **Status** (`active`, `deprecated`), or toggle **Edge Types** (`INCLUDES`, `XREFS`, `CONREFS`, `KEYREFS`).
3. Click **Apply Filters** to update the graph (`GET /api/graph`) or **Reset** to restore the default view.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/04-graph-explorer.png" alt="Graph Explorer with filters rail, React Flow nodes, and Topic Inspector drawer (1080p placeholder)">
  <figcaption>Graph Explorer filtering and neighborhood inspection (<code>./media/screenshots/04-graph-explorer.png</code>).</figcaption>
</figure>
