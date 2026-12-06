# Onboard in 5 minutes

Connect a DITA documentation repository, build your first SQLite knowledge graph, and verify repository health in five minutes.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/03-onboarding.png">
    <source src="../../assets/videos/18-feature-onboarding.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Ingest your first doc set

1. Open DocGraph at `http://localhost:5173/` and select **Connect Repo** in the **Workspace** section of the left sidebar.
2. In **0A. Welcome to DocGraph**, select **Use Local Folder** (or **Connect GitHub** / **Connect GitLab**).
3. In **0B. Select Repository**, select your target workspace folder, confirm the **Branch** (`main`) and **Docs Root** (`/docs`), and toggle optional capabilities (**PR Bot**, **DITA-OT Builds**, **Federation**, **Embeddings**).
4. Click **Run Initial Index** to parse every `.dita` and `.ditamap` file via `POST /api/repo/index`.

## View your first graph

1. After indexing finishes, inspect the summary badge displaying the indexed topic and map counts.
2. Click **Open Graph Explorer** (or select **Graph Explorer** in the sidebar).
3. Click any topic node on the React Flow canvas to open the **Topic Inspector** drawer on the right.

## Run your first health check

1. Select **Health** in the **Workbench** section of the left sidebar.
2. Review the four KPI cards at the top: **Orphan Topics**, **Broken Links**, **Unused Keys**, and **Duplicates**.
3. Click **Rebuild Impacted Maps** if DITA-OT is configured, or drill into the **Orphans List** and **Broken Links** tables.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/03-onboarding.png" alt="Connect Repo onboarding workflow showing indexed topics and maps (4K UHD screenshot)">
  <figcaption>Connect Repo onboarding screen (<code>./media/screenshots/03-onboarding.png</code>).</figcaption>
</figure>
