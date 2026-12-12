"""AI runner: ``ai_run(prompt_id, subject)``. MCP proposal tools write the drafts.

Order: off switch, prompt load, budget, ``ai.runs`` row, provider call, row finish,
number post-check of the drafts the run created. A failed run is recorded and not
retried.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.ai.config import RunnerConfig
from app.ai.postcheck import unmatched_figures
from app.ai.provider import AIProvider, ClaudeCliProvider

PROMPTS = Path(__file__).with_name("prompts")
_ID = re.compile(r"^[a-z0-9_]+$")


class RunnerDisabled(Exception):
    pass


class BudgetExceeded(Exception):
    pass


def load_prompt(prompt_id: str, subject: str) -> str:
    if not _ID.match(prompt_id):
        raise ValueError(f"bad prompt id {prompt_id!r}")
    text = (PROMPTS / f"{prompt_id}.md").read_text(encoding="utf-8")
    return text.replace("{{subject}}", subject)


def check_budget(conn: Any, cfg: RunnerConfig, prompt_id: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*), count(*) FILTER (WHERE prompt_id = %s) FROM ai.runs "
            "WHERE started_at >= date_trunc('day', now())",
            (prompt_id,),
        )
        total, per = cur.fetchone()
    if total >= cfg.max_runs_per_day:
        raise BudgetExceeded(f"daily limit {cfg.max_runs_per_day} reached")
    if per >= cfg.max_runs_per_prompt_per_day:
        raise BudgetExceeded(f"limit for {prompt_id} reached")


def _postcheck(conn: Any, run_id: int) -> list[int]:
    flagged: list[int] = []
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, body, tool_calls FROM ai.drafts WHERE run_id = %s", (run_id,)
        )
        rows = cur.fetchall()
        for did, body, calls in rows:
            bad = unmatched_figures(body, calls)
            if bad:
                cur.execute(
                    "UPDATE ai.drafts SET proposal = COALESCE(proposal, '{}'::jsonb) "
                    "|| %s::jsonb WHERE id = %s",
                    (json.dumps({"unmatched_figures": bad}), did),
                )
                flagged.append(did)
    return flagged


def ai_run(
    conn: Any,
    prompt_id: str,
    subject: str,
    cfg: RunnerConfig | None = None,
    provider: AIProvider | None = None,
) -> dict[str, Any]:
    cfg = cfg or RunnerConfig.from_env()
    if not cfg.enabled:
        raise RunnerDisabled("AI_RUNNER_ENABLED is not 1")
    prompt = load_prompt(prompt_id, subject)
    check_budget(conn, cfg, prompt_id)
    provider = provider or ClaudeCliProvider()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ai.runs (runner, prompt_id) VALUES (%s, %s) RETURNING id",
            (provider.name, prompt_id),
        )
        run_id = int(cur.fetchone()[0])
    conn.commit()  # the attempt counts against the budget even if the call fails
    try:
        res = provider.run(prompt, cfg)
        status, note = res.exit_status, res.usage_note
    except Exception as exc:  # recorded, never retried here
        status, note = -1, f"{type(exc).__name__}: {exc}"[:500]
    flagged: list[int] = []
    if status == 0:
        flagged = _postcheck(conn, run_id)
        if flagged:
            note = f"{note} unmatched_figures_in_drafts={flagged}"
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE ai.runs SET finished_at = now(), exit_status = %s, "
            "usage_note = %s WHERE id = %s",
            (status, note, run_id),
        )
    conn.commit()
    return {"run_id": run_id, "exit_status": status, "flagged_drafts": flagged}
