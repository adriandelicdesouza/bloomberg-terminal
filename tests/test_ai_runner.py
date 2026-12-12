"""AI runner (#155): fake CLI and fake connection; no network, no real claude."""

import json
import stat
import sys

import pytest

from app.ai import runner
from app.ai.config import RunnerConfig
from app.ai.postcheck import unmatched_figures
from app.ai.provider import ALLOWED_TOOLS, ClaudeCliProvider, build_command


def make_cli(tmp_path, payload, code=0):
    """A fake `claude` that records its argv and prints a JSON result."""
    p = tmp_path / "claude"
    log = tmp_path / "argv.json"
    p.write_text(
        f"#!{sys.executable}\nimport json, sys\n"
        f"json.dump(sys.argv[1:], open({str(log)!r}, 'w'))\n"
        f"print(json.dumps({payload!r}))\nsys.exit({code})\n"
    )
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p), log


class Cur:
    def __init__(self, conn):
        self.c = conn
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=()):
        self.c.log.append((sql, params))
        if "count(*)" in sql:
            self.rows = [self.c.counts]
        elif "INSERT INTO ai.runs" in sql:
            self.rows = [(7,)]
        elif "FROM ai.drafts" in sql:
            self.rows = self.c.drafts
        else:
            self.rows = []

    def fetchone(self):
        return self.rows[0]

    def fetchall(self):
        return self.rows


class Conn:
    def __init__(self, counts=(0, 0), drafts=()):
        self.counts, self.drafts, self.log = counts, list(drafts), []

    def cursor(self):
        return Cur(self)

    def commit(self):
        pass

    def sql(self, needle):
        return [p for s, p in self.log if needle in s]


def cfg(tmp_path, payload=None, code=0, **kw):
    binp, log = make_cli(tmp_path, payload or {"result": "ok"}, code)
    return RunnerConfig(enabled=True, claude_bin=binp, **kw), log


def test_disabled_by_default():
    assert RunnerConfig.from_env({}).enabled is False
    assert RunnerConfig.from_env({"AI_RUNNER_ENABLED": "0"}).enabled is False
    conn = Conn()
    with pytest.raises(runner.RunnerDisabled):
        runner.ai_run(conn, "ticker_narrative", "AAPL", RunnerConfig())
    assert conn.log == []


def test_run_records_and_restricts_tools(tmp_path):
    c, log = cfg(tmp_path, {"result": "done", "num_turns": 3})
    conn = Conn()
    out = runner.ai_run(conn, "ticker_narrative", "AAPL", c, ClaudeCliProvider())
    assert out == {"run_id": 7, "exit_status": 0, "flagged_drafts": []}
    argv = json.loads(log.read_text())
    assert argv[argv.index("--allowedTools") + 1] == ALLOWED_TOOLS == "mcp__platform__*"
    assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
    assert "AAPL" in argv[1] and "{{subject}}" not in argv[1]
    assert not {"Bash", "Write", "Edit"} & set(argv)
    status, note, rid = conn.sql("UPDATE ai.runs")[0]
    assert (status, rid) == (0, 7) and "num_turns" in note


def test_failed_run_recorded_not_retried(tmp_path):
    c, _ = cfg(tmp_path, {"is_error": True, "result": "rate limited"}, code=1)
    conn = Conn()
    out = runner.ai_run(conn, "digest_summary", "2026-12-07", c, ClaudeCliProvider())
    assert out["exit_status"] == 1
    assert len(conn.sql("INSERT INTO ai.runs")) == 1
    assert conn.sql("FROM ai.drafts") == []


def test_missing_binary_is_recorded(tmp_path):
    c = RunnerConfig(enabled=True, claude_bin=str(tmp_path / "nope"))
    out = runner.ai_run(Conn(), "digest_summary", "x", c, ClaudeCliProvider())
    assert out["exit_status"] == -1


def test_budget(tmp_path):
    c, _ = cfg(tmp_path, max_runs_per_day=3, max_runs_per_prompt_per_day=2)
    with pytest.raises(runner.BudgetExceeded):
        runner.ai_run(Conn(counts=(3, 0)), "ticker_narrative", "A", c)
    with pytest.raises(runner.BudgetExceeded):
        runner.ai_run(Conn(counts=(2, 2)), "ticker_narrative", "A", c)


def test_bad_prompt_id(tmp_path):
    c, _ = cfg(tmp_path)
    with pytest.raises(ValueError):
        runner.ai_run(Conn(), "../secrets", "A", c)


def test_postcheck_flags_unmatched_only(tmp_path):
    c, _ = cfg(tmp_path)
    calls = [{"tool": "valuation", "result": {"value": "123.40", "gap": "-5.5"}}]
    drafts = [(1, "Value 123.4, gap -5.5%.", calls), (2, "Target 999.", calls)]
    conn = Conn(drafts=drafts)
    out = runner.ai_run(conn, "ticker_narrative", "A", c, ClaudeCliProvider())
    assert out["flagged_drafts"] == [2]
    ((payload, did),) = conn.sql("UPDATE ai.drafts")
    assert json.loads(payload) == {"unmatched_figures": ["999"]} and did == 2


def test_unmatched_figures_unit():
    assert unmatched_figures("NAV 1,200.50 up 3%", [{"r": "1200.5", "p": 3}]) == []
    assert unmatched_figures("NAV 1,201", [{"r": 1200}]) == ["1201"]


def test_build_command_flags():
    argv = build_command(RunnerConfig(), "p", "m.json")
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5"
    assert "--bare" not in argv
