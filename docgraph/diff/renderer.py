"""Playwright-backed HTML-to-PNG renderer for DocGraph Visual Diff."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class RendererNotAvailable(RuntimeError):
    """Raised when headless browser rendering (Playwright) is not available."""


def parse_viewport(viewport: str | tuple[int, int] | dict[str, int] | None) -> tuple[int, int]:
    """Normalize viewport specification into (width, height)."""
    if viewport is None:
        return (1280, 800)
    if isinstance(viewport, dict):
        return (int(viewport.get("width", 1280)), int(viewport.get("height", 800)))
    if isinstance(viewport, (tuple, list)) and len(viewport) == 2:
        return (int(viewport[0]), int(viewport[1]))
    raw = str(viewport).strip().lower()
    if "x" in raw:
        w_str, h_str = raw.split("x", 1)
        return (int(w_str), int(h_str))
    return (1280, 800)


def format_viewport(viewport: str | tuple[int, int] | dict[str, int] | None) -> str:
    """Format viewport consistently as '<width>x<height>'."""
    w, h = parse_viewport(viewport)
    return f"{w}x{h}"


def _render_via_playwright(
    html_file: Path,
    out_file: Path,
    width: int,
    height: int,
) -> Path:
    """Invoke Playwright Chromium synchronously to render html_file to out_file."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RendererNotAvailable(
            "Playwright is not installed; install playwright or supply a pre-rendered PNG."
        ) from exc

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": width, "height": height})
                page.goto(html_file.resolve().as_uri(), wait_until="load")
                page.screenshot(path=str(out_file), full_page=False)
            finally:
                browser.close()
    except RendererNotAvailable:
        raise
    except Exception as exc:
        raise RendererNotAvailable(f"Playwright rendering failed: {exc}") from exc

    return out_file


def render_html_to_png(
    html_path: Path | str,
    output_png: Path | str,
    viewport: str | tuple[int, int] | dict[str, int] = (1280, 800),
) -> Path:
    """Render a local HTML file to a PNG image using Playwright when available."""
    html_file = Path(html_path)
    if not html_file.is_file():
        raise FileNotFoundError(f"HTML file not found: '{html_path}'")
    out_file = Path(output_png)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    width, height = parse_viewport(viewport)
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid viewport dimensions: {width}x{height}")
    return _render_via_playwright(html_file, out_file, width, height)
