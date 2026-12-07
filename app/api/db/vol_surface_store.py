"""Store a fitted volatility surface in ``market.vol_surfaces`` (#108).

Also writes ``vol_surface_inputs``, one row per expiry.

``params`` holds ``VolSurface.to_record()`` unchanged. ``arbitrage_checks``
holds the pass flag, the reasons and the k range. ``inputs_hash`` is the
SHA-256 of the canonical JSON of the slice inputs, so a rerun on the same
chain can be recognised. Each expiry gets one ``vol_surface_inputs`` row: its
date (supplied by the caller), year fraction, forward, strikes used and fit
RMSE.

Every row keeps ``source`` (the caller says where the chain came from) and
``retrieved_at`` (the database default). A re-store for the same
``(underlying, as_of, model)`` violates the unique key and raises; the caller
decides whether to replace it.

Floats from the fit are quantised to the NUMERIC scales of the tables. Not an
authoritative price.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_EVEN, Decimal

from options_platform.surface.svi import SliceInput, VolSurface
from sqlalchemy.orm import Session

from app.api.db.models_market import VolSurface as VolSurfaceRow
from app.api.db.models_market import VolSurfaceInput as VolSurfaceInputRow

_Q8 = Decimal("0.00000001")
_Q12 = Decimal("0.000000000001")


def _dec(x: float, quant: Decimal) -> Decimal:
    return Decimal(repr(float(x))).quantize(quant, rounding=ROUND_HALF_EVEN)


def inputs_hash(inputs: Sequence[SliceInput]) -> str:
    payload = [
        {
            "expiry_years": s.expiry_years,
            "forward": s.forward,
            "strikes": list(s.strikes),
            "ivs": list(s.ivs),
        }
        for s in sorted(inputs, key=lambda s: s.expiry_years)
    ]
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


def store_vol_surface(
    session: Session,
    *,
    underlying_id: int,
    as_of_ts: dt.datetime,
    surface: VolSurface,
    inputs: Sequence[SliceInput],
    expiry_dates: Mapping[float, dt.date],
    source: str,
) -> int:
    """Add the surface and its per-expiry inputs to the session. Returns the surface id.

    ``expiry_dates`` maps each slice's ``expiry_years`` to its calendar date.
    A missing key raises ``KeyError``. Flushes so the id is available; the
    caller commits.
    """
    if not source.strip():
        raise ValueError("source is required")
    row = VolSurfaceRow(
        underlying_id=underlying_id,
        as_of_ts=as_of_ts,
        model=surface.model,
        params=surface.to_record(),
        arbitrage_checks={
            "passed": surface.passed,
            "reasons": list(surface.reasons),
            "k_range": list(surface.k_range),
        },
        inputs_hash=inputs_hash(inputs),
        source=source,
    )
    session.add(row)
    session.flush()
    for s in surface.slices:
        session.add(
            VolSurfaceInputRow(
                surface_id=row.id,
                expiry=expiry_dates[s.expiry_years],
                forward=_dec(s.forward, _Q8),
                strikes=[_dec(k, _Q8) for k in s.strikes],
                expiry_years=_dec(s.expiry_years, _Q8),
                fit_rmse=None if s.fit_rmse is None else _dec(s.fit_rmse, _Q12),
                source=source,
            )
        )
    session.flush()
    return row.id
