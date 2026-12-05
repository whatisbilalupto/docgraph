# DocGraph V2 Roadmap

DocGraph V1 delivers offline-capable DITA understanding, impact analysis, safe editing, validation, MCP tooling, a React Flow dashboard, and local/cloud LLM assistance.

## Planned V2 Capabilities

1. **Automated Topic Split & Merge**
   - Upgrade V1 `split_topic_stub` and `merge_topics_stub` into full AST-aware DITA topic refactoring.
   - Automatically preserve `<prolog>` metadata, generate redirect/replacement mappings, update `<topicref>` hierarchies, and rewrite incoming `<xref>` targets.

2. **DITA-OT Publishing Bridge**
   - Trigger targeted DITA-OT HTML5/PDF builds only for maps impacted by a PR (`INCLUDES` closure).
   - Surface DITA-OT build warnings and broken-build diagnostics directly in the Dashboard Health page.

3. **Multi-Repository Federation**
   - Cross-repo knowledge graph linking shared component repositories via canonical `(repo, file_path, product, version)` keys.
   - Coordinated multi-repo PR batching.

4. **Semantic Embedding & Vector Similarity**
   - Local offline embedding index (e.g. Ollama `nomic-embed-text`) for semantic duplicate detection and topic placement alongside lexical entity scoring.

5. **Translation & Localization Impact Hooks**
   - Track XLIFF/TMX translation memory invalidation per modified element ID (`conref` / prose deltas) without auto-translating in V1.

6. **GitHub / GitLab Webhook PR Bot**
   - Run `docgraph impact` + `docgraph validate` automatically on incoming DITA pull requests and post interactive approval checklists.
