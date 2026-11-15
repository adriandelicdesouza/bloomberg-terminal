# forex-research

EUR/USD indicator and probability research suite. It measures how well indicators (starting with EMA/SMA)
and their confluence predict the distribution of future price. It is a research tool, not a trading simulator:
no P&L, no execution.

Status: charts and data pipeline running; research harness built and tested on synthetic data; no real test
block has been scored yet. See [docs/ROADMAP.md](docs/ROADMAP.md).

## What is in the repo
- `fxdata/`: Dukascopy downloader/parser (`dukascopy.py`), monthly 15m Parquet store (`store.py`), CLI (`cli.py`: backfill, pull, health, backup).
- `app/`: FastAPI web app (`main.py`) and a single-page chart UI (`static/index.html`, `chart.js` in-house canvas renderer, `app.js`); no third-party frontend code.
- `research/`: causal features, success meters and confluence model, metrics, walk-forward schedule, ledger, CLI (`run.py`).
- `config/`: frozen stage configs (`stage1.json`).
- `tests/`: pytest suite (causality, gap handling, ledger rules, no-skill-on-noise, skill-on-signal, store).
- `SPEC.md`: the agreed design. `docs/`: operations, research method, roadmap.
- `ledger/`: append-only results log (tracked in git). Not in git: `data/` (raw day files, Parquet), `logs/`, `.venv/`.

## Quick start (homeserver, ~/forex-research)
    python3 -m venv .venv && .venv/bin/pip install fastapi "uvicorn[standard]" pandas numpy pyarrow scikit-learn pytest
    .venv/bin/python -m fxdata.cli backfill --start 2016-01-01 --workers 6   # resumable, newest months first
    .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8090
    .venv/bin/python -m pytest -q tests

Chart: `http://homeserver:8090` on the LAN, `https://forex.delicsouza.com` through Cloudflare Access once the tunnel rule is in place.
