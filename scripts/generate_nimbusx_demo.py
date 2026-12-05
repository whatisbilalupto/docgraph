#!/usr/bin/env python3
"""Programmatic generator for the NimbusX DITA demo repository (500+ topics)."""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = ROOT / "examples"
DEMO_DIR = EXAMPLES_DIR / "nimbusx-demo"


def write_dita(path: Path, content: str) -> None:
    """Write a DITA XML file with UTF-8 encoding."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.strip() + "\n", encoding="utf-8")


def topic_xml(
    topic_id: str,
    title: str,
    shortdesc: str,
    body_inner: str,
    *,
    audience: str | None = None,
    otherprops: str | None = None,
    product: str = "NimbusX",
) -> str:
    """Build a valid DITA <topic> document with <prolog> metadata."""
    eff_product = "NimbusX" if product.lower() == "nimbusx" else product
    eff_audience = audience or "user"
    if otherprops and "v2" in otherprops and "v3" not in otherprops:
        eff_version = "2.0"
        eff_status = "active"
    else:
        eff_version = "3.0"
        eff_status = "active"

    attrs = [f'id="{topic_id}"', f'product="{eff_product}"']
    if audience:
        attrs.append(f'audience="{audience}"')
    if otherprops:
        attrs.append(f'otherprops="{otherprops}"')
    attr_str = " ".join(attrs)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">
<topic {attr_str}>
  <title>{title}</title>
  <shortdesc>{shortdesc}</shortdesc>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>{eff_product}</prodname>
        <vrmlist>
          <vrm version="{eff_version}"/>
        </vrmlist>
      </prodinfo>
      <audience type="{eff_audience}"/>
      <othermeta name="status" content="{eff_status}"/>
    </metadata>
  </prolog>
  <body>
    {body_inner}
  </body>
</topic>"""


def ditamap_xml(map_id: str, title: str, hrefs: list[str], extra_inner: str = "") -> str:
    """Build a valid DITA <map> document."""
    refs = "\n  ".join(f'<topicref href="{href}"/>' for href in hrefs)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE map PUBLIC "-//OASIS//DTD DITA Map//EN" "map.dtd">
<map id="{map_id}">
  <title>{title}</title>
  {extra_inner}
  {refs}
