# Automate with the Doc Bot

Connect GitHub or GitLab webhooks to automatically analyze pull requests, flag broken links or missing approvals, and enforce lead sign-off before merge.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/18-bot.png">
    <source src="../../assets/videos/16-feature-bot.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Create a bot rule

1. Select **Settings** in the **Workspace** section of the left sidebar and open the **Bot** tab.
2. Configure **Max PR Files** (for example, `50`), **Timeout (sec)** (`120`), and click **Save Bot Config** (`POST /api/settings/bot`).
3. Set `GITHUB_WEBHOOK_SECRET` in your environment and point your repository webhook to `POST /webhook/github` (or `POST /webhook/gitlab`).

## View bot runs

1. Select **PR Bot** in the **Governance & V2** navigation section (`GET /api/bot/prs`).
2. Inspect the list of analyzed pull requests, modified DITA files, impacted map counts, and DITA-OT build summaries.
3. Select a pending PR and click **Approve PR** (`POST /api/bot/prs/{pr_number}/approve`) or **Reject PR** (`POST /api/bot/prs/{pr_number}/reject`) as an authorized reviewer.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/18-bot.png" alt="PR Bot run inspector showing webhook checks and approval controls (1080p placeholder)">
  <figcaption>PR Bot dashboard (<code>./media/screenshots/18-bot.png</code>).</figcaption>
</figure>
