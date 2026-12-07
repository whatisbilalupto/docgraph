"""Playwright 3840x2160 (4K UHD) UI capture harness for DocGraph video tutorials."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import time
from typing import Any

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts" / "scripts"
RAW_CLIPS_DIR = ROOT / "media" / "raw_clips"
MEDIA_SHOTS_DIR = ROOT / "media" / "screenshots"
DOCS_SHOTS_DIR = ROOT / "docs-site" / "docs" / "assets" / "screenshots"

CAPTURE_WIDTH = 3840
CAPTURE_HEIGHT = 2160

_CURSOR_INIT_JS = """
(() => {
  if (window.__dgCursorInstalled) return;
  window.__dgCursorInstalled = true;
  const install = () => {
    if (!document.body || document.getElementById('dg-cursor-ring')) return;
    const ring = document.createElement('div');
    ring.id = 'dg-cursor-ring';
    ring.style.cssText = [
      'position:fixed',
      'width:44px',
      'height:44px',
      'border-radius:9999px',
      'border:4px solid #4F46E5',
      'background:rgba(79,70,229,0.20)',
      'box-shadow:0 0 20px rgba(79,70,229,0.50)',
      'pointer-events:none',
      'z-index:2147483647',
      'transform:translate(-50%,-50%) scale(1)',
      'transition:transform 120ms ease-out,left 60ms linear,top 60ms linear',
      'left:-120px',
      'top:-120px',
    ].join(';');
    document.body.appendChild(ring);
    window.addEventListener('mousemove', (e) => {
      ring.style.left = e.clientX + 'px';
      ring.style.top = e.clientY + 'px';
    }, { passive: true });
    window.addEventListener('mousedown', () => {
      ring.style.transform = 'translate(-50%,-50%) scale(1.45)';
      setTimeout(() => { ring.style.transform = 'translate(-50%,-50%) scale(1)'; }, 180);
    }, { passive: true });
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', install);
  } else {
    install();
  }
})();
"""


def _render_card_png(title: str, subtitle: str, badge: str, out_png: Path) -> None:
    """Render a crisp 3840x2160 branded DocGraph title/outro card via Chromium."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    html = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 3840px; height: 2160px; overflow: hidden;
    font-family: 'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif;
    background: radial-gradient(circle at 20% 20%, #1e1b4b 0%, #0f172a 55%, #020617 100%);
    color: #f8fafc;
    display: flex; align-items: center; justify-content: center;
  }}
  .card {{
    width: 2960px; padding: 168px 192px;
    border-radius: 48px;
    border: 2px solid rgba(148, 163, 184, 0.22);
    background: rgba(15, 23, 42, 0.72);
    box-shadow: 0 64px 160px rgba(2, 6, 23, 0.65);
  }}
  .brand-row {{ display: flex; align-items: center; gap: 40px; margin-bottom: 84px; }}
  .logo {{
    width: 136px; height: 136px; border-radius: 28px;
    background: #4f46e5; color: #ffffff; font-weight: 800; font-size: 56px;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 20px 60px rgba(79, 70, 229, 0.45);
  }}
  .brand-name {{ font-size: 60px; font-weight: 700; letter-spacing: -0.02em; }}
  .pill {{
    margin-left: auto;
    padding: 20px 44px; border-radius: 999px;
    border: 2px solid rgba(129, 140, 248, 0.45);
    background: rgba(79, 70, 229, 0.18);
    color: #c7d2fe; font-size: 40px; font-weight: 600;
  }}
  h1 {{
    font-size: 136px; font-weight: 700; line-height: 1.12;
    letter-spacing: -0.03em; color: #ffffff; margin-bottom: 48px;
  }}
  p {{ font-size: 60px; color: #cbd5e1; line-height: 1.45; }}
  .footer {{
    margin-top: 112px; padding-top: 56px;
    border-top: 2px solid rgba(148, 163, 184, 0.18);
    display: flex; justify-content: space-between;
    font-size: 40px; color: #94a3b8; font-family: 'JetBrains Mono', monospace;
  }}
</style>
</head>
<body>
  <div class="card">
    <div class="brand-row">
      <div class="logo">DG</div>
      <div class="brand-name">DocGraph · DITA Workbench</div>
      <div class="pill">{badge}</div>
    </div>
    <h1>{title}</h1>
    <p>{subtitle}</p>
    <div class="footer">
      <span>SQLite Knowledge Graph · Hardened lxml · RBAC Governance</span>
      <span>whatisbilalupto.github.io/docgraph</span>
    </div>
  </div>
</body>
</html>"""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-gpu", "--disable-dev-shm-usage"])
        try:
            page = browser.new_page(viewport={"width": CAPTURE_WIDTH, "height": CAPTURE_HEIGHT})
            page.set_content(html, wait_until="load")
            page.screenshot(path=str(out_png))
        finally:
            browser.close()


def _move_cursor_to_locator(page: Page, locator: Any) -> None:
    try:
        box = locator.bounding_box(timeout=2000)
        if box:
            cx = box["x"] + box["width"] / 2
            cy = box["y"] + box["height"] / 2
            page.mouse.move(cx, cy, steps=12)
    except Exception:
        pass


def _execute_step(page: Page, step: dict[str, Any]) -> None:
    action = step.get("action")
    if action == "goto":
        page.goto(step["url"], wait_until="load", timeout=30000)
        page.wait_for_timeout(800)
    elif action == "wait":
        page.wait_for_timeout(int(step.get("ms", 800)))
    elif action == "scroll":
        y = int(step.get("y", 300))
        page.evaluate(f"window.scrollTo({{top: {y}, behavior: 'smooth'}})")
        page.wait_for_timeout(500)
    elif action == "click":
        selector = step["selector"]
        optional = bool(step.get("optional", False))
        loc = page.locator(selector).first
        try:
            loc.wait_for(state="visible", timeout=3500)
            _move_cursor_to_locator(page, loc)
            loc.click(timeout=3500)
        except Exception:
            if not optional:
                raise
    elif action == "fill":
        selector = step["selector"]
        loc = page.locator(selector).first
        loc.wait_for(state="visible", timeout=3500)
        _move_cursor_to_locator(page, loc)
        loc.fill(str(step.get("value", "")))


def capture_video_script(script_path: Path) -> dict[str, Any]:
    """Capture 3840x2160 per-segment raw clips, title/outro cards, and screenshots."""
    spec = json.loads(script_path.read_text(encoding="utf-8"))
    video_id = spec["video_id"]
    clip_dir = RAW_CLIPS_DIR / video_id
    if clip_dir.exists():
        shutil.rmtree(clip_dir)
    clip_dir.mkdir(parents=True, exist_ok=True)
    MEDIA_SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_SHOTS_DIR.mkdir(parents=True, exist_ok=True)

    title_png = clip_dir / "title_card.png"
    outro_png = clip_dir / "outro_card.png"
    _render_card_png(
        spec.get("subtitle", spec.get("title", "DocGraph")),
        spec.get("title", "DocGraph — DITA Workbench"),
        "DocGraph Admin Guide",
        title_png,
    )
    _render_card_png(
        "DocGraph — DITA Workbench",
        "LLM proposes · Graph validates · Human approves",
        "Human-in-the-Loop Safe",
        outro_png,
    )

    last_url = "http://localhost:5173/"
    captured_segments: list[dict[str, Any]] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-gpu", "--disable-dev-shm-usage"])
        try:
            for idx, seg in enumerate(spec.get("segments", [])):
                narration = (seg.get("narration") or "").strip()
                steps = seg.get("steps") or []
                if not narration and not steps:
                    continue

                seg_tmp_dir = clip_dir / f"tmp_{idx:02d}"
                seg_tmp_dir.mkdir(parents=True, exist_ok=True)
                context = browser.new_context(
                    viewport={"width": CAPTURE_WIDTH, "height": CAPTURE_HEIGHT},
                    record_video_dir=str(seg_tmp_dir),
                    record_video_size={"width": CAPTURE_WIDTH, "height": CAPTURE_HEIGHT},
                )
                context.add_init_script(_CURSOR_INIT_JS)
                page = context.new_page()
                video = page.video

                try:
                    if not any(s.get("action") == "goto" for s in steps):
                        page.goto(last_url, wait_until="load", timeout=30000)
                        page.wait_for_timeout(600)
                    for step in steps:
                        if step.get("action") == "goto":
                            last_url = step["url"]
                        _execute_step(page, step)
                    last_url = page.url

                    shot_name = seg.get("capture_screenshot")
                    if shot_name:
                        shot_path = MEDIA_SHOTS_DIR / shot_name
                        page.screenshot(path=str(shot_path), full_page=False)
                        shutil.copy2(shot_path, DOCS_SHOTS_DIR / shot_name)

                    page.wait_for_timeout(400)
                finally:
                    context.close()

                raw_path = Path(video.path())
                dest_webm = clip_dir / f"seg_{idx:02d}.webm"
                shutil.move(str(raw_path), str(dest_webm))
                shutil.rmtree(seg_tmp_dir, ignore_errors=True)
                captured_segments.append(
                    {
                        "index": idx,
                        "narration": narration,
                        "clip": str(dest_webm),
                    }
                )
        finally:
            browser.close()

    manifest = {
        "video_id": video_id,
        "voice": spec.get("voice", "af_heart"),
        "title_card": str(title_png),
        "outro_card": str(outro_png),
        "segments": captured_segments,
    }
    manifest_path = clip_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture 4K (3840x2160) Playwright UI clips for DocGraph videos.")
    parser.add_argument("video_ids", nargs="+", help="Video script IDs (without .json)")
    args = parser.parse_args()

    for vid in args.video_ids:
        script_file = SCRIPTS_DIR / f"{vid}.json"
        if not script_file.is_file():
            raise FileNotFoundError(f"Script file not found: {script_file}")
        t0 = time.monotonic()
        manifest = capture_video_script(script_file)
        print(f"Captured {vid} (3840x2160): {len(manifest['segments'])} segment clips in {time.monotonic() - t0:.1f}s")


if __name__ == "__main__":
    main()
