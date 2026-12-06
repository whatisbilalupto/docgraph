# Deploy docs to GitHub Pages

Build the MkDocs Material Admin Guide cleanly and publish it to `https://whatisbilalupto.github.io/docgraph/` using GitHub Actions.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/27-deploy-pages.png">
    <source src="../../assets/videos/25-admin-release-deploy.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Build the docs site

1. Verify `docs-site/mkdocs.yml` sets `site_url: https://whatisbilalupto.github.io/docgraph/`, `repo_url: https://github.com/whatisbilalupto/docgraph`, and `use_directory_urls: true`.
2. Build the static site locally and confirm zero errors:

   ```bash
   cd docs-site
   ../.venv-docs/Scripts/mkdocs.exe build
   ```

3. Preview locally at `http://127.0.0.1:8001/` before pushing:

   ```bash
   ../.venv-docs/Scripts/mkdocs.exe serve -a 127.0.0.1:8001
   ```

## Deploy to GitHub Pages

1. Commit and push changes on `feat/docs-videos` or merge to `main` to trigger `.github/workflows/deploy-docs.yml`.
2. In your GitHub repository (`whatisbilalupto/docgraph`), open **Settings** &rarr; **Pages**, set **Source** to **Deploy from a branch**, select branch **`gh-pages`** and folder **`/ (root)`**, and save.
3. Wait for the workflow (`mkdocs gh-deploy --force --clean`) to turn green and open `https://whatisbilalupto.github.io/docgraph/`.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/27-deploy-pages.png" alt="MkDocs Material Admin Guide rendered cleanly for GitHub Pages (4K UHD screenshot)">
  <figcaption>Built MkDocs Material Admin Guide (<code>./media/screenshots/27-deploy-pages.png</code>).</figcaption>
</figure>
