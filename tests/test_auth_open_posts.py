"""Per-instrument computation POSTs are open; other val POSTs need write auth (#598)."""

import pytest

from app.api import auth


@pytest.mark.parametrize(
    "path",
    [
        "/api/val/123/statements/forecast",
        "/api/val/123/whatif",
        "/api/val/123/projection",
        "/api/val/123/whatif/",
    ],
)
def test_computation_posts_are_open(path):
    assert not auth.needs_write_auth("POST", path)


@pytest.mark.parametrize(
    "path",
    [
        "/api/val/123/scenarios",
        "/api/val/123/scenarios/4/versions",
        "/api/val/abc/whatif",
        "/api/val/123/whatif/extra",
        "/api/alerts/rules",
    ],
)
def test_other_posts_need_auth(path):
    assert auth.needs_write_auth("POST", path)
