# Configure LLM for DocGraph

Connect a local Ollama, LM Studio, or vLLM server—or an external OpenAI, Claude, or Gemini endpoint—for change-intent drafting while keeping deterministic graph validation and human approval mandatory.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/23-llm-config.png">
    <source src="../../assets/videos/26-feature-llm-config.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Connect Ollama or external LLM

1. Select **Settings** in the **Workspace** section of the left sidebar (opens on the **LLM** tab by default).
2. Choose a **Provider**:
   - **Local offline**: `Ollama` (`http://localhost:11434/v1`, model `llama3.1:8b`), `LM Studio` (`http://localhost:1234/v1`), or `vLLM` (`http://localhost:8001/v1`).
   - **Cloud API**: `OpenAI`, `Claude`, or `Gemini` (provide an optional runtime **API Key** or set environment variables).
   - **Air-gapped deterministic**: `Rule-based only` (zero LLM calls).
3. Adjust **Base URL**, **Model**, and **Temperature** (`0.1` recommended for deterministic YAML proposals).

## Test connection and save defaults

1. Click **Test Connection** (`POST /api/settings/llm/test`) to verify endpoint reachability and model availability.
2. Click **Save LLM Config** (`POST /api/settings/llm`) to persist non-secret settings cleanly.
3. Open **Changes** or **Translation** and submit a natural-language prompt via **Propose Change YAML** (`POST /api/agent/propose`)—every proposal remains a draft until validated by the graph and approved by a human.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/23-llm-config.png" alt="Settings LLM tab displaying provider dropdown, Base URL, Model, Temperature, and Test Connection button (4K UHD screenshot)">
  <figcaption>LLM Configuration tab in Settings (<code>./media/screenshots/23-llm-config.png</code>).</figcaption>
</figure>
