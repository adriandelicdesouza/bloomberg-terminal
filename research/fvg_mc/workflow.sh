#!/usr/bin/env bash
# Workflow: freeze the stage config, score the sealed block once, then build the latest projection.
# Re-running is safe: a scored block is spent, so the score step is skipped with a message.
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
CFG=config/fvg_mc_stage1.json
$PY -m research.fvg_mc.run freeze --config "$CFG"
$PY -m research.fvg_mc.run score --config "$CFG"
$PY -m research.fvg_mc.run project --config "$CFG"
