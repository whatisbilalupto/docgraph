# See what changed

Analyze the transitive blast radius of a proposed change specification (`change.yaml`), preview pull request diffs safely, and review version-to-version impact before writing files.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/06-changes.png">
    <source src="../../assets/videos/03-feature-changes.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## View recent changes

1. Select **Changes** in the **Workbench** section of the left sidebar.
2. Inspect the **Active Change Specifications** table populated from `GET /api/changes/presets` showing each `change_id`, change type (`deprecate`, `command_change`, `terminology_change`, `version_bump`), author, and approval state.
3. Select a preset row to load its YAML specification into the change editor and automatically calculate transitive impact via `POST /api/impact`.

## Compare two versions

1. Review the **Impacted Topics** breakdown showing classification buckets: `auto-fixable`, `needs-review`, `keep-as-is`, and `needs-screenshot`.
2. Optionally pass a `?ditaval_profile_id=<id>` query in the **DITAVAL** view or change YAML to compare global impact against a deliverable profile.
3. Click **Preview PR** to execute a zero-mutation dry run (`POST /api/apply` with `dry_run: true`) and verify the exact count of modified files and generated branches before requesting approval.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/06-changes.png" alt="Changes and Impact view with active change specs and dry-run PR preview (1080p placeholder)">
  <figcaption>Changes &amp; Impact dry-run preview (<code>./media/screenshots/06-changes.png</code>).</figcaption>
</figure>
