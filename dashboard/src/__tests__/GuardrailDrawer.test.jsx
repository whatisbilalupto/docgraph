import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import UpdateGuardrailDrawer from "../components/UpdateGuardrailDrawer.jsx";
import { parseGuardrailFile } from "../utils/guardrailParser.js";

vi.mock("../api.js", () => ({
  docgraphClient: {
    extractRulesFromDoc: vi.fn(),
    saveAndReAuditGuardrails: vi.fn(),
  },
}));

import { docgraphClient } from "../api.js";

const BASE_RULES = [
  {
    id: "no-legacy-cli",
    category: "terminology",
    pattern: "--legacy-init",
    replacement: "--bootstrap",
    severity: "block",
  },
];

describe("UpdateGuardrailDrawer & guardrailParser", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("validates .yaml and .json schemas and rejects invalid severity", () => {
    const parsedJson = parseGuardrailFile(
      "rules.json",
      JSON.stringify([{ id: "r2", category: "style", pattern: "foo", replacement: "bar", severity: "warn" }])
    );
    expect(parsedJson).toHaveLength(1);
    expect(parsedJson[0].severity).toBe("warn");

    expect(() =>
      parseGuardrailFile(
        "bad.yaml",
        `rules:\n  - id: bad-rule\n    category: style\n    pattern: foo\n    replacement: bar\n    severity: critical\n`
      )
    ).toThrow(/invalid severity/i);
  });

  it("merges uploaded .yaml ruleset into Visual List and Raw YAML, then saves & re-audits", async () => {
    docgraphClient.saveAndReAuditGuardrails.mockResolvedValue({
      saved: true,
      rules: BASE_RULES,
      audit: { topics_scanned: 533, block_count: 1, warn_count: 0, pr_gate_status: "blocked" },
      pr_gate_status: "blocked",
    });
    const onSaved = vi.fn();
    const onClose = vi.fn();

    render(
      <UpdateGuardrailDrawer
        open
        initialRules={BASE_RULES}
        provider="ollama"
        onClose={onClose}
        onSaved={onSaved}
      />
    );

    const yamlText = `rules:\n  - id: prefer-v3\n    category: versioning\n    pattern: "v2\\\\.0"\n    replacement: "v3.0"\n    severity: warn\n`;
    const yamlFile = new File([yamlText], "custom.yaml", { type: "text/yaml" });
    yamlFile.text = async () => yamlText;

    const input = screen.getByTestId("guardrail-ruleset-upload");
    fireEvent.change(input, { target: { files: [yamlFile] } });

    expect(await screen.findByDisplayValue("prefer-v3")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Raw YAML/i }));
    expect(screen.getByLabelText("Raw YAML Ruleset").value).toContain("prefer-v3");

    fireEvent.click(screen.getByRole("button", { name: /Save & Re-Audit/i }));
    await waitFor(() => expect(docgraphClient.saveAndReAuditGuardrails).toHaveBeenCalledTimes(1));
    expect(onSaved).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("disables .pdf/.md upload with inline notice when provider is rule-based-offline", () => {
    render(
      <UpdateGuardrailDrawer
        open
        initialRules={BASE_RULES}
        provider="rule-based-offline"
        onClose={vi.fn()}
        onSaved={vi.fn()}
      />
    );

    expect(screen.getByTestId("offline-styleguide-notice")).toBeInTheDocument();
    expect(screen.getByTestId("guardrail-styleguide-upload")).toBeDisabled();
  });

  it("routes .md styleguide upload through docgraphClient.extractRulesFromDoc when LLM connected", async () => {
    docgraphClient.extractRulesFromDoc.mockResolvedValue({
      rules: [
        {
          id: "style-old-cli",
          category: "styleguide",
          pattern: "old-cli",
          replacement: "new-cli",
          severity: "warn",
        },
      ],
    });

    render(
      <UpdateGuardrailDrawer
        open
        initialRules={BASE_RULES}
        provider="ollama"
        onClose={vi.fn()}
        onSaved={vi.fn()}
      />
    );

    const mdFile = new File(["Use `new-cli` instead of `old-cli`."], "style.md", { type: "text/markdown" });
    fireEvent.change(screen.getByTestId("guardrail-styleguide-upload"), {
      target: { files: [mdFile] },
    });

    await waitFor(() => expect(docgraphClient.extractRulesFromDoc).toHaveBeenCalledWith(mdFile));
    expect(await screen.findByDisplayValue("style-old-cli")).toBeInTheDocument();
    expect(screen.getByText(/Review these extracted rules before saving/i)).toBeInTheDocument();
  });
});
