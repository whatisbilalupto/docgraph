"""Deterministic fixture generator covering all onboarding, edge-case, and ingest scenarios."""

from __future__ import annotations

from pathlib import Path
import shutil


def create_suite_fixtures(base_dir: Path) -> dict[str, Path]:
    """Create the full edge-case fixture tree under `base_dir` and return named paths."""
    if base_dir.exists():
        shutil.rmtree(base_dir, ignore_errors=True)
    base_dir.mkdir(parents=True, exist_ok=True)

    paths: dict[str, Path] = {}

    # 1. sample-dita/ (3 topics + 1 map)
    sample = base_dir / "sample-dita"
    sample.mkdir(parents=True, exist_ok=True)
    (sample / "topic_intro.dita").write_text(
        '<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">\n'
        '<topic id="intro" product="NimbusX" version="3.0">\n'
        "  <title>Introduction to NimbusX</title>\n"
        "  <body><p>NimbusX graph setup overview.</p></body>\n"
        "</topic>\n",
        encoding="utf-8",
    )
    (sample / "topic_install.dita").write_text(
        '<!DOCTYPE task PUBLIC "-//OASIS//DTD DITA Task//EN" "task.dtd">\n'
        '<task id="install" product="NimbusX" version="3.0">\n'
        "  <title>Install CLI</title>\n"
        '  <taskbody><steps><step><cmd>Run <codeph>nimbusx init</codeph> and read '
        '<xref href="topic_intro.dita">Intro</xref>.</cmd></step></steps></taskbody>\n'
        "</task>\n",
        encoding="utf-8",
    )
    (sample / "topic_config.dita").write_text(
        '<!DOCTYPE concept PUBLIC "-//OASIS//DTD DITA Concept//EN" "concept.dtd">\n'
        '<concept id="config" product="NimbusX" version="3.0">\n'
        "  <title>Configure Endpoint</title>\n"
        "  <conbody><p>Set endpoint parameters and validate configuration.</p></conbody>\n"
        "</concept>\n",
        encoding="utf-8",
    )
    (sample / "guide.ditamap").write_text(
        '<!DOCTYPE map PUBLIC "-//OASIS//DTD DITA Map//EN" "map.dtd">\n'
        '<map id="sample_map" product="NimbusX" version="3.0">\n'
        "  <title>Sample Guide</title>\n"
        '  <topicref href="topic_intro.dita"/>\n'
        '  <topicref href="topic_install.dita"/>\n'
        '  <topicref href="topic_config.dita"/>\n'
        "</map>\n",
        encoding="utf-8",
    )
    paths["sample_dita"] = sample

    # 2. empty/
    empty_dir = base_dir / "empty"
    empty_dir.mkdir(parents=True, exist_ok=True)
    paths["empty"] = empty_dir

    # 3. only-txt/
    only_txt = base_dir / "only-txt"
    only_txt.mkdir(parents=True, exist_ok=True)
    (only_txt / "notes.txt").write_text("Plain text document without DITA XML.\n", encoding="utf-8")
    (only_txt / "manual.pdf").write_bytes(b"%PDF-1.4\n%fake-pdf-stub\n")
    paths["only_txt"] = only_txt

    # 4. malformed-xml/
    malformed = base_dir / "malformed-xml"
    malformed.mkdir(parents=True, exist_ok=True)
    (malformed / "broken.dita").write_text(
        "<topic id='broken'><title>Unclosed<body><p>Oops</p></topic>",
        encoding="utf-8",
    )
    (malformed / "valid.dita").write_text(
        '<topic id="valid_after_broken"><title>Valid Companion</title><body><p>Still parsed.</p></body></topic>\n',
        encoding="utf-8",
    )
    paths["malformed_xml"] = malformed

    # 5. deep/nested/a/b/c/d/e/
    deep = base_dir / "deep" / "nested" / "a" / "b" / "c" / "d" / "e"
    deep.mkdir(parents=True, exist_ok=True)
    (deep / "deep_topic.dita").write_text(
        '<topic id="deep_topic"><title>Deep Nested Topic</title><body><p>Deep path works.</p></body></topic>\n',
        encoding="utf-8",
    )
    paths["deep"] = deep

    # 6. spaces "My Docs/"
    spaces = base_dir / "My Docs"
    spaces.mkdir(parents=True, exist_ok=True)
    (spaces / "space_topic.dita").write_text(
        '<topic id="space_topic"><title>Space Folder Topic</title><body><p>Handles spaces.</p></body></topic>\n',
        encoding="utf-8",
    )
    paths["spaces"] = spaces

    # 7. unicode "docs-हिन्दी/"
    unicode_dir = base_dir / "docs-\u0939\u093f\u0928\u094d\u0926\u0940"
    unicode_dir.mkdir(parents=True, exist_ok=True)
    (unicode_dir / "hindi_topic.dita").write_text(
        '<topic id="hindi_topic"><title>Hindi Docs Topic</title><body><p>Unicode path supported.</p></body></topic>\n',
        encoding="utf-8",
    )
    paths["unicode"] = unicode_dir

    return paths


if __name__ == "__main__":
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("tests/fixtures/generated")
    created = create_suite_fixtures(out)
    for k, v in created.items():
        print(f"{k}={v}")
