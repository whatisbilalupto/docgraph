# DocGraph Admin Guide

Use DocGraph to model, validate, refactor, filter, and publish DITA documentation safely at repository and multi-repository scale.

## How this guide is organized

| Part | Focus | Sections |
| :--- | :--- | :--- |
| **Part 1: Get Started** | Understand architecture, install locally, and ingest your first repository | [1. What is DocGraph?](get-started/01-what-is-docgraph.md) – [3. Onboard in 5 Minutes](get-started/03-onboard-in-5-minutes.md) |
| **Part 2: Explore & Understand** | Explore dependencies, check link health, inspect deltas, and verify visual diffs | [4. Explore Your Doc Graph](explore/04-explore-doc-graph.md) – [7. Compare Visual Output](explore/07-compare-visual-output.md) |
| **Part 3: Fix & Improve** | Fix placement, split/merge safely, filter with DITAVAL, and run Smart Review | [8. Fix Topic Placement](fix-improve/08-fix-topic-placement.md) – [13. Run a Smart Review](fix-improve/13-run-a-smart-review.md) |
| **Part 4: Collaborate & Ask** | Comment, lock topics, ask GraphRAG questions, and track XLIFF translations | [14. Collaborate on Docs](collaborate-ask/14-collaborate-on-docs.md) – [16. Manage Translations](collaborate-ask/16-manage-translations.md) |
| **Part 5: Administer DocGraph** | Federate repos, automate PR checks, configure settings, pipelines, and LLMs | [17. Federate Multiple Repos](administer/17-federate-multiple-repos.md) – [23. Configure LLM for DocGraph](administer/23-configure-llm.md) |
| **Part 6: Maintain & Troubleshoot** | Run atomic ingests, back up SQLite state, diagnose builds, and deploy docs | [24. Ingest Safely with Atomic Transactions](maintain/24-ingest-safely-atomic-transactions.md) – [27. Deploy Docs to GitHub Pages](maintain/27-deploy-docs-to-github-pages.md) |
| **Appendix** | Complete API routes, keyboard shortcuts, and DITA/DocGraph glossary | [A. API Reference](appendix/a-api-reference.md) – [C. Glossary](appendix/c-glossary.md) |

## Core safety guarantee

> **Human-in-the-Loop Safe**: Local assistants and auto-fix rules propose changes, the SQLite + `lxml` graph validates dependencies, and humans approve before files or pull requests are modified.
