"""Static checks for the live terminal's HELP and SET pages
(frontend/static/terminal.html).

The page has no JS test harness, so these tests check the wiring and that the script
parses.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "frontend" / "static" / "terminal.html"


def _html() -> str:
    return PAGE.read_text(encoding="utf-8")


def _script() -> str:
    m = re.search(r"<script>(.*?)</script>", _html(), re.S)
    assert m, "terminal.html has no inline script"
    return m.group(1)


def test_help_and_set_are_live_in_registry():
    html = _html()
    assert re.search(r'HELP: \{ status: "live", title: "Command Codes" \}', html)
    assert re.search(r'SET: \{ status: "live", title: "Settings" \}', html)


def test_show_dispatches_help_and_set():
    script = _script()
    assert 'if (code === "HELP") return showHelp();' in script
    assert 'if (code === "SET") return showSet();' in script
    assert 'ALIASES = { "<": "BACK", "94": "BACK", "96": "SET" }' in _html()


def test_set_never_renders_token_value():
    script = _script()
    # The token is read from storage only to report set / not set; the input is cleared
    # after save.
    assert "tokenIsSet" in script
    assert 'document.getElementById("set-token").value = "";' in script
    assert "localStorage.getItem(TOKEN_KEY)" in script


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_inline_script_parses(tmp_path):
    js = tmp_path / "terminal.js"
    js.write_text(_script(), encoding="utf-8")
    result = subprocess.run(
        ["node", "--check", str(js)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
