"""Provider interface and the host-side Claude CLI provider.

The CLI gets only platform MCP tools (``mcp__platform__*``): no Bash, no file tools,
no web. ``AnthropicApiProvider`` is a disabled stub (``AI_API_ADAPTER_ENABLED=0``).
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.ai.config import RunnerConfig

ALLOWED_TOOLS = "mcp__platform__*"


@dataclass(frozen=True)
class AIRunResult:
    exit_status: int
    text: str
    usage_note: str


class AIProvider(Protocol):
    name: str

    def run(self, prompt: str, cfg: RunnerConfig) -> AIRunResult: ...


def build_command(cfg: RunnerConfig, prompt: str, mcp_config: str) -> list[str]:
    return [
        cfg.claude_bin,
        "-p",
        prompt,
        "--model",
        cfg.model,
        "--effort",
        cfg.effort,
        "--mcp-config",
        mcp_config,
        "--strict-mcp-config",
        "--allowedTools",
        ALLOWED_TOOLS,
        "--permission-mode",
        "dontAsk",
        "--output-format",
        "json",
        "--no-session-persistence",
    ]


class ClaudeCliProvider:
    name = "claude_cli"

    def run(self, prompt: str, cfg: RunnerConfig) -> AIRunResult:
        mcp = {"mcpServers": {"platform": {"type": "http", "url": cfg.mcp_url}}}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "mcp.json"
            path.write_text(json.dumps(mcp))  # URL only; no secrets
            try:
                proc = subprocess.run(
                    build_command(cfg, prompt, str(path)),
                    capture_output=True,
                    text=True,
                    timeout=cfg.timeout_s,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                return AIRunResult(-1, "", f"{type(exc).__name__}: {exc}"[:500])
        return _parse(proc.returncode, proc.stdout, proc.stderr)


def _parse(code: int, out: str, err: str) -> AIRunResult:
    """Read the JSON result; the text is kept as is and never mined for numbers."""
    try:
        data: Any = json.loads(out)
    except ValueError:
        return AIRunResult(code or 1, "", ("unparseable output: " + err)[:500])
    if not isinstance(data, dict):
        return AIRunResult(code or 1, "", "unexpected output shape")
    note = {k: data[k] for k in ("subtype", "num_turns", "total_cost_usd") if k in data}
    failed = bool(data.get("is_error")) or code != 0
    return AIRunResult(
        code or (1 if failed else 0), str(data.get("result", "")), json.dumps(note)
    )


class AnthropicApiProvider:
    """Disabled. Enabling needs Adrian's approval, a secrets-dir key, the dependency."""

    name = "api"

    def run(self, prompt: str, cfg: RunnerConfig) -> AIRunResult:
        raise RuntimeError("AI_API_ADAPTER_ENABLED=0: the API adapter is disabled")
