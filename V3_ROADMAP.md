# DocGraph V3 Roadmap

DocGraph V1 established an offline-capable DITA knowledge graph, transitive impact engine, safe Mode B/command/terminology editors, validator, MCP server, React Flow dashboard, and local LLM assistant. DocGraph V2 expanded this with automated split/merge refactoring, GitHub/GitLab webhook PR bot, targeted DITA-OT builds, local semantic embeddings, XLIFF element-level translation impact, RBAC approval chains, and multi-repo federation.

---

## Planned V3 Capabilities

### 1. Atomic Multi-Repo Transactions
- Upgrade V2's ordered sequential multi-repo PR execution (`POST /api/federation/plan` + `POST /api/federation/execute`) into two-phase coordinated transactions across linked repositories.
- Pre-flight lock checks, synchronized merge-readiness verification across all participating GitHub/GitLab repositories, and automated compensating revert PRs if a downstream merge check fails.

### 2. Real-Time Collaborative Editing
- Live multi-author presence, change-intent locking, and WebSocket-synchronized graph/approval updates in the React Flow Dashboard.
- Conflict-free drafting of `change.yaml`, split/merge plans, and review annotations across distributed technical writing teams.

### 3. AI Auto-Fix with Confidence `> 0.95`
- Introduce strictly gated, high-confidence (`> 0.95`) automated remediation proposals for deterministic prose/link/conref edge cases backed by graph validation proofs.
- Full human-in-the-loop auditability, automatic rollback snapshots, and zero direct file writes without policy sign-off.

### 4. Visual Diff for DITA
- Side-by-side structural and rendered DITA XML diff viewer in the Dashboard showing element-level changes (`<step>`, `<codeph>`, `<note>`, `<xref>`, `@conref`), metadata deltas (`<prolog>`), and before/after HTML5 preview overlays from DITA-OT builds.

### 5. Conditional Processing (`ditaval`) & Taxonomy Validation
- Model DITA filtering attributes (`@product`, `@platform`, `@audience`, `@otherprops`) and `subjectScheme` taxonomies directly inside the knowledge graph.
- Evaluate impact analysis, `INCLUDES` closures, DITA-OT publishing checks, and broken-link detection per deliverable `.ditaval` profile so condition-specific breakages (e.g., links valid in Enterprise Linux but broken in Cloud Starter) are caught before merge.

### 6. Version-Exact GraphRAG Delivery
- Expose the validated knowledge graph + semantic embeddings as a deterministic retrieval layer (`GraphRAG`) for documentation portals, support search, and in-product AI assistants.
- Automatically exclude `deprecated`/`archived` nodes, follow `REPLACED_BY` and `redirect-to` metadata, and return verified, citation-grounded DITA elements scoped strictly to the caller's exact `(product, version, audience)`.
