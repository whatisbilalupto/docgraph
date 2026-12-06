# Troubleshoot common issues

Diagnose and resolve ingest rollbacks, DITA-OT build failures, missing topics, and port conflicts cleanly.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/26-troubleshooting.png">
    <source src="../../assets/videos/24-admin-troubleshooting.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Fix a failed ingest

1. When **Atomic TXN** reports **ROLLED BACK** (`rolled_back=true`), read the `failed_file` path and XML syntax detail in the outcome banner.
2. Open the offending `.dita` or `.ditamap` file, fix unclosed tags or invalid paths inside the repository root, and re-run **Run Atomic Ingest**.
3. Run **Validate** via CLI (`docgraph validate --repo .`) to verify well-formedness across the workspace.

## Fix a failed build

1. Open **Health** and inspect the **Build Warnings** panel or query `GET /api/builds` for `DOTX` / `DOTJ` diagnostic codes.
2. Verify `DITA_OT_HOME` points to a valid DITA-OT installation under **Settings** &rarr; **DITA-OT**, or test conditional profiles in **DITAVAL** (`POST /api/health?ditaval_profile_id=<id>`) to catch links broken by an `exclude` rule.

## Fix a missing topic

1. Search the topic ID in the topbar (`Ctrl+K` / `Cmd+K`) or inspect **Health** &rarr; **Orphans List**.
2. If the file exists on disk but is missing from the graph, run **Connect Repo** &rarr; **Run Initial Index** (`POST /api/repo/index`).
3. If an `<xref>` points to a renamed target, open **Auto-Fix**, preview the suggestion, and apply the repair when confidence is `&gt;= 0.85`.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/26-troubleshooting.png" alt="DocGraph Health and Atomic TXN diagnostics panels (1080p placeholder)">
  <figcaption>Diagnostics in Health and Atomic TXN (<code>./media/screenshots/26-troubleshooting.png</code>).</figcaption>
</figure>
