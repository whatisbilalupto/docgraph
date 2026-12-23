# DocGraph v4 — Voiced Product Tour

Watch the auto-generated, narrated walkthrough of the **DocGraph v4 Documentation.AI Workbench** (recorded directly from the live React UI + FastAPI backend with neural voiceover via `edge-tts`).

> **Latest videos & captions:** [Release `product-media-latest`](https://github.com/whatisbilalupto/docgraph/releases/tag/product-media-latest)

---

## Full Product Tour

<video controls width="100%" poster="assets/v4/01-workbench-editor-ai.png">
  <source src="https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/docgraph-v4-product-tour.mp4" type="video/mp4" />
</video>

---

## Chapters

| # | Scene | Clip | Captions |
|---|---|---|---|
| 1 | Workbench Block Editor & In-Editor AI | [`01-workbench-editor-ai.mp4`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/01-workbench-editor-ai.mp4) | [`.vtt`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/01-workbench-editor-ai.vtt) |
| 2 | Composite Knowledge Graph Explorer | [`02-knowledge-graph.mp4`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/02-knowledge-graph.mp4) | [`.vtt`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/02-knowledge-graph.vtt) |
| 3 | Self-Updating Automations & Approval Inbox | [`03-automations-inbox.mp4`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/03-automations-inbox.mp4) | [`.vtt`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/03-automations-inbox.vtt) |
| 4 | OpenAPI Import & Interactive API Playground | [`04-openapi-playground.mp4`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/04-openapi-playground.mp4) | [`.vtt`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/04-openapi-playground.vtt) |
| 5 | Agent Readiness Score, `llms.txt` & AI Insights | [`05-insights-readiness-llms.mp4`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/05-insights-readiness-llms.mp4) | [`.vtt`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/05-insights-readiness-llms.vtt) |
| 6 | Cited Ask AI, Guardrails & Dual MCP Settings | [`06-ask-ai-guardrails-settings.mp4`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/06-ask-ai-guardrails-settings.mp4) | [`.vtt`](https://github.com/whatisbilalupto/docgraph/releases/download/product-media-latest/06-ask-ai-guardrails-settings.vtt) |

---

## Regenerating in GitHub Actions

Go to **Actions → Product Video & Docs Refresh → Run workflow**:
- **voice**: Any `edge-tts` neural voice (default `en-US-AriaNeural`).
- **publish_release**: Uploads H.264 `.mp4` videos and `.vtt` subtitles to the rolling `product-media-latest` release.
- **open_docs_pr**: Refreshes `assets/v4/` poster PNGs, `llms.txt`, and `readiness.json`, then opens a human-reviewed PR before publishing to GitHub Pages.
