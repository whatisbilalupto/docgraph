"""Phase 3 change intent parser, validation, changelog exclusion, and CLI tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner


def _write_yaml(path: Path, content: str) -> Path:
    """Write a YAML fixture file under tmp_path and return its Path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.strip() + "\n", encoding="utf-8")
    return path


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    """Write a JSON fixture file under tmp_path and return its Path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def test_intent_package_exports() -> None:
    """docgraph.intent must export all required Phase 3 public symbols."""
    import docgraph.intent as intent_pkg

    expected_exports = [
        "ChangeType",
        "ChangeIntent",
        "IntentValidationError",
        "parse_change_yaml",
        "parse_change_dict",
        "parse_jira_ticket",
        "is_changelog_topic",
        "filter_eligible_topics",
    ]
    for symbol in expected_exports:
        assert hasattr(intent_pkg, symbol), f"Missing export in docgraph.intent: {symbol}"


def test_valid_deprecate_change_yaml_from_path_and_string(tmp_path: Path) -> None:
    """Valid deprecate change.yaml parses cleanly from both file Path and raw YAML string."""
    from docgraph.intent import ChangeType, parse_change_yaml

    yaml_text = """
change_id: CHG-001
change_type: deprecate
product: NimbusX
version: "2.0"
replacement_version: "3.0"
replacement_topic: topic_install_v3.dita
eol_date: "2027-01-01"
action_mode: suggest
"""
    yaml_path = _write_yaml(tmp_path / "change.yaml", yaml_text)

    from_path = parse_change_yaml(yaml_path)
    from_str = parse_change_yaml(yaml_text)

    for parsed in (from_path, from_str):
        assert parsed.change_id == "CHG-001"
        assert parsed.change_type == ChangeType.DEPRECATE
        assert parsed.product == "NimbusX"
        assert parsed.version == "2.0"
        assert parsed.replacement_version == "3.0"
        assert parsed.replacement_topic == "topic_install_v3.dita"
        assert parsed.eol_date == "2027-01-01"
        assert parsed.action_mode == "suggest"


@pytest.mark.parametrize(
    ("change_type_str", "yaml_body", "expected_enum", "extra_assertions"),
    [
        (
            "command_change",
            """
change_id: CHG-002
change_type: command_change
product: NimbusX
version: "3.0"
old_command: "nimbusctl init"
new_command: "nimbusctl bootstrap"
""",
            "COMMAND_CHANGE",
            {"old_command": "nimbusctl init", "new_command": "nimbusctl bootstrap"},
        ),
        (
            "terminology_change",
            """
change_id: CHG-003
change_type: terminology_change
product: NimbusX
version: "3.0"
old_term: "Master Node"
new_term: "Control Plane Node"
""",
            "TERMINOLOGY_CHANGE",
            {"old_term": "Master Node", "new_term": "Control Plane Node"},
        ),
        (
            "version_bump",
            """
change_id: CHG-004
change_type: version_bump
product: NimbusX
version: "3.0"
""",
            "VERSION_BUMP",
            {},
        ),
        (
            "product_rename",
            """
change_id: CHG-005
change_type: product_rename
product: NimbusX
version: "3.0"
""",
            "PRODUCT_RENAME",
            {},
        ),
    ],
)
def test_valid_other_change_types_from_path_and_string(
    tmp_path: Path,
    change_type_str: str,
    yaml_body: str,
    expected_enum: str,
    extra_assertions: dict[str, str],
) -> None:
    """All remaining 4 change types parse cleanly from file Path and raw YAML string."""
    from docgraph.intent import ChangeType, parse_change_dict, parse_change_yaml

    yaml_path = _write_yaml(tmp_path / f"{change_type_str}.yaml", yaml_body)

    from_path = parse_change_yaml(yaml_path)
    from_str = parse_change_yaml(yaml_body)

    expected_type = getattr(ChangeType, expected_enum)
    assert expected_type.value == change_type_str

    for parsed in (from_path, from_str):
        assert parsed.change_type == expected_type
        assert parsed.product == "NimbusX"
        assert parsed.version == "3.0"
        for field_name, expected_value in extra_assertions.items():
            assert getattr(parsed, field_name) == expected_value

    # Verify parse_change_dict agrees for valid dict input
    raw_dict: dict[str, Any] = {
        "change_id": f"DICT-{change_type_str}",
        "change_type": change_type_str,
        "product": "NimbusX",
        "version": "3.0",
        **extra_assertions,
    }
    from_dict = parse_change_dict(raw_dict)
    assert from_dict.change_type == expected_type


def test_deprecate_missing_replacement_version_fails(tmp_path: Path) -> None:
    """deprecate without replacement_version raises IntentValidationError with 'Replacement required'."""
    from docgraph.intent import IntentValidationError, parse_change_dict, parse_change_yaml

    yaml_text = """
