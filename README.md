# DocGraph

DocGraph is an offline-capable DITA Knowledge Graph, Impact Analyzer, and Safe Editor designed for multi-product, multi-version DITA documentation repositories (such as NimbusX).

## Core Principles

- **Composite Graph Key**: Every node is keyed by `(file_path, product, version)` — never by `file_path` alone.
- **Safety First**: LLM proposes, Graph validates, Human approves. The LLM never edits DITA files directly.
- **Conref Protection**: `conref` targets are never auto-fixed and are always flagged for human review.
- **Intent Classification**: Changes are classified before proposing edits — never blind find-and-replace.
- **Resilient Indexing**: One invalid XML file never crashes indexing; it is skipped, reported, and indexing continues.
- **100% Offline-Capable**: CLI + SQLite + FastAPI/React Dashboard + Local LLM.

## Stack

- **Backend & CLI**: Python 3.11+, Typer, lxml, FastAPI, Uvicorn, sqlite3, Pydantic
- **Frontend**: React, Vite, React Flow (`@xyflow/react`)

## Status

Phase 0 scaffold initialized. See [DEMO.md](DEMO.md) for upcoming demonstration instructions.
