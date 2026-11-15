# Roadmap

Status key: done, in progress, next, later.

## Phase 0: Infrastructure (mostly done)
- done: repo, venv, Dukascopy pipeline, 15m Parquet store, chart app on :8090, systemd timers, health and backup, Cloudflare Access app and DNS record.
- in progress: historical backfill 2016 to now (resumable, hours; Dukascopy throttles).
- done: forex ingress rule in `/etc/cloudflared/config.yml` (owner applied it); tunnel route live.
- next: data audit once backfill ends: bars per month, gaps, OHLC violations, failed days.
- done: Cloudflare API token that was shared in chat revoked.

## Phase 1: Charts (done)
- done: 1d candles start at 17:00 New York (fixed; they had started at New York midnight).
- done: in-house canvas chart (no TradingView or any third-party library): candles, EMA/SMA overlays, 15m/1h/4h/1d, pan, wheel zoom, pinch, crosshair with OHLC legend, older bars load on scroll, backfill progress shown while data is missing.
- later: volume pane, session shading, indicator parameter presets.

## Phase 2: Stage 1, EMA/SMA success meters
- next: finalise the indicator set and freeze `config/stage1.json`, then score runs 2-21 (run 1 is warm-up) once and report against the 14/20 bar.
- done: success-meter page at `/research` (read-only ledger view: bar counts, per-run results, per-condition meters, reliability diagram for the latest scored run).
- next: the 12 diversity windows as per-window breakdowns, with causal regime tags used for reporting only.
- later: research timer on 1 Feb and 1 Aug for new blocks.

## Phase 3: Stage 2, wider confluence
- later: pluggable indicator registry (RSI, MACD, ATR/volatility, Bollinger, time-of-day and session), one frozen config per stage.
- later: multiple-testing control (indicator count versus runs), stability across runs.

## Phase 4: Stage 3, probability distributions
- later: quantile or distributional models, pinball loss and CRPS against a random-walk distribution, fan-chart overlay in the chart app.

## Phase 5: Final holdout
- later: single evaluation on 2026-08 onward after all stages are frozen. No tuning afterwards.

## Open decisions
- Test block length (6 months), horizons (15m, 1h, 4h, 1d) and the 14/20 bar are set but revisitable before stage 1 is frozen.
- LAN access is unauthenticated by design; revisit if the network changes.
