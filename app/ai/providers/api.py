"""Anthropic API provider adapter (D22, D29, docs/spec/07-ai-framework.md).

Ships disabled (``AI_API_ADAPTER_ENABLED=0``).

To enable ``AnthropicApiProvider``:
1. Adrian approves API billing.
2. Place the API key in the git-ignored secrets directory (never in tracked files)
   and expose it via ``ANTHROPIC_API_KEY`` or ``ANTHROPIC_API_KEY_FILE``.
3. Install the approved ``anthropic`` Python SDK (D29 / O15).
4. Set ``AI_API_ADAPTER_ENABLED=1``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from app.ai.config import RunnerConfig
    from app.ai.provider import AIRunResult

API_ADAPTER_FLAG = "AI_API_ADAPTER_ENABLED"


class ApiAdapterDisabled(RuntimeError):
    """Raised when ``AnthropicApiProvider`` is called while disabled."""


class MessagesResource(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


class AnthropicClient(Protocol):
    messages: MessagesResource


def is_api_adapter_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Return True only when ``AI_API_ADAPTER_ENABLED`` is exactly ``1``."""
    e = os.environ if env is None else env
    return e.get(API_ADAPTER_FLAG, "0").strip() == "1"


def _resolve_api_key(
    api_key: str | None, env: Mapping[str, str] | None = None
) -> str | None:
    if api_key:
        return api_key.strip() or None
    e = os.environ if env is None else env
    if key := e.get("ANTHROPIC_API_KEY", "").strip():
        return key
    if key_file := e.get("ANTHROPIC_API_KEY_FILE", "").strip():
        return Path(key_file).read_text(encoding="utf-8").strip() or None
    return None


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, Sequence):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict):
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])
        elif getattr(block, "type", None) == "text":
            text = getattr(block, "text", "")
            if isinstance(text, str):
                parts.append(text)
    return "\n".join(parts)


def _usage_note(response: Any, mcp_url: str) -> str:
    note: dict[str, Any] = {"mcp_url": mcp_url}
    if stop_reason := getattr(response, "stop_reason", None):
        note["stop_reason"] = stop_reason
    usage = getattr(response, "usage", None)
    if usage is not None:
        for field in ("input_tokens", "output_tokens"):
            val = getattr(usage, field, None)
            if val is not None:
                note[field] = val
    return json.dumps(note)


class AnthropicApiProvider:
    """Anthropic API adapter implementing ``AIProvider``. Disabled by default."""

    name = "api"

    def __init__(
        self,
        *,
        client: AnthropicClient | None = None,
        enabled: bool | None = None,
        api_key: str | None = None,
        max_tokens: int = 1024,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._client = client
        self._enabled = enabled
        self._api_key = api_key
        self._max_tokens = max_tokens
        self._env = env

    def _is_enabled(self, cfg: RunnerConfig) -> bool:
        if self._enabled is not None:
            return self._enabled
        if self._env is not None:
            return is_api_adapter_enabled(self._env)
        return cfg.api_adapter_enabled or is_api_adapter_enabled()

    def _get_client(self) -> AnthropicClient:
        if self._client is not None:
            return self._client
        key = _resolve_api_key(self._api_key, self._env)
        if not key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not configured; place key in secrets directory"
            )
        try:
            import anthropic  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "anthropic SDK is not installed; install anthropic (approved in D29)"
            ) from exc
        return anthropic.Anthropic(api_key=key)

    def run(self, prompt: str, cfg: RunnerConfig) -> AIRunResult:
        from app.ai.provider import AIRunResult

        if not self._is_enabled(cfg):
            raise ApiAdapterDisabled(
                f"{API_ADAPTER_FLAG}=0: the API adapter is disabled"
            )
        client = self._get_client()
        try:
            response = client.messages.create(
                model=cfg.model,
                max_tokens=self._max_tokens,
                messages=[{"role": "user", "content": prompt}],
            )
        except Exception as exc:
            return AIRunResult(-1, "", f"{type(exc).__name__}: {exc}"[:500])
        text = _extract_text(getattr(response, "content", ()))
        return AIRunResult(0, text, _usage_note(response, cfg.mcp_url))
