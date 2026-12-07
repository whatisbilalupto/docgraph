# Ask your docs with GraphRAG

Index DITA topic prose into SQLite FTS5, retrieve ranked topics with 1-hop graph neighbors, and answer questions with strictly extractive citations.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/15-graphrag.png">
    <source src="../../assets/videos/12-feature-graphrag.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Index your docs

1. Select **GraphRAG** in the **V3 Governance** navigation section (or navigate to `/rag`).
2. Click **Rebuild RAG Index** (`POST /api/rag/index`) to index every topic's `<title>` and `<body>` text into SQLite `rag_fts` (with automatic `LIKE` fallback when FTS5 is disabled).
3. Verify the status badge in the top-right displays `FTS5` and the count of indexed topics.

## Search your docs

1. Enter keywords in the query box (and optionally scope by **Product**, **Version**, or **Top-K**).
2. Click **Search Graph** (`GET /api/rag/search`) to inspect matching topics, snippets, and 1-hop neighbor counts (`INCLUDES`, `XREFS`, `CONREFS`) retrieved from SQLite `edges`.

## Ask a question in plain English

1. Type a question in the query box and click **Ask Grounded Question** (`POST /api/rag/ask`).
2. Read the **Extractive Answer**, **Confidence** badge, and **Grounded Sources** cards showing exact snippets and 1-hop dependency chips.
3. Notice the zero-hallucination guard: unrelated queries cleanly return `"No relevant topics found"` with `0` confidence and zero fabricated sources.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/15-graphrag.png" alt="GraphRAG Knowledge Retrieval screen with extractive answer and 1-hop sources (4K UHD screenshot)">
  <figcaption>GraphRAG Knowledge Retrieval (<code>./media/screenshots/15-graphrag.png</code>).</figcaption>
</figure>