change_id: CHG-ERR-1
change_type: deprecate
product: NimbusX
version: "2.0"
eol_date: "2027-01-01"
"""
    yaml_path = _write_yaml(tmp_path / "missing_replacement.yaml", yaml_text)

    with pytest.raises(IntentValidationError) as exc_yaml:
        parse_change_yaml(yaml_path)
    assert "Replacement required" in str(exc_yaml.value)

    with pytest.raises(IntentValidationError) as exc_dict:
        parse_change_dict(
            {
                "change_id": "CHG-ERR-2",
                "change_type": "deprecate",
                "product": "NimbusX",
                "version": "2.0",
                "replacement_version": "",
            }
        )
    assert "Replacement required" in str(exc_dict.value)


def test_vague_jira_ticket_raises_with_clarifying_questions(tmp_path: Path) -> None:
    """Jira dict/JSON lacking product or version fails and returns clarifying questions."""
    from docgraph.intent import IntentValidationError, parse_jira_ticket

    vague_payload = {"key": "DOC-42", "summary": "Update docs"}
    jira_path = _write_json(tmp_path / "jira_vague.json", vague_payload)
    loaded_json = json.loads(jira_path.read_text(encoding="utf-8"))

    for payload in (vague_payload, loaded_json):
        with pytest.raises(IntentValidationError) as exc_info:
            parse_jira_ticket(payload)

        err = exc_info.value
        assert isinstance(err.questions, list)
        assert len(err.questions) >= 2
        joined = " ".join(err.questions).lower()
        assert "product" in joined
        assert "version" in joined


def test_jira_missing_only_version_asks_for_version() -> None:
    """Jira ticket missing only version asks a clarifying question about version."""
    from docgraph.intent import IntentValidationError, parse_jira_ticket

    with pytest.raises(IntentValidationError) as exc_info:
        parse_jira_ticket(
            {
                "key": "DOC-43",
                "summary": "Update NimbusX install guide",
                "product": "NimbusX",
                "change_type": "version_bump",
            }
        )

    err = exc_info.value
    assert isinstance(err.questions, list)
    assert len(err.questions) >= 1
    assert any("version" in q.lower() for q in err.questions)


def test_yaml_missing_product_or_version_raises_with_questions(tmp_path: Path) -> None:
    """YAML missing product or version raises IntentValidationError with clarifying questions."""
    from docgraph.intent import IntentValidationError, parse_change_yaml

    missing_both_path = _write_yaml(
        tmp_path / "vague.yaml",
        """
change_id: CHG-VAGUE
change_type: version_bump
""",
    )
    with pytest.raises(IntentValidationError) as exc_both:
        parse_change_yaml(missing_both_path)

    assert isinstance(exc_both.value.questions, list)
    assert len(exc_both.value.questions) >= 1
    joined_both = " ".join(exc_both.value.questions).lower()
    assert "product" in joined_both
    assert "version" in joined_both

    missing_product_yaml = """
