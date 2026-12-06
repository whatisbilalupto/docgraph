# Understand the DocGraph knowledge graph

Use DocGraph to map your DITA topics, maps, key definitions, and cross-references before editing or publishing documentation.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/01-graph-explorer-full.png">
    <source src="../../assets/videos/00-marketing-overview.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Understand core architecture

DocGraph parses DITA XML with a hardened `lxml` parser and stores nodes and edges in an embedded SQLite database (`.docgraph/docgraph.db`).

1. **DITA Parser** extracts `<topic>`, `<task>`, `<concept>`, `<reference>`, `<map>`, `<bookmap>`, `<subjectScheme>`, `<xref>`, `@conref`, and `@keyref` links without network access.
2. **Graph Store** indexes nodes (`topics`, `maps`, `keys`) and directed edges (`INCLUDES`, `XREFS`, `CONREFS`, `KEYREFS`) in SQLite for fast multi-hop traversal.
3. **Impact & Governance Engines** calculate transitive blast radius, evaluate `.ditaval` profiles, validate `subjectScheme` taxonomies, and enforce human-in-the-loop approval before mutating files.

## Screenshot reference

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/01-graph-explorer-full.png" alt="GraphExplorer full graph view showing DITA topic nodes and dependency edges (4K UHD screenshot)">
  <figcaption>GraphExplorer full dependency graph (<code>./media/screenshots/01-graph-explorer-full.png</code>).</figcaption>
</figure>

## Explore what you can automate

1. Open **Graph Explorer** in the left sidebar to inspect topic topology and 1-hop or 2-hop neighbors.
2. Switch to **Changes** or **DITAVAL** to preview impact across product deliverables before applying edits.
3. Use **Auto-Fix**, **Atomic TXN**, **Visual Diff**, **Smart Review**, and **GraphRAG** from the **V3 Governance** navigation group to maintain repository quality continuously.
