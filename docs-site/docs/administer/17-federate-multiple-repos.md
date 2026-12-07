# Federate multiple repos

Connect multiple DITA repositories through `config/repos.yaml`, inspect cross-repository `@conref` and `<xref>` links, and sequence cross-repo pull requests safely.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/17-federation.png">
    <source src="../../assets/videos/15-feature-multirepo-federation.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Add a repo

1. Open `config/repos.yaml` (or enable **Federation** during **Connect Repo** onboarding) and register each repository's `name`, `path`, and priority role (for example, shared component repos before consumer guides).
2. Select **Federation** in the **Governance & V2** navigation section to view all configured repositories (`GET /api/federation/repos`).
3. Click **Plan Multi-Repo PRs** (`POST /api/federation/plan`) to order pull requests so upstream component repositories update before downstream product guides.

## View cross-repo links

1. Switch to **Graph Explorer** and select a federated repository from the **Repo Scope** selector (`GET /api/federation/graph`).
2. Inspect cross-repo `@conref` and `<xref>` edges linking topics across repository boundaries.
3. Click **Execute Step** in **Federation** (`POST /api/federation/execute`) after approving each ordered repository PR.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/17-federation.png" alt="Federation multi-repo PR batching and dependency overview (4K UHD screenshot)">
  <figcaption>Federation multi-repo planner (<code>./media/screenshots/17-federation.png</code>).</figcaption>
</figure>
