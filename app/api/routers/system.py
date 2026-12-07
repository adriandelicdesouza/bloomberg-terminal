"""Access, token check and version routes for the Settings page (SET, #112).

``POST /api/auth/check`` is a write-protected POST, so the guard in
``app.api.main`` already refuses it without a token. The route then compares
the token itself, so a wrong token from a trusted network is still refused.
"""

from __future__ import annotations

import hmac
import os
from typing import Literal

from erp_engine.version import ENGINE_VERSION
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api import auth

router = APIRouter(tags=["system"])


class WhoAmI(BaseModel):
    access: Literal["lan", "tunnel", "cf_access"]
    token_required_for_writes: bool


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    engine_version: str


@router.get("/api/auth/whoami", response_model=WhoAmI)
def whoami(request: Request) -> WhoAmI:
    client = request.client.host if request.client else None
    if auth.direct_from_trusted_network(client, request.headers):
        return WhoAmI(access="lan", token_required_for_writes=False)
    if os.environ.get("TERMINAL_TRUST_CF_ACCESS") == "1" and request.headers.get(
        "cf-access-jwt-assertion"
    ):
        return WhoAmI(access="cf_access", token_required_for_writes=False)
    return WhoAmI(access="tunnel", token_required_for_writes=True)


@router.post(
    "/api/auth/check",
    status_code=204,
    responses={401: {"description": "token missing or wrong"}},
)
def check_token(request: Request) -> Response:
    expected = auth.configured_token()
    got = auth.presented_token(request.headers)
    if expected and got and hmac.compare_digest(expected.encode(), got.encode()):
        return Response(status_code=204)
    return JSONResponse(
        status_code=401, content={"code": "auth_required", "reason": "bad_token"}
    )


@router.get("/api/health", response_model=Health)
def health(request: Request) -> Health:
    return Health(version=request.app.version, engine_version=ENGINE_VERSION)
