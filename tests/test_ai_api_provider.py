"""Unit tests for AnthropicApiProvider (#157): disabled by default, fake client."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from app.ai import runner
from app.ai.config import RunnerConfig
from app.ai.provider import AnthropicApiProvider as ReexportedProvider
from app.ai.providers.api import (
    API_ADAPTER_FLAG,
    AnthropicApiProvider,
    ApiAdapterDisabled,
    is_api_adapter_enabled,
)
from tests.test_ai_runner import Conn


@dataclass
class _Block:
    type: str
    text: str


@dataclass
class _Usage:
    input_tokens: int
    output_tokens: int


@dataclass
class _Response:
    content: list[_Block]
    stop_reason: str
    usage: _Usage


class _FakeMessages:
    def __init__(
        self, response: _Response | None = None, exc: Exception | None = None
    ) -> None:
        self.calls: list[dict] = []
        self._response = response
        self._exc = exc

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._exc is not None:
            raise self._exc
        return self._response


class _FakeClient:
    def __init__(
        self, response: _Response | None = None, exc: Exception | None = None
    ) -> None:
        self.messages = _FakeMessages(response=response, exc=exc)


def test_reexport_matches():
    assert ReexportedProvider is AnthropicApiProvider


def test_disabled_by_default():
    assert API_ADAPTER_FLAG == "AI_API_ADAPTER_ENABLED"
    assert RunnerConfig.from_env({}).api_adapter_enabled is False
    assert RunnerConfig.from_env({API_ADAPTER_FLAG: "0"}).api_adapter_enabled is False
    assert is_api_adapter_enabled({}) is False
    assert is_api_adapter_enabled({API_ADAPTER_FLAG: "0"}) is False

    provider = AnthropicApiProvider()
    with pytest.raises(ApiAdapterDisabled):
        provider.run("hello", RunnerConfig(enabled=True))


def test_disabled_path_recorded_in_runner():
    conn = Conn()
    out = runner.ai_run(
        conn,
        "ticker_narrative",
        "AAPL",
        RunnerConfig(enabled=True),
        AnthropicApiProvider(),
    )
    assert out["exit_status"] == -1
    status, note, _rid = conn.sql("UPDATE ai.runs")[0]
    assert status == -1
    assert "ApiAdapterDisabled" in note


def test_fake_client_success():
    resp = _Response(
        content=[_Block(type="text", text="Draft narrative")],
        stop_reason="end_turn",
        usage=_Usage(input_tokens=12, output_tokens=8),
    )
    client = _FakeClient(response=resp)
    cfg = RunnerConfig(enabled=True, api_adapter_enabled=True)
    provider = AnthropicApiProvider(client=client)

    res = provider.run("Summarize AAPL", cfg)
    assert res.exit_status == 0
    assert res.text == "Draft narrative"
    note = json.loads(res.usage_note)
    assert note["stop_reason"] == "end_turn"
    assert note["input_tokens"] == 12
    assert note["output_tokens"] == 8
    assert note["mcp_url"] == cfg.mcp_url
    assert len(client.messages.calls) == 1
    assert client.messages.calls[0]["model"] == "claude-haiku-5-5"
    assert client.messages.calls[0]["messages"] == [
        {"role": "user", "content": "Summarize AAPL"}
    ]


def test_fake_client_through_ai_run():
    resp = _Response(
        content=[_Block(type="text", text="ok")],
        stop_reason="end_turn",
        usage=_Usage(input_tokens=5, output_tokens=2),
    )
    client = _FakeClient(response=resp)
    conn = Conn()
    cfg = RunnerConfig(enabled=True, api_adapter_enabled=True)
    out = runner.ai_run(
        conn,
        "ticker_narrative",
        "AAPL",
        cfg,
        AnthropicApiProvider(client=client),
    )
    assert out == {"run_id": 7, "exit_status": 0, "flagged_drafts": []}
    assert "AAPL" in client.messages.calls[0]["messages"][0]["content"]


def test_fake_client_error_returns_negative_status():
    client = _FakeClient(exc=RuntimeError("rate limited"))
    provider = AnthropicApiProvider(client=client, enabled=True)
    res = provider.run("hello", RunnerConfig(enabled=True))
    assert res.exit_status == -1
    assert res.text == ""
    assert "RuntimeError: rate limited" in res.usage_note


def test_enabled_without_key_raises():
    provider = AnthropicApiProvider(enabled=True, env={})
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        provider.run("hello", RunnerConfig(enabled=True))
