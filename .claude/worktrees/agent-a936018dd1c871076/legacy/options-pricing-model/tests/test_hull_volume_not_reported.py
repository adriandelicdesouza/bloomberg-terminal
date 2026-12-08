"""The hull volume is not stable across direction counts (issue #41), so the payload does not
report it as a number and the page does not show it."""

from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "src/options_platform/web/static/combined.js"


def test_page_does_not_render_hull_volume():
    assert "volume ${" not in JS.read_text()


def test_payload_hull_volume_is_null_with_note():
    import inspect

    from options_platform import combined

    src = inspect.getsource(combined)
    assert '"volume": None' in src
    assert "#41" in src
