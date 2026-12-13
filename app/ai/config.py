"""Runner configuration from env. Off unless ``AI_RUNNER_ENABLED`` is exactly ``1``."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

FLAG = "AI_RUNNER_ENABLED"


@dataclass(frozen=True)
class RunnerConfig:
    enabled: bool = False
    model: str = "claude-haiku-5-5"
    effort: str = "low"
    claude_bin: str = "claude"
    mcp_url: str = "http://127.0.0.1:8000/mcp"
    max_runs_per_day: int = 6
    max_runs_per_prompt_per_day: int = 2
    timeout_s: int = 600
    api_adapter_enabled: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> RunnerConfig:
        e = os.environ if env is None else env
        d = cls()
        return cls(
            enabled=e.get(FLAG, "0").strip() == "1",
            model=e.get("AI_MODEL", d.model),
            effort=e.get("AI_EFFORT", d.effort),
            claude_bin=e.get("AI_CLAUDE_BIN", d.claude_bin),
            mcp_url=e.get("AI_MCP_URL", d.mcp_url),
            max_runs_per_day=int(e.get("AI_MAX_RUNS_PER_DAY", d.max_runs_per_day)),
            max_runs_per_prompt_per_day=int(
                e.get("AI_MAX_RUNS_PER_PROMPT_PER_DAY", d.max_runs_per_prompt_per_day)
            ),
            timeout_s=int(e.get("AI_TIMEOUT_S", d.timeout_s)),
            api_adapter_enabled=e.get("AI_API_ADAPTER_ENABLED", "0").strip() == "1",
        )
