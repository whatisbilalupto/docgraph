# Collaborate on docs

Coordinate multi-author reviews using element-anchored comments, in-memory presence badges, and 15-minute topic edit locks.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/14-collab.png">
    <source src="../../assets/videos/10-feature-collab.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## Add a comment

1. Select **Collaboration** in the **V3 Governance** navigation section (or navigate to `/collab`).
2. Optionally type a **Filter by topic ID** value and click **Refresh** (`GET /api/collab/comments`).
3. Under **Add Review Comment**, enter the **Topic ID**, optional **Element anchor**, **Author**, and **Comment Body**, then click **Post Comment** (`POST /api/collab/comments`).

## Resolve a comment

1. Locate the open comment in **Topic Review Comments**.
2. Click **Resolve** (`POST /api/collab/comments/resolve`) to mark the thread as **Resolved** and record the resolver in SQLite `collab_comments`.

## Lock and unlock a topic

1. In **Edit Lock Manager**, enter the **Topic ID** and your **User** name.
2. Click **Acquire Lock** (`POST /api/collab/lock`) to reserve exclusive editing rights for 15 minutes (`900` seconds TTL); competing users receive an `HTTP 409` conflict notice showing the current owner.
3. Click **Unlock** (`POST /api/collab/unlock`) when your edits are complete.

## View who is online

1. Enter your **Topic ID** and **User**, then click **Broadcast Presence** (`GET /api/collab/presence`).
2. Check the **Active Presence** strip at the top to see all non-expired collaborator pills (`viewing` / `editing`).

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/14-collab.png" alt="Collaboration & Review workspace with comments feed, presence strip, and lock manager (4K UHD screenshot)">
  <figcaption>Collaboration &amp; Review workspace (<code>./media/screenshots/14-collab.png</code>).</figcaption>
</figure>
