"""Tests for scripts/check_forbidden.py.

Fake secrets are assembled by string concatenation so this file never
contains a literal that the scanner would match.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_forbidden.py"
_spec = importlib.util.spec_from_file_location("check_forbidden", _SCRIPT)
assert _spec and _spec.loader
cf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cf)

PRIVATE_KEY_HEADER = "-----BEGIN " + "RSA " + "PRIVATE KEY-----"
GITHUB_TOKEN = "gh" + "p_" + "A" * 36
AWS_KEY = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
ANTHROPIC_KEY = "sk-" + "ant-" + "api03-" + "x" * 30


@pytest.fixture(autouse=True)
def _clear_sec_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in cf.SEC_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def _write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _rules(findings: list[str]) -> set[str]:
    return {f.split("[", 1)[1].split("]", 1)[0] for f in findings if "[" in f}


def test_private_key_header_is_caught(tmp_path: Path) -> None:
    path = _write(tmp_path, "key.txt", f"junk\n{PRIVATE_KEY_HEADER}\nMIIE...\n")
    findings = cf.scan([path])
    assert _rules(findings) == {"private-key"}
    assert "key.txt:2:" in findings[0]


@pytest.mark.parametrize("token", [GITHUB_TOKEN, "github_pat_" + "B" * 30])
def test_github_token_is_caught(tmp_path: Path, token: str) -> None:
    path = _write(tmp_path, "cfg.py", f"TOKEN = '{token}'\n")
    assert _rules(cf.scan([path])) == {"github-token"}


def test_aws_access_key_is_caught(tmp_path: Path) -> None:
    path = _write(tmp_path, "aws.ini", f"key_id = {AWS_KEY}\n")
    assert _rules(cf.scan([path])) == {"aws-access-key-id"}


def test_anthropic_key_is_caught(tmp_path: Path) -> None:
    path = _write(tmp_path, "notes.md", f"use {ANTHROPIC_KEY} here\n")
    assert _rules(cf.scan([path])) == {"anthropic-key"}


def test_findings_mask_the_secret(tmp_path: Path) -> None:
    path = _write(tmp_path, "cfg.py", f"TOKEN = '{GITHUB_TOKEN}'\n")
    output = "\n".join(cf.scan([path]))
    assert GITHUB_TOKEN not in output
    assert "***" in output


def test_tracked_env_file_is_caught(tmp_path: Path) -> None:
    path = _write(tmp_path, ".env", "FOO=bar\n")
    assert _rules(cf.scan([path])) == {"tracked-env-file"}


def test_tracked_env_variant_is_caught(tmp_path: Path) -> None:
    path = _write(tmp_path, ".env.production", "FOO=bar\n")
    assert _rules(cf.scan([path])) == {"tracked-env-file"}


def test_env_example_is_exempt(tmp_path: Path) -> None:
    path = _write(tmp_path, ".env.example", "ND_SEC_USER_AGENT=<your name and email>\n")
    assert cf.scan([path]) == []


def test_clean_file_passes(tmp_path: Path) -> None:
    path = _write(tmp_path, "module.py", "def add(a, b):\n    return a + b\n")
    assert cf.scan([path]) == []


def test_binary_file_is_skipped(tmp_path: Path) -> None:
    path = tmp_path / "blob.bin"
    path.write_bytes(b"\0" + GITHUB_TOKEN.encode())
    assert cf.scan([path]) == []


@pytest.mark.parametrize("var", ["SEC_CONTACT", "SEC_USER_AGENT", "ND_SEC_USER_AGENT"])
def test_sec_contact_env_literal_is_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, var: str
) -> None:
    contact = "jane" + ".doe" + "@example-mail.test"
    monkeypatch.setenv(var, contact)
    path = _write(tmp_path, "readme.md", f"contact: {contact}\n")
    findings = cf.scan([path])
    assert _rules(findings) == {f"env-literal:{var}"}
    assert contact not in "\n".join(findings)


def test_empty_sec_env_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEC_CONTACT", "   ")
    path = _write(tmp_path, "readme.md", "nothing to see here\n")
    assert cf.scan([path]) == []


def test_main_exit_codes(tmp_path: Path) -> None:
    bad = _write(tmp_path, "bad.txt", f"{AWS_KEY}\n")
    good = _write(tmp_path, "good.txt", "hello\n")
    assert cf.main([str(good)]) == 0
    assert cf.main([str(bad)]) == 1


def test_repository_tree_is_clean() -> None:
    assert cf.main([]) == 0
