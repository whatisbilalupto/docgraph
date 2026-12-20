"""Tests for DocGraph Visual Diff (`docgraph/diff/`) and V3 UI pages."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from docgraph.api.main import create_app
from docgraph.diff import (
    RendererNotAvailable,
    approve_diff,
    compare_images,
    create_solid_png,
    format_viewport,
    get_baseline,
    list_baselines,
    parse_viewport,
    render_html_to_png,
    save_baseline,
)

DASHBOARD_SRC = Path(__file__).resolve().parent.parent / "dashboard" / "src"


def test_viewport_parse_and_format() -> None:
    assert parse_viewport("1280x800") == (1280, 800)
    assert parse_viewport((800, 600)) == (800, 600)
    assert format_viewport({"width": 1024, "height": 768}) == "1024x768"


def test_render_html_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        render_html_to_png(tmp_path / "missing.html", tmp_path / "out.png")


def test_render_html_without_playwright_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    html = tmp_path / "topic.html"
    html.write_text("<html><body><h1>Hello</h1></body></html>", encoding="utf-8")

    import builtins

    real_import = builtins.__import__

    def _no_pw(name, *args, **kwargs):
        if name.startswith("playwright"):
            raise ImportError("playwright not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_pw)
    with pytest.raises(RendererNotAvailable):
        render_html_to_png(html, tmp_path / "out.png")


def test_render_html_mocked_playwright(tmp_path: Path) -> None:
    html = tmp_path / "topic.html"
    html.write_text("<html><body><h1>Install</h1></body></html>", encoding="utf-8")
    out_png = tmp_path / "rendered.png"

    def _fake_render(h_path: Path, o_path: Path, w: int, h: int) -> Path:
        assert w == 1280 and h == 800
        return create_solid_png(o_path, 20, 20, (240, 240, 240, 255))

    with patch("docgraph.diff.renderer._render_via_playwright", side_effect=_fake_render):
        result = render_html_to_png(html, out_png, viewport=(1280, 800))
    assert result.is_file()


def test_compare_identical_images(tmp_path: Path) -> None:
    p1 = create_solid_png(tmp_path / "a.png", 10, 10, (100, 150, 200, 255))
    p2 = create_solid_png(tmp_path / "b.png", 10, 10, (100, 150, 200, 255))

    res = compare_images(p1, p2, threshold=0.1)
    assert res["diff_pixels"] == 0
    assert res["diff_score"] == 0.0
    assert res["passed"] is True
    assert Path(res["diff_image_path"]).is_file()


def test_compare_within_and_over_threshold(tmp_path: Path) -> None:
    base = create_solid_png(tmp_path / "base.png", 10, 10, (255, 255, 255, 255))
    small_change = create_solid_png(
        tmp_path / "small.png",
        10,
        10,
        (255, 255, 255, 255),
        patch=(0, 0, 2, 2, (0, 0, 0, 255)),  # 4/100 = 0.04
    )
    large_change = create_solid_png(
        tmp_path / "large.png",
        10,
        10,
        (255, 255, 255, 255),
        patch=(0, 0, 5, 5, (0, 0, 0, 255)),  # 25/100 = 0.25
    )

    res_pass = compare_images(base, small_change, threshold=0.1)
    assert res_pass["diff_pixels"] == 4
    assert res_pass["diff_score"] == pytest.approx(0.04)
    assert res_pass["passed"] is True

    res_fail = compare_images(base, large_change, threshold=0.1)
    assert res_fail["diff_pixels"] == 25
    assert res_fail["diff_score"] == pytest.approx(0.25)
    assert res_fail["passed"] is False


def test_compare_dimension_mismatch(tmp_path: Path) -> None:
    p1 = create_solid_png(tmp_path / "s1.png", 10, 10, (10, 20, 30, 255))
    p2 = create_solid_png(tmp_path / "s2.png", 12, 10, (10, 20, 30, 255))

    res = compare_images(p1, p2, threshold=0.1)
    assert res["total_pixels"] == 120
    assert res["diff_pixels"] == 20
    assert res["passed"] is False


def test_baseline_crud_per_repo_topic_viewport(tmp_path: Path) -> None:
    db = tmp_path / "docgraph.db"
    save_baseline(db, repo_id=1, topic_id="intro", viewport="1280x800", image_path="/tmp/a.png")
    save_baseline(db, repo_id=1, topic_id="intro", viewport="375x667", image_path="/tmp/m.png")
    save_baseline(db, repo_id=2, topic_id="intro", viewport="1280x800", image_path="/tmp/r2.png")

    b1 = get_baseline(db, repo_id=1, topic_id="intro", viewport="1280x800")
    assert b1 is not None and b1["image_path"] == "/tmp/a.png"
    assert len(list_baselines(db, repo_id=1)) == 2
    assert len(list_baselines(db, repo_id=2)) == 1
    assert approve_diff(db, diff_id=9999) is None


def test_api_diff_compare_no_baseline(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))

    resp = client.post(
        "/api/diff/compare",
        json={"repo_id": 1, "topic_id": "missing-topic", "viewport": "1280x800"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["passed"] is False
    assert data["error"] == "no_baseline"


def test_api_diff_baseline_compare_results_approve_flow(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    base_png = create_solid_png(repo / "renders" / "base.png", 20, 20, (255, 255, 255, 255))
    curr_png = create_solid_png(
        repo / "renders" / "curr.png",
        20,
        20,
        (255, 255, 255, 255),
        patch=(0, 0, 10, 10, (0, 0, 255, 255)),  # 100/400 = 0.25
    )

    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))
    b_resp = client.post(
        "/api/diff/baseline",
        json={
            "repo_id": 1,
            "topic_id": "install-v3",
            "viewport": "1280x800",
            "image_path": str(base_png),
        },
    )
    assert b_resp.status_code == 200

    c_resp = client.post(
        "/api/diff/compare",
        json={
            "repo_id": 1,
            "topic_id": "install-v3",
            "viewport": "1280x800",
            "current_path": str(curr_png),
            "threshold": 0.1,
        },
    )
    assert c_resp.status_code == 200
    diff_data = c_resp.json()
    assert diff_data["passed"] is False
    assert diff_data["diff_pixels"] == 100
    assert Path(diff_data["diff_image_path"]).is_file()

    list_resp = client.get("/api/diff/results?repo_id=1")
    assert list_resp.status_code == 200
    assert len(list_resp.json()["results"]) == 1

    app_resp = client.post(
        "/api/diff/approve",
        json={"diff_id": diff_data["id"], "actor": "alice"},
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["approved"] is True
    assert app_resp.json()["approved_by"] == "alice"


def test_v3_ui_pages_and_routes_exist() -> None:
    assert (DASHBOARD_SRC / "pages" / "Ditaval.jsx").is_file()
    assert (DASHBOARD_SRC / "pages" / "Diff.jsx").is_file()
    assert list((DASHBOARD_SRC / "pages").rglob("*.ts")) == []
    assert list((DASHBOARD_SRC / "pages").rglob("*.tsx")) == []

    app_jsx = (DASHBOARD_SRC / "App.jsx").read_text(encoding="utf-8")
    sidebar_jsx = (DASHBOARD_SRC / "components" / "Sidebar.jsx").read_text(encoding="utf-8")
    api_js = (DASHBOARD_SRC / "api.js").read_text(encoding="utf-8")

    assert "/ditaval" in app_jsx
    assert "/diff" in app_jsx
    assert "Ditaval" in sidebar_jsx and "Diff" in sidebar_jsx
    assert "listDitavalProfiles" in api_js and "compareDiff" in api_js
