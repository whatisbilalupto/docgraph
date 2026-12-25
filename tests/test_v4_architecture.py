"""v4 architecture guardrails: JSX-only pages, pruned packages absent, Rust crate scaffold."""

from __future__ import annotations

from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parent.parent

PRUNED_PACKAGES = ("collab", "diff", "ditaval", "federation", "i18n", "txn")
PRUNED_TESTS = (
    "tests/test_collab.py",
    "tests/test_diff.py",
    "tests/test_v3_ditaval.py",
    "tests/test_phase20_i18n_rbac.py",
    "tests/test_phase21_federation.py",
    "tests/test_txn.py",
)
OWNED_CORE_PACKAGES = ("parser", "graph", "indexer", "mcp", "review", "autofix")
_PRUNED_IMPORT_RE = re.compile(
    r"^\s*(?:from|import)\s+docgraph\.(?:" + "|".join(PRUNED_PACKAGES) + r")\b",
    re.MULTILINE,
)


def test_dashboard_pages_are_jsx_only() -> None:
    pages_dir = REPO_ROOT / "dashboard" / "src" / "pages"
    assert pages_dir.is_dir(), "dashboard/src/pages/ must exist"
    bad_files = [
        p.name
        for p in sorted(pages_dir.iterdir())
        if p.is_file() and p.suffix in {".ts", ".tsx"}
    ]
    assert bad_files == [], f"dashboard/src/pages/ must be .jsx-only, found: {bad_files}"


def test_pruned_packages_and_legacy_tests_deleted() -> None:
    for pkg in PRUNED_PACKAGES:
        assert not (REPO_ROOT / "docgraph" / pkg).exists(), f"Pruned package still exists: docgraph/{pkg}"
    for test_rel in PRUNED_TESTS:
        assert not (REPO_ROOT / test_rel).exists(), f"Pruned legacy test still exists: {test_rel}"


def test_core_packages_have_no_imports_from_pruned_packages() -> None:
    offenders: list[str] = []
    for pkg in OWNED_CORE_PACKAGES:
        pkg_dir = REPO_ROOT / "docgraph" / pkg
        for py_file in sorted(pkg_dir.rglob("*.py")):
            text = py_file.read_text(encoding="utf-8")
            if _PRUNED_IMPORT_RE.search(text):
                offenders.append(py_file.relative_to(REPO_ROOT).as_posix())
    assert offenders == [], f"Found imports of pruned packages in: {offenders}"


def test_rust_core_crate_scaffold_exists() -> None:
    crate_root = REPO_ROOT / "crates" / "docgraph-core"
    required = (
        "Cargo.toml",
        "src/main.rs",
        "src/xml_scan.rs",
        "src/llms.rs",
        "src/mcp.rs",
    )
    for rel in required:
        assert (crate_root / rel).is_file(), f"Missing Rust core file: crates/docgraph-core/{rel}"