</map>"""


def generate_shared() -> None:
    """Create shared conref target topics."""
    shared_dir = DEMO_DIR / "shared"
    write_dita(
        shared_dir / "shared-warning.dita",
        topic_xml(
            "shared_warning",
            "Shared Warning",
            "Reusable warning notice for NimbusX operations.",
            '<note id="warning_box" type="warning">Always back up your NimbusX cluster state before modifying production configuration.</note>',
        ),
    )
    write_dita(
        shared_dir / "shared-note.dita",
        topic_xml(
            "shared_note",
            "Shared Note",
            "Reusable informational note for NimbusX.",
            '<note id="note_box" type="note">Refer to the NimbusX dashboard or console for real-time cluster health.</note>',
        ),
    )
    write_dita(
        shared_dir / "shared-prereq.dita",
        topic_xml(
            "shared_prereq",
            "Shared Prerequisites",
            "Reusable prerequisite block for NimbusX.",
            '<p id="prereq_box">Ensure <ph keyref="product-name"/> CLI v3.0+ is installed and authenticated.</p>',
        ),
    )


def generate_install_guide() -> tuple[list[str], list[str], list[str]]:
    """Generate 100 install-guide topics. Returns (all_files, v2_files, v3_files)."""
    guide_dir = DEMO_DIR / "install-guide"
    names: list[str] = [
        "install-overview.dita",
        "install-prereqs.dita",
        "install-linux.dita",
        "install-windows.dita",
        "install-macos.dita",
        *[f"install-docker-{i:02d}.dita" for i in range(1, 16)],
        *[f"install-k8s-{i:02d}.dita" for i in range(1, 21)],
        "install-helm.dita",
        "install-airgapped.dita",
        *[f"install-upgrade-v2-to-v3-{i:02d}.dita" for i in range(1, 11)],
        "install-verify.dita",
        *[f"install-troubleshoot-install-{i:02d}.dita" for i in range(1, 11)],
        "install-uninstall.dita",
        *[f"install-cloud-{i:02d}.dita" for i in range(1, 16)],
        *[f"install-db-{i:02d}.dita" for i in range(1, 11)],
        *[f"install-post-{i:02d}.dita" for i in range(1, 12)],
    ]
    assert len(names) == 100, f"Expected 100 install-guide topics, got {len(names)}"

    # 15 shared (v2+v3), 10 v2-only, 75 v3-only
    v2_files: list[str] = []
    v3_files: list[str] = []

    for idx, fname in enumerate(names):
        stem = fname.replace(".dita", "")
        tid = stem.replace("-", "_")
        if idx < 15:
            otherprops = "v2 v3"
            v2_files.append(f"../install-guide/{fname}")
            v3_files.append(f"../install-guide/{fname}")
        elif idx < 25:
            otherprops = "v2"
            v2_files.append(f"../install-guide/{fname}")
        else:
            otherprops = "v3"
            v3_files.append(f"../install-guide/{fname}")

        screenshot = ""
        if idx < 5:
            screenshot = '<image href="../images/cli-output.png" alt="Terminal showing nimbusx deploy --output json"/>'

        body = (
            f"<p>Installation instructions for {stem} in <ph keyref=\"product-name\"/>.</p>"
            f"<p>Run <codeph>nimbusx install --component {stem}</codeph> to proceed.</p>"
            f"{screenshot}"
        )
        write_dita(
            guide_dir / fname,
            topic_xml(
                tid,
                f"Install: {stem.replace('-', ' ').title()}",
                f"Step-by-step installation guide for {stem}.",
                body,
                otherprops=otherprops,
            ),
        )

    return names, v2_files, v3_files


def generate_admin_guide() -> list[str]:
    """Generate 100 admin-guide topics with audience='admin' and >=20 conrefs."""
    guide_dir = DEMO_DIR / "admin-guide"
    names: list[str] = [
        "admin-overview.dita",
        *[f"user-management-{i:02d}.dita" for i in range(1, 16)],
        *[f"security-{i:02d}.dita" for i in range(1, 21)],
        *[f"backup-restore-{i:02d}.dita" for i in range(1, 16)],
        *[f"monitoring-{i:02d}.dita" for i in range(1, 16)],
        *[f"scaling-{i:02d}.dita" for i in range(1, 16)],
        "admin-cli.dita",
        "admin-api.dita",
        *[f"admin-audit-{i:02d}.dita" for i in range(1, 18)],
    ]
    assert len(names) == 100, f"Expected 100 admin-guide topics, got {len(names)}"

    for idx, fname in enumerate(names):
        stem = fname.replace(".dita", "")
        tid = stem.replace("-", "_")
        conref_block = ""
        if idx < 25:
            conref_block = '<note conref="../shared/shared-warning.dita#shared_warning/warning_box"/>'
        screenshot = ""
        if 5 <= idx < 10:
            screenshot = '<image href="../images/cli-output.png" alt="Terminal showing nimbusx deploy --output json"/>'

        body = (
            f"<p>Administrative procedure for {stem} using the NimbusX dashboard.</p>"
            f"{conref_block}"
            f"{screenshot}"
        )
        write_dita(
            guide_dir / fname,
            topic_xml(
                tid,
                f"Admin: {stem.replace('-', ' ').title()}",
                f"Administration guide for {stem}.",
                body,
                audience="admin",
                otherprops="v3",
            ),
        )
    return names


def generate_command_reference() -> tuple[list[str], list[str], list[str]]:
    """Generate 100 command-reference topics."""
    guide_dir = DEMO_DIR / "command-reference"
    cmds = ["deploy", "undeploy", "status", "logs", "config", "scale", "rollback", "inspect", "auth", "backup"]
    names: list[str] = [f"nimbusx-cmd-{i:03d}.dita" for i in range(1, 101)]
    v2_files: list[str] = []
    v3_files: list[str] = []

    for idx, fname in enumerate(names):
        stem = fname.replace(".dita", "")
        tid = stem.replace("-", "_")
        cmd_name = cmds[idx % len(cmds)]
        if idx < 25:
            otherprops = "v2"
            flag = "--output json"
            v2_files.append(f"../command-reference/{fname}")
        else:
            otherprops = "v3"
            flag = "--format json"
            v3_files.append(f"../command-reference/{fname}")

        keyref_line = (
            '<p>Primary command: <ph keyref="nimbusx-deploy-command"/></p>'
            if idx < 40
            else f"<p>Command: <codeph>nimbusx {cmd_name}</codeph></p>"
        )
        screenshot = (
            '<image href="../images/cli-output.png" alt="Terminal showing nimbusx deploy --output json"/>'
            if idx < 5
            else ""
        )
        body = (
            f"{keyref_line}"
            f"<p>Syntax: <codeph>nimbusx {cmd_name} {flag}</codeph></p>"
            f"<codeblock>nimbusx {cmd_name} {flag} --env prod</codeblock>"
            f"{screenshot}"
        )
        write_dita(
            guide_dir / fname,
            topic_xml(
                tid,
                f"Command: nimbusx {cmd_name} ({idx + 1:03d})",
                f"CLI reference for nimbusx {cmd_name}.",
                body,
                otherprops=otherprops,
            ),
        )
    return names, v2_files, v3_files


def generate_configuration_guide() -> list[str]:
    """Generate 100 configuration-guide topics with >=30 conrefs."""
    guide_dir = DEMO_DIR / "configuration-guide"
    names: list[str] = [
        "config-overview.dita",
        *[f"config-file-{i:02d}.dita" for i in range(1, 21)],
        *[f"config-env-{i:02d}.dita" for i in range(1, 21)],
        *[f"config-network-{i:02d}.dita" for i in range(1, 21)],
        *[f"config-storage-{i:02d}.dita" for i in range(1, 21)],
        *[f"config-advanced-{i:02d}.dita" for i in range(1, 20)],
    ]
    assert len(names) == 100, f"Expected 100 configuration-guide topics, got {len(names)}"

    for idx, fname in enumerate(names):
        stem = fname.replace(".dita", "")
        tid = stem.replace("-", "_")
        conref_block = ""
        if idx < 35:
            target = (
                "../shared/shared-warning.dita#shared_warning/warning_box"
                if idx % 2 == 0
                else "../shared/shared-note.dita#shared_note/note_box"
            )
            conref_block = f'<note conref="{target}"/>'
        body = (
            f"<p>Configuration parameters for {stem} in NimbusX.</p>"
            f"{conref_block}"
        )
        write_dita(
            guide_dir / fname,
            topic_xml(
                tid,
                f"Config: {stem.replace('-', ' ').title()}",
                f"Configuration reference for {stem}.",
                body,
                otherprops="v3",
            ),
        )
    return names


def generate_troubleshooting_guide() -> list[str]:
    """Generate 100 troubleshooting-guide topics including 25 error topics and 5 broken xrefs."""
    guide_dir = DEMO_DIR / "troubleshooting-guide"
    names: list[str] = [
        "troubleshoot-overview.dita",
        *[f"troubleshoot-deploy-{i:02d}.dita" for i in range(1, 26)],
        *[f"troubleshoot-install-{i:02d}.dita" for i in range(1, 26)],
        *[f"troubleshoot-network-{i:02d}.dita" for i in range(1, 25)],
        *[f"error-{i:03d}.dita" for i in range(1, 26)],
    ]
    assert len(names) == 100, f"Expected 100 troubleshooting-guide topics, got {len(names)}"

    for idx, fname in enumerate(names):
        stem = fname.replace(".dita", "")
        tid = stem.replace("-", "_")
        if fname.startswith("error-"):
            body = (
                f"<p>Resolution steps for {stem}.</p>"
                "<msgblock>Error: --output is deprecated</msgblock>"
                '<p>See <xref href="../command-reference/nimbusx-cmd-001.dita">nimbusx deploy</xref>.</p>'
            )
        else:
            xrefs = (
                '<p>Related: '
                '<xref href="../install-guide/install-overview.dita">Install Overview</xref>, '
                '<xref href="../admin-guide/admin-overview.dita">Admin Overview</xref>, '
                '<xref href="../command-reference/nimbusx-cmd-001.dita">Command Reference</xref>.</p>'
            )
            broken = ""
            if 1 <= idx <= 5:
                broken = f'<p>Broken link: <xref href="../install-guide/nonexistent-{idx:02d}.dita">Missing Topic</xref></p>'
            body = f"<p>Troubleshooting guide for {stem}.</p>{xrefs}{broken}"

        write_dita(
            guide_dir / fname,
            topic_xml(
                tid,
                f"Troubleshoot: {stem.replace('-', ' ').title()}",
                f"Troubleshooting steps for {stem}.",
                body,
                otherprops="v3",
            ),
        )
    return names


def generate_orphans_and_duplicates() -> list[str]:
    """Generate 20 intentional orphans and 10 intentional duplicates (referenced in v3 map)."""
    orphans_dir = DEMO_DIR / "orphans"
    for i in range(1, 21):
        write_dita(
            orphans_dir / f"orphan-{i:02d}.dita",
            topic_xml(
                f"orphan_{i:02d}",
                f"Orphan Topic {i:02d}",
                f"Unreferenced legacy topic {i:02d}.",
                f"<p>This orphan topic {i:02d} is not referenced in any ditamap.</p>",
            ),
        )

    dup_dir = DEMO_DIR / "duplicates"
    dup_hrefs: list[str] = []
    for i in range(1, 11):
        fname = f"dup-{i:02d}.dita"
        dup_hrefs.append(f"../duplicates/{fname}")
        write_dita(
            dup_dir / fname,
            topic_xml(
                f"dup_{i:02d}",
                f"Install: Install Docker {i:02d}",
                f"Step-by-step installation guide for install-docker-{i:02d}.",
                f"<p>Installation instructions for install-docker-{i:02d} in <ph keyref=\"product-name\"/>.</p>"
                f"<p>Run <codeph>nimbusx install --component install-docker-{i:02d}</codeph> to proceed.</p>",
                otherprops="v3",
            ),
        )
    return dup_hrefs


def generate_maps(
    install_names: list[str],
    install_v2: list[str],
    install_v3: list[str],
    admin_names: list[str],
    cmd_names: list[str],
    cmd_v2: list[str],
    cmd_v3: list[str],
    config_names: list[str],
    trouble_names: list[str],
    dup_hrefs: list[str],
) -> None:
    """Generate all DITA maps."""
    maps_dir = DEMO_DIR / "maps"

    write_dita(
        maps_dir / "install-guide.ditamap",
        ditamap_xml("install_guide", "NimbusX Installation Guide", [f"../install-guide/{n}" for n in install_names]),
    )
    write_dita(
        maps_dir / "admin-guide.ditamap",
        ditamap_xml("admin_guide", "NimbusX Administration Guide", [f"../admin-guide/{n}" for n in admin_names]),
    )
    write_dita(
        maps_dir / "command-reference.ditamap",
        ditamap_xml("command_reference", "NimbusX Command Reference", [f"../command-reference/{n}" for n in cmd_names]),
    )
    write_dita(
        maps_dir / "configuration-guide.ditamap",
        ditamap_xml("configuration_guide", "NimbusX Configuration Guide", [f"../configuration-guide/{n}" for n in config_names]),
    )
    write_dita(
        maps_dir / "troubleshooting-guide.ditamap",
        ditamap_xml("troubleshooting_guide", "NimbusX Troubleshooting Guide", [f"../troubleshooting-guide/{n}" for n in trouble_names]),
    )

    write_dita(
        maps_dir / "v2-guide.ditamap",
        ditamap_xml("v2_guide", "NimbusX v2 Guide", install_v2 + cmd_v2),
    )

    v3_all = (
        install_v3
        + [f"../admin-guide/{n}" for n in admin_names]
        + cmd_v3
        + [f"../configuration-guide/{n}" for n in config_names]
        + [f"../troubleshooting-guide/{n}" for n in trouble_names]
        + dup_hrefs
    )
    write_dita(
        maps_dir / "v3-guide.ditamap",
        ditamap_xml("v3_guide", "NimbusX v3 Guide", v3_all),
    )

    write_dita(
        maps_dir / "archive-2.0.ditamap",
        ditamap_xml("archive_2_0", "NimbusX 2.0 Archive", []),
    )

    keydefs = """<keydef keys="product-name"><topicmeta><keywords><keyword>NimbusX</keyword></keywords></topicmeta></keydef>
  <keydef keys="deploy-command"><topicmeta><keywords><keyword>nimbusx deploy</keyword></keywords></topicmeta></keydef>
  <keydef keys="nimbusx-deploy-command"><topicmeta><keywords><keyword>nimbusx deploy</keyword></keywords></topicmeta></keydef>
  <keydef keys="nimbusx-version"><topicmeta><keywords><keyword>3.0</keyword></keywords></topicmeta></keydef>"""
    write_dita(
        maps_dir / "keys.ditamap",
        ditamap_xml("keys_map", "NimbusX Keys", [], extra_inner=keydefs),
    )

    write_dita(
        maps_dir / "shared.ditamap",
        ditamap_xml(
            "shared_map",
            "NimbusX Shared Components",
            [
                "../shared/shared-warning.dita",
                "../shared/shared-note.dita",
                "../shared/shared-prereq.dita",
            ],
        ),
    )


def generate_yaml_examples() -> None:
    """Generate change YAML examples and Phase 15 new-topic DITA file."""
    deprecate_yaml = """id: deprecate-v2
