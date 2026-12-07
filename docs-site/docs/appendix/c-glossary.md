# Appendix C: Glossary

Key DITA architecture and DocGraph governance terms used throughout this Admin Guide.

## DITA

**Darwin Information Typing Architecture (DITA)** is an OASIS XML standard for structured technical documentation built around modular topics (`<topic>`, `<task>`, `<concept>`, `<reference>`) assembled into publication hierarchies using maps (`<map>`, `<bookmap>`) and reuse mechanisms (`@conref`, `@keyref`, `<xref>`).

## Ditaval

**DITAVAL** (`.ditaval` XML with `<val>` root and `<prop>` elements) defines deliverable filtering rules (`include`, `exclude`, `passthrough`, `flag`) over conditional profiling attributes (`@product`, `@platform`, `@audience`, `@otherprops`, `@props`). DocGraph evaluates DITAVAL profiles deterministically per deliverable and passes `--filter=<file>` to DITA-OT builds.

## GraphRAG

**Graph-augmented Retrieval-Augmented Generation (`GraphRAG`)** in DocGraph indexes topic `<title>` and `<body>` text in SQLite, retrieves top matching topics, attaches 1-hop knowledge-graph neighbors (`INCLUDES`, `XREFS`, `CONREFS`), and returns purely extractive answers grounded in real citations without calling external LLMs.

## TXN

**Atomic Transaction (`TXN`)** refers to DocGraph's single-transaction SQLite ingest and snapshot engine (`docgraph/txn/`). Multi-file ingests validate every document before committing inside `BEGIN IMMEDIATE` ... `COMMIT`, rolling back automatically on any XML or path error so zero partial records enter the graph.

## FTS5

**SQLite Full-Text Search 5 (`FTS5`)** is SQLite's built-in virtual table full-text index engine (`BM25` ranking) used by `docgraph/rag/` to power sub-millisecond offline keyword search with automatic `LIKE` fallback if FTS5 is absent.
