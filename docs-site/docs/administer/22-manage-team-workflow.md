# Manage team workflow

Enforce role-based access control (RBAC) and human-in-the-loop approval chains before automated or AI-assisted DITA edits modify repository files.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/22-team-workflow.png">
    <source src="../../assets/videos/22-admin-permissions-workflow.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Set up review and approve workflow

1. Select **Settings** &rarr; **RBAC** in the left sidebar (`GET /api/settings/rbac`).
2. Assign each team member a governance role (`writer`, `lead`, or `admin`) in `config/rbac.yaml`:

   ```yaml
   users:
     alice: writer
     bob: lead
     carol: admin
   block_self_approval: true
   ```

3. Keep **Block self-approval** checked so the author of a `change_id` cannot approve their own change, then click **Save RBAC Config** (`POST /api/settings/rbac`).
4. In **Changes**, writers preview impact (`POST /api/impact`) and request sign-off, while leads/admins approve (`POST /api/approve`) or reject (`POST /api/reject`) from the **RBAC Approvals** panel before calling `POST /api/apply` with `approval: true`.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/22-team-workflow.png" alt="RBAC role configuration and Changes approval gate workflow (1080p placeholder)">
  <figcaption>RBAC &amp; Approval workflow controls (<code>./media/screenshots/22-team-workflow.png</code>).</figcaption>
</figure>
