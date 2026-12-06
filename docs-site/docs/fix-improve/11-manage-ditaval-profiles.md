# Manage Ditaval profiles

Register `.ditaval` conditional processing profiles, catch links that break only inside specific product editions, and validate attributes against `subjectScheme` taxonomies.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/11-ditaval.png">
    <source src="../../assets/videos/08-feature-ditaval.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Create a Ditaval profile

1. Select **DITAVAL** in the **V3 Governance** navigation section (or navigate to `/ditaval`).
2. In **Register DITAVAL Profile**, enter the repository-relative path to your `.ditaval` XML file (for example, `profiles/cloud-starter.ditaval`).
3. Click **Parse & Save Profile** (`POST /api/ditaval/parse`) to extract `<prop>` include/exclude rules and persist the profile in SQLite `ditaval_profiles`.

## Filter content with Ditaval

1. Select your saved profile from **Saved Profiles** (`GET /api/ditaval/profiles?repo_id=1`).
2. Click **Run Deliverable Health Check** (`POST /api/health?ditaval_profile_id=<id>`) to compare **Global Broken**, **In Profile**, and **Broken Only In Profile** links (for example, a visible Cloud topic linking to a `@product="enterprise"` target).
3. Click **Validate Taxonomy** (`POST /api/taxonomy/validate`) to check topic attributes against `subjectScheme.ditamap` and view `difflib` spelling suggestions (such as `enterprize` &rarr; `enterprise`).

## Preview filtered output

1. Query `POST /api/impact?ditaval_profile_id=<id>` to inspect `global_impact`, `filtered_impact`, and `excluded_by_filter` counts for any change specification.
2. Pass `?ditaval_profile_id=<id>` to `POST /api/build` to execute a targeted DITA-OT build with `--filter=<ditaval_file>` automatically appended.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/11-ditaval.png" alt="DITAVAL profiles, deliverable link health, and subjectScheme taxonomy validation (4K UHD screenshot)">
  <figcaption>DITAVAL &amp; Taxonomy Workbench (<code>./media/screenshots/11-ditaval.png</code>).</figcaption>
</figure>
