"""DocGraph Visual Diff package."""

from docgraph.diff.baseline import (
    approve_diff,
    get_baseline,
    list_baselines,
    list_diff_results,
    record_diff_result,
    save_baseline,
)
from docgraph.diff.comparator import compare_images, create_solid_png, read_png_rgba, write_png_rgba
from docgraph.diff.renderer import RendererNotAvailable, format_viewport, parse_viewport, render_html_to_png

__all__ = [
    "RendererNotAvailable",
    "approve_diff",
    "compare_images",
    "create_solid_png",
    "format_viewport",
    "get_baseline",
    "list_baselines",
    "list_diff_results",
    "parse_viewport",
    "read_png_rgba",
    "record_diff_result",
    "render_html_to_png",
    "save_baseline",
    "write_png_rgba",
]
