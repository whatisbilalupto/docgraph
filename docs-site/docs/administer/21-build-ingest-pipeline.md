# Build an ingest pipeline

Automate incremental parsing and indexing for your DITA repository via CLI commands, API webhooks, and CI schedules.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/21-ingest-pipeline.png">
    <source src="../../assets/videos/21-admin-ingest-pipeline.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Configure ingest

1. Run an initial full repository index into `.docgraph/docgraph.db`:

   ```bash
   docgraph index --repo /path/to/dita-repo
   ```

2. Trigger incremental updates whenever files change via CLI (`docgraph index --incremental`), dashboard (**Connect Repo** -> **Run Initial Index**), or HTTP API (`POST /api/repo/index`).
3. Use `POST /api/txn/ingest` for all-or-nothing batch commits when validating untrusted external contributions.

## Schedule ingest

1. Add a scheduled or push-triggered CI job (or cron task) that executes `docgraph index` followed by `docgraph validate --repo .` and `POST /api/rag/index` so both the graph database and FTS5 GraphRAG index remain synchronized.
2. Configure webhook-driven analysis on pull requests using **PR Bot** (`POST /webhook/github`) to keep PR blast-radius reports current on every commit.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/21-ingest-pipeline.png" alt="Ingest pipeline configuration and incremental indexing summary (4K UHD screenshot)">
  <figcaption>Ingest pipeline and indexing status (<code>./media/screenshots/21-ingest-pipeline.png</code>).</figcaption>
</figure>