change_id: CHG-NO-PROD
change_type: version_bump
version: "3.0"
"""
    with pytest.raises(IntentValidationError) as exc_prod:
        parse_change_yaml(missing_product_yaml)
    assert isinstance(exc_prod.value.questions, list)
    assert any("product" in q.lower() for q in exc_prod.value.questions)


def test_changelog_and_release_notes_topics_excluded() -> None:
    """Changelog and release-notes topics are excluded while regular topics remain eligible."""
    from docgraph.intent import (
        ChangeIntent,
        ChangeType,
        filter_eligible_topics,
        is_changelog_topic,
    )

    # Direct function checks
    assert is_changelog_topic("changelog.dita") is True
    assert is_changelog_topic("docs/changelog-v3.dita") is True
    assert is_changelog_topic("release-notes.dita") is True
    assert is_changelog_topic("notes.dita", title="Changelog") is True

    assert is_changelog_topic("install-v2.dita") is False
    assert is_changelog_topic("quickstart.dita") is False

    # ChangeIntent method checks
    intent = ChangeIntent(
        change_id="CHG-010",
        change_type=ChangeType.DEPRECATE,
        product="NimbusX",
        version="2.0",
        replacement_version="3.0",
    )
    assert intent.is_topic_excluded("changelog.dita") is True
    assert intent.is_topic_excluded("docs/changelog-v3.dita") is True
    assert intent.is_topic_excluded("release-notes.dita") is True
    assert intent.is_topic_excluded("notes.dita", title="Changelog") is True
    assert intent.is_topic_excluded("install-v2.dita") is False
    assert intent.is_topic_excluded("quickstart.dita") is False

    # Batch filtering on path strings
    candidates = [
        "changelog.dita",
        "docs/changelog-v3.dita",
        "release-notes.dita",
        "install-v2.dita",
        "quickstart.dita",
    ]
    eligible = filter_eligible_topics(candidates)
    assert eligible == ["install-v2.dita", "quickstart.dita"]

    # Batch filtering on topic metadata dicts (including title="Changelog")
    topic_dicts = [
        {"file_path": "history.dita", "title": "Changelog"},
        {"file_path": "docs/changelog-v3.dita", "title": "v3 Changes"},
        {"file_path": "release-notes.dita", "title": "Release Notes"},
        {"file_path": "install-v2.dita", "title": "Install NimbusX v2"},
        {"file_path": "quickstart.dita", "title": "Quickstart"},
    ]
    eligible_dicts = filter_eligible_topics(topic_dicts)
    assert [t["file_path"] for t in eligible_dicts] == [
        "install-v2.dita",
        "quickstart.dita",
    ]


def test_cli_intent_command_valid_and_invalid(tmp_path: Path) -> None:
    """CLI `docgraph intent <file>` exits 0 for valid YAML and 1 with clear error for invalid YAML."""
    from docgraph.cli.main import app

    valid_path = _write_yaml(
        tmp_path / "valid_change.yaml",
        """
change_id: CHG-CLI-1
change_type: deprecate
product: NimbusX
version: "2.0"
replacement_version: "3.0"
replacement_topic: topic_install_v3.dita
eol_date: "2027-01-01"
action_mode: suggest
""",
    )
    invalid_replacement_path = _write_yaml(
        tmp_path / "invalid_deprecate.yaml",
        """
change_id: CHG-CLI-2
change_type: deprecate
product: NimbusX
version: "2.0"
""",
    )
    vague_path = _write_yaml(
        tmp_path / "vague_change.yaml",
        """
change_id: CHG-CLI-3
change_type: version_bump
""",
    )

    runner = CliRunner()

    res_valid = runner.invoke(app, ["intent", str(valid_path)])
    assert res_valid.exit_code == 0, res_valid.output
    assert "NimbusX" in res_valid.output
    assert "deprecate" in res_valid.output.lower()

    res_missing_repl = runner.invoke(app, ["intent", str(invalid_replacement_path)])
    assert res_missing_repl.exit_code == 1, res_missing_repl.output
    assert "replacement required" in res_missing_repl.output.lower()

    res_vague = runner.invoke(app, ["intent", str(vague_path)])
    assert res_vague.exit_code == 1, res_vague.output
    assert "product" in res_vague.output.lower() or "version" in res_vague.output.lower()
