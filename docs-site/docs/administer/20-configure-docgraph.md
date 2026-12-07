# Configure DocGraph

Manage workspace-wide settings for Embeddings, RBAC, PR Bot webhooks, and DITA-OT publishing defaults directly from the Settings page.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/20-settings.png">
    <source src="../../assets/videos/19-feature-settings.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Configure repos and defaults

1. Select **Settings** in the **Workspace** section of the left sidebar.
2. Open the **DITA-OT** tab, set **DITA-OT Home** (for example, `${DITA_OT_HOME}`), choose **Default Format** (`html5` or `pdf`), and click **Test Build** (`POST /api/settings/dita-ot` followed by `POST /api/build`).
3. Open the **Embeddings** tab, choose your local embedding provider (`Ollama` / `LM Studio` / `OpenAI`), set **Model** (`nomic-embed-text`) and similarity **Threshold** (`0.85`), and click **Re-index Embeddings**.

## Manage settings

1. Open the **RBAC** tab to toggle **Block self-approval**, edit **User Role Assignments** (`alice: writer`, `bob: lead`, `carol: admin`), and click **Save RBAC Config** (`POST /api/settings/rbac`).
2. Open the **Bot** tab to configure **Max PR Files** and **Timeout (sec)**, then click **Save Bot Config**.
3. Open the **LLM** tab when adjusting proposal models (see [23. Configure LLM for DocGraph](23-configure-llm.md)).

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/20-settings.png" alt="Settings screen showing LLM, Embeddings, RBAC, Bot, and DITA-OT tabs (4K UHD screenshot)">
  <figcaption>DocGraph Settings tabs (<code>./media/screenshots/20-settings.png</code>).</figcaption>
</figure>
