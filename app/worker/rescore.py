"""Engine run, belief run, audit and signal rescoring for one instrument (#140).

The DCF itself is ``erp_engine`` through ``app.api.valuation.service.get_bundle``, which
stores ``val.runs`` (new input hash only) and ``val.belief_runs``. This module adds the
``val.audit`` and ``sig.scores`` rows for that run. No financial arithmetic beyond the
audit's ratios and the confluence scoring already used by the VAL page.

Append-only and idempotent: an audit row is written once per ``val.runs`` id, a score
row once per inputs hash. A rerun with unchanged inputs adds nothing.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.db.models_val import Audit, Score
from app.api.valuation import confluence, runner
from app.api.valuation.audit import AUDIT_VS_PRIOR, TERMINAL_SHARE_WARN
from app.api.valuation.market import closes
from app.api.valuation.service import Bundle

D = Decimal
SCORER_VERSION = "confluence-1"


def _q(x: D) -> str:
    return str(x.quantize(D("0.000001")))


def audit_row(session: Session, b: Bundle) -> Audit | None:
    """The audit for a stored run, or None when that run is already audited."""
    if (
        session.scalar(select(Audit.id).where(Audit.valuation_run_id == b.run.id))
        is not None
    ):
        return None
    res = b.result
    fair = res.per_share.value
    checks: dict[str, dict] = {}
    gaps: dict[str, str | None] = {}
    # The oracle (dcf_core) is a test oracle only (D8): never run here.
    gaps["oracle"] = None
    if b.belief is not None:
        gaps["belief_median"] = _q(b.belief.p50 / fair - 1) if fair else None
        inside = b.belief.p10 <= fair <= b.belief.p90
        checks["belief_median"] = {"threshold": "inside p10-p90", "pass": inside}
    prior = b.prior
    prior_value = prior.per_share if prior is not None else None
    if prior_value:
        change = fair / prior_value - 1
        prior_accessions = set((prior.inputs or {}).get("accessions", []))
        new_filing = set(b.accessions) != prior_accessions
        gaps["prior"] = _q(change)
        checks["prior"] = {
            "threshold": f"{AUDIT_VS_PRIOR} without a new filing",
            "pass": not (abs(change) > AUDIT_VS_PRIOR and not new_filing),
        }
    total = res.sum_pv_flows + res.pv_terminal
    if total:
        share = res.pv_terminal / total
        gaps["terminal_share"] = _q(share)
        checks["terminal_share"] = {
            "threshold": f"<= {TERMINAL_SHARE_WARN}",
            "pass": share <= TERMINAL_SHARE_WARN,
        }
    for c in res.validation.checks:
        checks[f"engine_{c.code}"] = {
            "threshold": c.message,
            "pass": c.severity.value not in ("warning", "error"),
        }
    for flag in b.assumptions.flags:
        checks[f"input_{flag}"] = {"threshold": "no default used", "pass": False}
    return Audit(
        instrument_id=b.instrument.id,
        valuation_run_id=b.run.id,
        engine_value=fair,
        oracle_value=None,
        geometry_median=b.belief.p50 if b.belief is not None else None,
        prior_value=prior_value,
        gaps=gaps,
        checks=checks,
        passed=all(c["pass"] for c in checks.values()) if checks else None,
    )


def score_row(session: Session, b: Bundle) -> Score | None:
    """Confluence score for the run and the stored closes; None if unchanged."""
    a = b.assumptions
    px = closes(session, b.instrument.id, limit=260)
    fams: dict[str, D | None] = {}
    if a.price:
        fams["valuation"] = confluence.valuation_score(
            b.result.per_share.value / a.price - 1
        )
        if b.belief is not None:
            fams["belief"] = confluence.belief_score(
                a.price, b.belief.p10, b.belief.p50, b.belief.p90
            )
    if len(px) >= runner.TREND_DAYS:
        avg = sum(px[-runner.TREND_DAYS :], D(0)) / runner.TREND_DAYS
        fams["trend"] = confluence.trend_score(px[-1] / avg - 1) if avg else None
    else:
        fams["trend"] = None
    if len(px) >= 252 and px[-252] != 0:
        fams["momentum"] = confluence.momentum_score(px[-21] / px[-252] - 1)
    else:
        fams["momentum"] = None
    v = confluence.combine([confluence.Family(k, s) for k, s in fams.items()])
    family_scores = {k: None if s is None else _q(s) for k, s in fams.items()}
    inputs_hash = hashlib.sha256(
        json.dumps(
            {
                "run": b.run.input_hash,
                "price": None if a.price is None else str(a.price),
                "last_close": str(px[-1]) if px else None,
                "n_closes": len(px),
                "scorer": SCORER_VERSION,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    seen = session.scalar(
        select(Score.id).where(
            Score.instrument_id == b.instrument.id,
            Score.inputs_hash == inputs_hash,
        )
    )
    if seen is not None:
        return None
    return Score(
        instrument_id=b.instrument.id,
        family_scores=family_scores,
        combined_score=v.composite,
        verdict=v.verdict,
        inputs_hash=inputs_hash,
        scorer_version=SCORER_VERSION,
    )


def rescore(session: Session, b: Bundle) -> dict[str, int]:
    """Write the audit and score rows for a bundle. Returns counts of rows added."""
    out = {"audits": 0, "scores": 0}
    rows = (("audits", audit_row(session, b)), ("scores", score_row(session, b)))
    for key, row in rows:
        if row is not None:
            session.add(row)
            out[key] = 1
    return out


def trigger_for(session: Session, instrument_id: int, day: dt.date) -> str:
    """``filing`` when ``filings_check`` flagged a new filing in the last 2 days."""
    from sqlalchemy import text

    hit = session.execute(
        text(
            "SELECT 1 FROM jobs.data_quality WHERE instrument_id = :i "
            "AND flag = 'filing_new' AND created_at >= :since LIMIT 1"
        ),
        {"i": instrument_id, "since": day - dt.timedelta(days=2)},
    ).first()
    return "filing" if hit else "nightly"
