# Ingest safely with atomic transactions

Commit multi-file DITA batches to SQLite in a single all-or-nothing transaction so one malformed XML topic never corrupts your knowledge graph, and create instant rollback snapshots.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/24-atomic-txn.png">
    <source src="../../assets/videos/11-feature-txn.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Ingest a doc set

1. Select **Atomic TXN** in the **V3 Governance** navigation section (or navigate to `/txn`).
2. In **Atomic Batch Ingest**, list specific comma- or newline-separated DITA file paths (or leave the box blank for a full repository ingest).
3. Click **Run Atomic Ingest** (`POST /api/txn/ingest`) and verify the outcome banner:
   - **COMMITTED**: all topics, maps, and edges committed atomically.
   - **ROLLED BACK**: one invalid file triggered an automatic SQLite rollback (`rolled_back=true`), leaving all pre-existing graph rows intact.

## Create a snapshot

1. Under **Snapshot & Rollback Manager**, enter a descriptive **Snapshot label** (for example, `pre-refactor-v3`).
2. Click **Create Snapshot** (`POST /api/txn/snapshot`) to serialize `topics`, `maps`, `keys`, `edges`, and `indexed_files` into SQLite `txn_snapshots`.

## Restore a snapshot

1. Enter any saved **Snapshot ID** in the restore field—or click **Restore** on a row in **Session Snapshots**.
2. Confirm **Restore Snapshot** (`POST /api/txn/restore`) to replace graph tables atomically with the captured state.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/24-atomic-txn.png" alt="Atomic TXN & Snapshots view showing rollback alert and snapshot restore table (1080p placeholder)">
  <figcaption>Atomic TXN &amp; Snapshots workspace (<code>./media/screenshots/24-atomic-txn.png</code>).</figcaption>
</figure>
