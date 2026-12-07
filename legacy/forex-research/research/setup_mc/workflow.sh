#!/usr/bin/env bash
# Workflow: freeze the stage config, score the sealed block once, then write the current setup status.
# Re-running is safe: a scored block is spent, so score reports that and exits cleanly.
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
CFG=${1:-config/setup_mc_stage1.json}
$PY -m research.setup_mc.run freeze --config "$CFG"
$PY -m research.setup_mc.run score --config "$CFG"
$PY -m research.setup_mc.run status --config "$CFG"
