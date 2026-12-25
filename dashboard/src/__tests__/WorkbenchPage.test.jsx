import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi, afterEach } from "vitest";
import WorkbenchPage from "../pages/WorkbenchPage.jsx";
import { docgraphClient } from "../api/docgraphClient.ts";

describe("WorkbenchPage — block editor, slash commands, AI agent & approval gate", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("loads topics, opens slash-command menu on '/', and inserts /callout block", async () => {
    vi.spyOn(docgraphClient, "listTopics").mockResolvedValue({
      total: 1,
      topics: [
        {
          node_key: "topics/demo.dita|NimbusX|v3.0",
          id: "demo",
          title: "Demo Topic",
          file_path: "topics/demo.dita",
        },
      ],
    });
    vi.spyOn(docgraphClient, "getTopicContent").mockResolvedValue({
      file_path: "topics/demo.dita",
      content: `<concept id="demo"><title>Demo Topic</title><conbody><p>Intro</p></conbody></concept>`,
    });
    vi.spyOn(docgraphClient, "recordPageView").mockResolvedValue({ recorded: true });

    const user = userEvent.setup();
    render(<WorkbenchPage />);

    const editor = await screen.findByTestId("workbench-editor-textarea");
    await waitFor(() => expect(editor.value).toContain("Demo Topic"));

    await user.click(editor);
    await user.type(editor, " /");
    const menu = await screen.findByTestId("slash-command-menu");
    expect(menu).toBeInTheDocument();

    // Verify all 7 slash commands are present
    for (const cmd of ["callout", "codegroup", "steps", "api", "conref", "heading", "note"]) {
      expect(menu.querySelector(`[data-command="${cmd}"]`)).toBeInTheDocument();
    }

    await user.click(menu.querySelector('[data-command="callout"]'));
    await waitFor(() => expect(editor.value).toContain('<note type="important">'));
    expect(screen.getByTestId("workbench-preview").textContent).toContain("Key callout message");
  });

  it("toggles DITA XML and Markdown/MDX formats", async () => {
    vi.spyOn(docgraphClient, "listTopics").mockResolvedValue({ total: 0, topics: [] });
    vi.spyOn(docgraphClient, "getTopicContent").mockRejectedValue(new Error("none"));
    vi.spyOn(docgraphClient, "recordPageView").mockResolvedValue({ recorded: true });

    const user = userEvent.setup();
    render(<WorkbenchPage />);

    const mdxTab = screen.getByRole("tab", { name: "Markdown / MDX" });
    await user.click(mdxTab);
    expect(mdxTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("workbench-preview").textContent).toContain("Markdown / MDX");
  });

  it("runs In-Editor AI Agent and applies suggestion diff", async () => {
    vi.spyOn(docgraphClient, "listTopics").mockResolvedValue({ total: 0, topics: [] });
    vi.spyOn(docgraphClient, "getTopicContent").mockResolvedValue({
      file_path: "topics/a.dita",
      content: "<concept id=\"a\"><title>Old</title></concept>",
    });
    vi.spyOn(docgraphClient, "recordPageView").mockResolvedValue({ recorded: true });
    const aiSpy = vi.spyOn(docgraphClient, "runEditorAi").mockResolvedValue({
      mode: "rewrite",
      suggestion: "<concept id=\"a\"><title>Improved Title</title></concept>",
      diff: "- <title>Old</title>\n+ <title>Improved Title</title>",
      rationale: "Tightened heading clarity.",
    });

    const user = userEvent.setup();
    render(<WorkbenchPage />);
    const editor = await screen.findByTestId("workbench-editor-textarea");
    await waitFor(() => expect(editor.value).toContain("Old"));

    await user.click(screen.getByRole("button", { name: /Rewrite/i }));
    expect(aiSpy).toHaveBeenCalledWith(expect.objectContaining({ mode: "rewrite" }));
    expect(await screen.findByTestId("ai-suggestion-panel")).toBeInTheDocument();

    await user.click(screen.getByTestId("apply-ai-suggestion"));
    expect(editor.value).toContain("Improved Title");
  });

  it("gates Save Topic behind explicit approval=true confirmation", async () => {
    vi.spyOn(docgraphClient, "listTopics").mockResolvedValue({ total: 0, topics: [] });
    vi.spyOn(docgraphClient, "getTopicContent").mockResolvedValue({
      file_path: "topics/a.dita",
      content: "<concept id=\"a\"><title>Safe</title></concept>",
    });
    vi.spyOn(docgraphClient, "recordPageView").mockResolvedValue({ recorded: true });
    const saveSpy = vi.spyOn(docgraphClient, "saveTopicContent").mockResolvedValue({
      saved: true,
      file_path: "topics/a.dita",
    });

    const user = userEvent.setup();
    render(<WorkbenchPage />);
    await screen.findByTestId("workbench-editor-textarea");

    await user.click(screen.getByTestId("workbench-save-btn"));
    expect(saveSpy).not.toHaveBeenCalled();

    await user.click(screen.getByTestId("workbench-confirm-save"));
    await waitFor(() =>
      expect(saveSpy).toHaveBeenCalledWith(expect.objectContaining({ approval: true, actor: "human" }))
    );
  });

  it("submits Was this page helpful? feedback", async () => {
    vi.spyOn(docgraphClient, "listTopics").mockResolvedValue({ total: 0, topics: [] });
    vi.spyOn(docgraphClient, "getTopicContent").mockResolvedValue({
      file_path: "topics/a.dita",
      content: "<concept id=\"a\"><title>Safe</title></concept>",
    });
    vi.spyOn(docgraphClient, "recordPageView").mockResolvedValue({ recorded: true });
    const fbSpy = vi.spyOn(docgraphClient, "submitFeedback").mockResolvedValue({ saved: true });

    const user = userEvent.setup();
    render(<WorkbenchPage />);
    await screen.findByTestId("page-feedback-widget");
    await user.click(screen.getByRole("button", { name: "Yes, page was helpful" }));
    await waitFor(() =>
      expect(fbSpy).toHaveBeenCalledWith(expect.objectContaining({ helpful: true, source: "page" }))
    );
  });
});
