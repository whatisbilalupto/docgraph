# Back up and restore

Protect your `.docgraph/docgraph.db` SQLite database and YAML governance configuration before upgrades, bulk refactoring, or server migrations.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/25-backup-restore.png">
    <source src="../../assets/videos/23-admin-backup-restore.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Back up your data

1. Capture an in-database snapshot from **Atomic TXN** &rarr; **Create Snapshot** (`POST /api/txn/snapshot`) before bulk edits.
2. Back up the SQLite database file safely using SQLite's online backup command while the backend is running or stopped:

   ```bash
   python -c "import sqlite3; src=sqlite3.connect('.docgraph/docgraph.db'); dst=sqlite3.connect('backup-docgraph.db'); src.backup(dst); dst.close(); src.close()"
   ```

3. Archive your repository `config/` directory (`rbac.yaml`, `repos.yaml`, `dita_ot.yaml`, `bot.yaml`, `llm.yaml`) alongside the SQLite backup.

## Restore from a backup

1. For graph-level rollback without replacing the file on disk, click **Restore Snapshot** in **Atomic TXN** (`POST /api/txn/restore`).
2. For full disk recovery, stop `uvicorn`, copy `backup-docgraph.db` back to `.docgraph/docgraph.db` and restore `config/`, then run `docgraph validate --repo .` and restart the server.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/25-backup-restore.png" alt="Backup and snapshot restore verification in DocGraph (1080p placeholder)">
  <figcaption>DocGraph snapshot &amp; SQLite backup workflow (<code>./media/screenshots/25-backup-restore.png</code>).</figcaption>
</figure>
