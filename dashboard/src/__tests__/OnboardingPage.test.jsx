import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import OnboardingPage from "../pages/OnboardingPage.jsx";

vi.mock("../api.js", () => ({
  apiGet: vi.fn(),
  apiPostJson: vi.fn(),
}));

import { apiGet, apiPostJson } from "../api.js";

describe("OnboardingPage (A1-A20)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    apiGet.mockImplementation((path) => {
      if (path === "/onboarding/status") {
        return Promise.resolve({
          repo_path: "D:\\n8n\\docgraph\\examples\\nimbusx-demo",
          indexed: true,
          stats: { topics: 533, maps: 10, edges: 1494, keys: 4 },
        });
      }
      if (path === "/onboarding/browse") {
        return Promise.resolve({
          current_path: "D:\\n8n\\docgraph\\examples",
          parent_path: "D:\\n8n\\docgraph",
          workspace_root: "D:\\n8n\\docgraph",
          drives: ["C:\\", "D:\\"],
          entries: [
            { name: "sample-dita", path: "D:\\n8n\\docgraph\\examples\\sample-dita", has_git: false, dita_count: 4 },
            { name: "empty", path: "D:\\n8n\\docgraph\\examples\\empty", has_git: false, dita_count: 0 },
          ],
        });
      }
      return Promise.resolve({});
    });
  });

  it("opens folder browser modal, highlights row on click, preserves path on Cancel (A2, A20)", async () => {
    // Ensure backend fallback works even when window.showDirectoryPicker is undefined (A20)
    expect(window.showDirectoryPicker).toBeUndefined();

    render(<OnboardingPage onNavigate={vi.fn()} />);
    const input = await screen.findByPlaceholderText(/examples\/nimbusx-demo/i);
    await waitFor(() => expect(input.value).toBe("D:\\n8n\\docgraph\\examples\\nimbusx-demo"));

    fireEvent.click(screen.getByRole("button", { name: /Browse Folders/i }));
    const dialog = await screen.findByRole("dialog", { name: /Select Local Folder/i });
    expect(dialog).toBeInTheDocument();

    const row = screen.getByText("sample-dita").closest("div[class*='cursor-pointer']");
    fireEvent.click(row);
    expect(screen.getByText(/Selected: D:\\n8n\\docgraph\\examples\\sample-dita/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Cancel$/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(input.value).toBe("D:\\n8n\\docgraph\\examples\\nimbusx-demo");
  });

  it("selects folder via Open This Folder, updates Local Folder Path, and indexes (A1, A12)", async () => {
    apiPostJson.mockResolvedValue({
      connected: true,
      empty_dita: false,
      provider: "local",
      repo_path: "D:\\n8n\\docgraph\\examples\\sample-dita",
      files_scanned: 4,
      topics_count: 3,
      maps_count: 1,
      edges_count: 5,
    });

    render(<OnboardingPage onNavigate={vi.fn()} />);
    const input = await screen.findByPlaceholderText(/examples\/nimbusx-demo/i);
    await waitFor(() => expect(input.value).toContain("nimbusx-demo"));

    fireEvent.click(screen.getByRole("button", { name: /Browse Folders/i }));
    await screen.findByRole("dialog");

    const row = screen.getByText("sample-dita").closest("div[class*='cursor-pointer']");
    fireEvent.doubleClick(row);

    await waitFor(() => expect(apiPostJson).toHaveBeenCalledWith("/onboarding/connect", expect.objectContaining({
      local_path: "D:\\n8n\\docgraph\\examples\\sample-dita",
    })));
    await waitFor(() => expect(input.value).toBe("D:\\n8n\\docgraph\\examples\\sample-dita"));
    expect(await screen.findByText(/Connected LOCAL \(3 topics, 1 maps\)/i)).toBeInTheDocument();
  });

  it("shows clear warning when folder has no DITA files instead of fake success (A4, A5)", async () => {
    apiPostJson.mockResolvedValue({
      connected: false,
      empty_dita: true,
      warning: "No DITA files found in D:\\Youtube.",
      repo_path: "D:\\Youtube",
      topics_count: 0,
      maps_count: 0,
    });

    render(<OnboardingPage onNavigate={vi.fn()} />);
    const input = await screen.findByPlaceholderText(/examples\/nimbusx-demo/i);
    fireEvent.change(input, { target: { value: "D:\\Youtube" } });
    fireEvent.click(screen.getByRole("button", { name: /Open Local Folder/i }));

    const alerts = await screen.findAllByRole("alert");
    expect(alerts.some((a) => /No DITA files found/i.test(a.textContent))).toBe(true);
    expect(screen.queryByText(/Connected LOCAL \(0 topics/i)).not.toBeInTheDocument();
  });

  it("validates empty path (A15) and prevents double-click spam requests (A14)", async () => {
    let resolveConnect;
    apiPostJson.mockImplementation(
      () => new Promise((resolve) => { resolveConnect = resolve; })
    );

    render(<OnboardingPage onNavigate={vi.fn()} />);
    const input = await screen.findByPlaceholderText(/examples\/nimbusx-demo/i);
    await waitFor(() => expect(input.value).not.toBe(""));

    fireEvent.change(input, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: /Open Local Folder/i }));
    expect((await screen.findAllByText(/Choose a DITA folder to continue/i)).length).toBeGreaterThan(0);
    expect(apiPostJson).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: "D:\\n8n\\docgraph\\examples\\sample-dita" } });
    const openBtn = screen.getByRole("button", { name: /Open Local Folder/i });
    fireEvent.click(openBtn);
    fireEvent.click(openBtn);
    expect(apiPostJson).toHaveBeenCalledTimes(1);
    expect(openBtn).toBeDisabled();

    resolveConnect({
      connected: true,
      empty_dita: false,
      provider: "local",
      repo_path: "D:\\n8n\\docgraph\\examples\\sample-dita",
      topics_count: 3,
      maps_count: 1,
    });
    await waitFor(() => expect(openBtn).not.toBeDisabled());
  });

  it("opens GitHub and GitLab setup panels with validation and clean Hide (A17, A18, A19)", async () => {
    render(<OnboardingPage onNavigate={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Connect GitHub/i }));
    expect(screen.getByText(/GitHub Repository Setup/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Clone & Open/i }));
    expect((await screen.findAllByText(/Enter a GitHub repository URL/i)).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: /Connect GitLab/i }));
    expect(screen.getByText(/GitLab Repository Setup/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Hide$/i }));
    expect(screen.queryByTestId("provider-connect-panel")).not.toBeInTheDocument();
  });

  it("prevents duplicate requests when double-clicking Open This Folder and sends provider='local' (A14)", async () => {
    let resolveConnect;
    apiPostJson.mockImplementation(
      () => new Promise((resolve) => { resolveConnect = resolve; })
    );

    render(<OnboardingPage onNavigate={vi.fn()} />);
    await screen.findByPlaceholderText(/examples\/nimbusx-demo/i);

    fireEvent.click(screen.getByRole("button", { name: /Connect GitHub/i }));
    fireEvent.click(screen.getByRole("button", { name: /Open from local/i }));
    const dialog = await screen.findByRole("dialog", { name: /Select Local Folder/i });
    const row = within(dialog).getByText("sample-dita");
    fireEvent.click(row);

    const openThisBtn = within(dialog).getByRole("button", { name: /Open This Folder/i });
    fireEvent.click(openThisBtn);
    fireEvent.click(openThisBtn);

    expect(apiPostJson).toHaveBeenCalledTimes(1);
    expect(apiPostJson).toHaveBeenCalledWith(
      "/onboarding/connect",
      expect.objectContaining({
        provider: "local",
        local_path: "D:\\n8n\\docgraph\\examples\\sample-dita",
        repo_url: "",
      })
    );

    resolveConnect({
      connected: true,
      empty_dita: false,
      provider: "local",
      repo_path: "D:\\n8n\\docgraph\\examples\\sample-dita",
      topics_count: 3,
      maps_count: 1,
    });
    expect(await screen.findByText(/Connected LOCAL \(3 topics, 1 maps\)/i)).toBeInTheDocument();
  });
});
