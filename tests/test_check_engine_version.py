"""Tests for scripts/check_engine_version.py using temporary git repositories."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_engine_version.py"
_spec = importlib.util.spec_from_file_location("check_engine_version", _SCRIPT)
assert _spec and _spec.loader
cev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cev)

VERSION_REL = cev.VERSION_FILE

VERSION_SRC = """\
ENGINE_VERSION = "0.1.0"

MODULE_VERSIONS: dict[str, str] = {
    "forecast": "1.0.0",
    "wacc": "1.0.0",
}
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _write(repo: Path, rel: str, content: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo on branch main with the engine layout and one commit."""
    _git(tmp_path, "init", "-q", "-b", "main")
    _write(tmp_path, VERSION_REL, VERSION_SRC)
    _write(tmp_path, "packages/engine/src/erp_engine/forecast.py", "X = 1\n")
    _write(tmp_path, "packages/engine/tests/golden/outputs.json", "{}\n")
    _write(tmp_path, "README.md", "hello\n")
    _commit(tmp_path, "base")
    _git(tmp_path, "checkout", "-q", "-b", "feature")
    return tmp_path


def _run(repo: Path) -> list[str]:
    return cev.check(repo, base="main", head="HEAD")


def test_source_change_without_bump_fails(repo: Path) -> None:
    _write(repo, "packages/engine/src/erp_engine/forecast.py", "X = 2\n")
    _commit(repo, "change forecast")
    problems = _run(repo)
    assert problems
    assert "packages/engine/src/erp_engine/forecast.py" in problems[0]


def test_golden_change_without_bump_fails(repo: Path) -> None:
    _write(repo, "packages/engine/tests/golden/outputs.json", '{"a": 1}\n')
    _commit(repo, "regenerate golden")
    assert _run(repo)


def test_engine_version_bump_passes(repo: Path) -> None:
    _write(repo, "packages/engine/src/erp_engine/forecast.py", "X = 2\n")
    _write(
        repo,
        VERSION_REL,
        VERSION_SRC.replace('ENGINE_VERSION = "0.1.0"', 'ENGINE_VERSION = "0.2.0"'),
    )
    _commit(repo, "bump engine")
    assert _run(repo) == []


def test_module_version_bump_passes(repo: Path) -> None:
    _write(repo, "packages/engine/tests/golden/outputs.json", '{"a": 1}\n')
    _write(
        repo,
        VERSION_REL,
        VERSION_SRC.replace('"forecast": "1.0.0"', '"forecast": "1.1.0"'),
    )
    _commit(repo, "bump forecast module")
    assert _run(repo) == []


def test_version_file_change_without_version_change_fails(repo: Path) -> None:
    _write(repo, "packages/engine/src/erp_engine/forecast.py", "X = 2\n")
    _write(repo, VERSION_REL, VERSION_SRC + "\n# comment only\n")
    _commit(repo, "touch version file")
    assert _run(repo)


def test_unrelated_change_passes(repo: Path) -> None:
    _write(repo, "README.md", "changed\n")
    _commit(repo, "docs")
    assert _run(repo) == []


def test_no_changes_passes(repo: Path) -> None:
    assert _run(repo) == []


def test_version_file_introduced_by_change_passes(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    _write(tmp_path, "README.md", "base\n")
    _commit(tmp_path, "base")
    _git(tmp_path, "checkout", "-q", "-b", "feature")
    _write(tmp_path, VERSION_REL, VERSION_SRC)
    _write(tmp_path, "packages/engine/src/erp_engine/forecast.py", "X = 1\n")
    _commit(tmp_path, "add engine")
    assert _run(tmp_path) == []


def test_main_exit_codes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--repo", str(repo), "--base", "main"]
    assert cev.main(args) == 0

    _write(repo, "packages/engine/src/erp_engine/forecast.py", "X = 2\n")
    _commit(repo, "change")
    assert cev.main(args) == 1
    assert "without a version bump" in capsys.readouterr().err

    assert cev.main(["--repo", str(repo), "--base", "no-such-ref"]) == 2


def test_read_versions_parses_literals_without_importing() -> None:
    engine, modules = cev.read_versions(VERSION_SRC)
    assert engine == "0.1.0"
    assert modules == {"forecast": "1.0.0", "wacc": "1.0.0"}
