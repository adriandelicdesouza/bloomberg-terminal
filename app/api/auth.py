"""Write protection for state-changing API routes (#25; moved here in #112).

Policy for a non-GET request under /api/ that is not a pure computation:

1. Allowed with the write token: `X-Terminal-Token: <token>` or
   `Authorization: Bearer <token>`. The token is TERMINAL_API_TOKEN from the
   environment, else the contents of data/api_token (git-ignored; create it
   with `openssl rand -hex 24 > data/api_token`).
2. Allowed without a token when the request comes straight from a trusted
   network: loopback, private LAN ranges or Tailscale (100.64.0.0/10), with no
   proxy headers. Requests through the Cloudflare tunnel arrive from loopback
   but carry CF-Connecting-IP / CF-Ray, so they are not "straight from"
   anywhere and need the token. Set TERMINAL_TRUST_LAN=0 to require the token
   everywhere.
3. Allowed when TERMINAL_TRUST_CF_ACCESS=1 and Cloudflare Access has
   authenticated the request (Cf-Access-Jwt-Assertion present). Only turn this
   on once Access protects the hostname, because without Access a client
   could send that header itself.
4. Otherwise 401 with code "auth_required".

GET requests and the pure-computation endpoints below are open.
"""

from __future__ import annotations

import hmac
import ipaddress
import os
import re
from pathlib import Path

TOKEN_FILE = Path(__file__).resolve().parents[2] / "data" / "api_token"

# POST endpoints that only compute from the request body or saved results:
# no state change, no outbound request.
OPEN_POSTS = {
    "/api/dcf/calculate",
    "/api/dcf/wacc",
    "/api/options/price",
    "/api/options/iv",
    "/api/signals/rescore",
}
# Per-instrument computations: the response is derived from the request body and
# stored data; nothing is saved (#598).
OPEN_POST_PATTERNS = (
    re.compile(r"^/api/val/\d+/statements/forecast$"),
    re.compile(r"^/api/val/\d+/whatif$"),
    re.compile(r"^/api/val/\d+/projection$"),
)
PROXY_HEADERS = (
    "cf-connecting-ip",
    "cf-ray",
    "x-forwarded-for",
    "forwarded",
    "x-real-ip",
)
TRUSTED_NETS = [
    ipaddress.ip_network(n)
    for n in (
        "127.0.0.0/8",
        "::1/128",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "fd00::/8",
        "fe80::/10",
        "fd7a:115c:a1e0::/48",
    )
]


def configured_token() -> str | None:
    tok = os.environ.get("TERMINAL_API_TOKEN", "").strip()
    if tok:
        return tok
    try:
        tok = TOKEN_FILE.read_text().strip()
    except OSError:
        return None
    return tok or None


def needs_write_auth(method: str, path: str) -> bool:
    return (
        method.upper() not in ("GET", "HEAD", "OPTIONS")
        and path.startswith("/api/")
        and path.rstrip("/") not in OPEN_POSTS
        and not any(p.match(path.rstrip("/")) for p in OPEN_POST_PATTERNS)
    )


def presented_token(headers) -> str | None:
    tok = headers.get("x-terminal-token")
    if tok:
        return tok.strip()
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def direct_from_trusted_network(client_host: str | None, headers) -> bool:
    if os.environ.get("TERMINAL_TRUST_LAN", "1") == "0":
        return False
    if any(headers.get(h) for h in PROXY_HEADERS):
        return False
    try:
        ip = ipaddress.ip_address(client_host or "")
    except ValueError:
        return False
    return any(ip in net for net in TRUSTED_NETS)


def is_mcp_path(path: str) -> bool:
    return path == "/mcp" or path.startswith("/mcp/")


def check(method: str, path: str, client_host: str | None, headers) -> tuple[bool, str]:
    """(allowed, reason). `reason` names the rule that allowed or refused it.

    The MCP endpoint (#153) is not open: every method needs the same credentials
    as a write (token, direct trusted network, or Cloudflare Access).
    """
    if not (is_mcp_path(path) or needs_write_auth(method, path)):
        return True, "open"
    expected = configured_token()
    got = presented_token(headers)
    if expected and got and hmac.compare_digest(expected.encode(), got.encode()):
        return True, "token"
    if direct_from_trusted_network(client_host, headers):
        return True, "trusted_network"
    if os.environ.get("TERMINAL_TRUST_CF_ACCESS") == "1" and headers.get(
        "cf-access-jwt-assertion"
    ):
        return True, "cloudflare_access"
    if got:
        return False, "bad_token"
    return False, "no_token" if expected else "no_token_configured"
