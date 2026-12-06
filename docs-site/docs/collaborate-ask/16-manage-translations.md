# Manage translations

Track element-level XLIFF translation impact across target locales so only modified XML elements trigger re-translation.

## Video walkthrough

<div class="dg-video-wrap">
  <video controls preload="metadata" poster="../../assets/screenshots/16-translation.png">
    <source src="../../assets/videos/14-feature-translation.mp4" type="video/mp4">
    Your browser does not support HTML5 video playback.
  </video>
</div>

## View translation status

1. Select **Translation** in the **Governance & V2** navigation section.
2. Inspect the per-locale summary chips (`de-DE`, `fr-FR`, and configured targets) displaying `valid` and `invalid` unit counts from `GET /api/translation-status`.
3. Optionally enter a **Topic ID** or **Change ID** filter to narrow down **Tracked XLIFF Translation Units** and **Invalidated Elements**.

## Find missing translations

1. Review any rows marked `stale` or `missing` in the **Tracked XLIFF Translation Units** table after applying source edits in **Changes** or **Refactor**.
2. Click **Export XLIFF Impact** (`GET /api/translation-export`) to download a JSON/CSV bundle of elements requiring localization review.
3. Optionally ask the **Translation AI Query** assistant to locate impacted localized strings before opening an update request.

<figure class="dg-shot-wrap">
  <img src="../../assets/screenshots/16-translation.png" alt="Translation Impact view showing locale chips and XLIFF unit status table (1080p placeholder)">
  <figcaption>Translation Impact dashboard (<code>./media/screenshots/16-translation.png</code>).</figcaption>
</figure>