type: deprecate
description: Deprecate NimbusX v2-only installation and command topics
target_version: v2
archive_map: maps/archive-2.0.ditamap
"""
    (EXAMPLES_DIR / "deprecate-v2.yaml").write_text(deprecate_yaml, encoding="utf-8")
    (DEMO_DIR / "change-deprecate-v2.yaml").write_text(deprecate_yaml, encoding="utf-8")

    cmd_change_yaml = """id: cmd-output-to-format
type: command-change
description: Rename --output flag to --format in NimbusX CLI v3
old_pattern: "--output"
new_pattern: "--format"
"""
    (EXAMPLES_DIR / "command-change-output-to-format.yaml").write_text(cmd_change_yaml, encoding="utf-8")
    (EXAMPLES_DIR / "command-change.yaml").write_text(cmd_change_yaml, encoding="utf-8")

    term_yaml = """id: terminology-dashboard-to-console
type: terminology
description: Replace dashboard with console in NimbusX UI references
old_term: "dashboard"
new_term: "console"
"""
    (EXAMPLES_DIR / "terminology-dashboard-to-console.yaml").write_text(term_yaml, encoding="utf-8")

    new_topic_yaml = """id: new-topic-install-k8s
type: new-topic
description: Add new Kubernetes operator installation topic
file: examples/new-topic-install-k8s.dita
target_map: maps/install-guide.ditamap
"""
    (EXAMPLES_DIR / "new-topic-example.yaml").write_text(new_topic_yaml, encoding="utf-8")

    write_dita(
        EXAMPLES_DIR / "new-topic-install-k8s.dita",
        topic_xml(
            "install_k8s_operator",
            "Install NimbusX Kubernetes Operator",
            "Deploy NimbusX using the official Kubernetes Operator.",
            "<p>Run <codeph>kubectl apply -f nimbusx-operator.yaml</codeph> to install.</p>",
            otherprops="v3",
        ),
    )


def main() -> None:
    """Generate the entire NimbusX demo repository."""
    if DEMO_DIR.exists():
        shutil.rmtree(DEMO_DIR)

    generate_shared()
    install_names, install_v2, install_v3 = generate_install_guide()
    admin_names = generate_admin_guide()
    cmd_names, cmd_v2, cmd_v3 = generate_command_reference()
    config_names = generate_configuration_guide()
    trouble_names = generate_troubleshooting_guide()
    dup_hrefs = generate_orphans_and_duplicates()
    generate_maps(
        install_names,
        install_v2,
        install_v3,
        admin_names,
        cmd_names,
        cmd_v2,
        cmd_v3,
        config_names,
        trouble_names,
        dup_hrefs,
    )
    generate_yaml_examples()
    print(f"Generated NimbusX demo at {DEMO_DIR}")


if __name__ == "__main__":
    main()
