"""Write protection on state-changing routes (#25)."""

import pytest
from fastapi.testclient import TestClient

from app.api import auth
from backend import main

ALERT = "/api/alerts?ticker=AAA&condition=above&threshold=1"
MUTATING = [
    ("post", "/api/pf/trades"),
    ("delete", "/api/pf/trades/T001"),
    ("put", "/api/pf/targets/AAA"),
    ("put", "/api/pf/groups/AAA"),
    ("put", "/api/pf/config"),
    ("put", "/api/pf/trades/T001/currency"),
    ("post", ALERT),
    ("delete", "/api/alerts/1"),
    ("post", "/api/alerts/check"),
    ("post", "/api/signals/jobs"),
    ("post", "/api/engine/jobs"),
]


@pytest.fixture(autouse=True)
def no_token(monkeypatch, tmp_path):
    monkeypatch.delenv("TERMINAL_API_TOKEN", raising=False)
    monkeypatch.delenv("TERMINAL_TRUST_LAN", raising=False)
    monkeypatch.delenv("TERMINAL_TRUST_CF_ACCESS", raising=False)
    monkeypatch.setattr(auth, "TOKEN_FILE", tmp_path / "api_token")


def client(host):
    return TestClient(main.app, raise_server_exceptions=False, client=(host, 50000))


def test_lan_and_tailscale_are_trusted(monkeypatch, tmp_path):
    for host in ("192.168.2.40", "100.101.102.103", "127.0.0.1"):
        ok, why = auth.check("POST", "/api/alerts", host, {})
        assert ok and why == "trusted_network"
    monkeypatch.setenv("TERMINAL_TRUST_LAN", "0")
    assert auth.check("POST", "/api/alerts", "192.168.2.40", {}) == (
        False,
        "no_token_configured",
    )


def test_env_token_wins_over_file(monkeypatch, tmp_path):
    (tmp_path / "api_token").write_text("from-file")
    monkeypatch.setenv("TERMINAL_API_TOKEN", "from-env")
    assert auth.configured_token() == "from-env"


def test_cloudflare_access_only_when_enabled(monkeypatch):
    h = {"cf-connecting-ip": "1.2.3.4", "cf-access-jwt-assertion": "eyJ..."}
    assert auth.check("POST", "/api/alerts", "127.0.0.1", h)[0] is False
    monkeypatch.setenv("TERMINAL_TRUST_CF_ACCESS", "1")
    assert auth.check("POST", "/api/alerts", "127.0.0.1", h) == (
        True,
        "cloudflare_access",
    )


@pytest.mark.parametrize("path", sorted(auth.OPEN_POSTS))
def test_pure_computation_posts_stay_open(path):
    assert auth.check("POST", path, "203.0.113.9", {"cf-ray": "x"})[0] is True


def test_bind_address_default_is_documented():
    assert main.BIND_HOST in ("0.0.0.0", __import__("os").environ.get("TERMINAL_HOST"))
    assert "owner" in open(main.__file__).read().split("BIND_HOST")[0][-600:]
