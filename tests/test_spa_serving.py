"""Static serving of the React build from the API (#135).

Client routes fall back to index.html, real files are served, traversal is refused,
and unknown /api/ paths stay JSON 404.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app


@pytest.fixture()
def dist(tmp_path: Path) -> Path:
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text(
        "<!doctype html><title>terminal</title>", encoding="utf-8"
    )
    (d / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")
    return d


@pytest.fixture()
def client(dist: Path) -> TestClient:
    return TestClient(create_app(web_dist=dist))


@pytest.mark.parametrize(
    "path", ["/", "/PORT", "/AAPL/SURF/3.2", "/SHOP%20CN/VAL", "/GIS"]
)
def test_client_routes_get_index(client: TestClient, path: str) -> None:
    res = client.get(path)
    assert res.status_code == 200
    assert "<title>terminal</title>" in res.text


def test_built_asset_is_served(client: TestClient) -> None:
    res = client.get("/assets/app.js")
    assert res.status_code == 200
    assert "console.log" in res.text


def test_traversal_outside_build_is_not_served(client: TestClient) -> None:
    res = client.get("/..%2Fsecret.txt")
    assert "nope" not in res.text


def test_unknown_api_path_is_json_404(client: TestClient) -> None:
    res = client.get("/api/does-not-exist")
    assert res.status_code == 404
    assert res.headers["content-type"].startswith("application/json")
    assert res.json() == {"detail": "Not Found"}


def test_missing_build_is_a_json_404(tmp_path: Path) -> None:
    res = TestClient(create_app(web_dist=tmp_path / "absent")).get("/PORT")
    assert res.status_code == 404
    assert "web build not present" in res.json()["detail"]
