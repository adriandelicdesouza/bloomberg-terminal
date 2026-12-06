"""Volatility smile analysis for one option expiry.

Input is one expiry's chain: quote time, expiry, spot, risk-free rate, dividend yield, and per
strike the call and put bid and ask. Nothing is filled in: a missing market field is an error that
names the field, and a missing quote is dropped with a warning that names the strike and side. The
BSM price and the IV solver are the existing ones;
this module only chooses quotes, checks them, and summarises the result.

Units. Rates and yields are decimals (0.045 means 4.5%). Implied vols are annualised decimals (0.25
means 25%). Times are calendar time: T = minutes from quote to expiry / (365 * 24 * 60). Expiry
without a time is taken as 16:00 US/Eastern, and that assumption is recorded as a warning. A naive
timestamp is read as US/Eastern.

Warnings. Each warning names its strike and side, and the reason. Chain-level warnings have no
strike and name the
field instead.

Run from the command line:  python -m options_platform.analytics.smile path/to/chain.csv
"""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import TextIO
from zoneinfo import ZoneInfo

import numpy as np

from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price
from options_platform.pricing.implied_vol import solve_implied_vol

ET = ZoneInfo("America/New_York")
DEFAULT_CLOSE = time(16, 0)
MINUTES_PER_YEAR = 365 * 24 * 60
CHAIN_FIELDS = (
    "quote_date",
    "expiry",
    "strike",
    "call_bid",
    "call_ask",
    "put_bid",
    "put_ask",
    "spot",
    "risk_free_rate",
    "dividend_yield",
)
QUOTE_FIELDS = ("call_bid", "call_ask", "put_bid", "put_ask")


@dataclass(frozen=True)
class SmileConfig:
    max_spread_frac: float = 0.25  # spread (ask - bid) as a fraction of mid
    parity_tol_frac: float = 0.005  # parity gap tolerance as a fraction of spot
    iv_agreement_tol: float = (
        0.02  # call and put vols at one strike may differ by this much (0.02 = 2 vol points)
    )
    skew_moneyness: float = 0.10  # log(K/F) offset for the skew points
    density: bool = True  # compute the Breeden-Litzenberger density from call mids


@dataclass(frozen=True)
class DataWarning:
    strike: float | None
    side: str | None
    reason: str

    def text(self) -> str:
        if self.strike is None:
            return f"chain: {self.reason}"
        where = f"strike {self.strike:g}" + (f" {self.side}" if self.side else "")
        return f"{where}: {self.reason}"


@dataclass(frozen=True)
class QuoteRow:
    strike: float
    call_bid: float | None
    call_ask: float | None
    put_bid: float | None
    put_ask: float | None


@dataclass(frozen=True)
class Chain:
    quote_time: datetime
    expiry: datetime
    spot: float
    rate: float
    dividend_yield: float
    rows: tuple[QuoteRow, ...]
    notes: tuple[DataWarning, ...] = ()


@dataclass(frozen=True)
class SmileRow:
    strike: float
    call_iv: float | None
    put_iv: float | None
    parity_gap: (
        float | None
    )  # (C - P) - (S e^{-qT} - K e^{-rT}), in dollars; None if a side is missing
    parity_ok: bool | None  # None when parity could not be checked
    usable: bool  # used in the smile: OTM-side vol present, parity and agreement not failed
    basis: str  # side whose vol is used: "call" if K >= F, else "put"
    smile_vol: float | None


@dataclass(frozen=True)
class SmileSummary:
    forward: float
    t_years: float
    atm_vol: float | None
    skew_vol_points: float | None  # vol(K/F = e^-m) - vol(K/F = e^+m), annualised decimal
    skew_slope: float | None  # least-squares slope of vol on log(K/F), per unit of log-moneyness
    one_sd_move: float | None  # S * sigma_ATM * sqrt(T), dollars
    one_sd_pct: float | None
    one_sd_down: float | None  # spot minus the move
    one_sd_up: float | None  # spot plus the move
    quadratic_fit: (
        tuple[float, float, float] | None
    )  # coefficients a, b, c in vol = a x^2 + b x + c, x = log(K/F)
    quadratic_rmse: float | None
    density_mass: (
        float | None
    )  # trapezoid integral of the density over quoted strikes (about e^{rT} if complete)
    density_negative_share: float | None


@dataclass(frozen=True)
class SmileResult:
    chain: Chain
    config: SmileConfig
    rows: tuple[SmileRow, ...]
    summary: SmileSummary
    warnings: tuple[DataWarning, ...]
    density: tuple[tuple[float, float], ...] = field(default=())  # (strike, density per dollar)


# ---------------------------------------------------------------- input parsing


def _required(name: str, value) -> str:
    if value is None or str(value).strip() == "":
        raise ValueError(f"missing required field: {name}")
    return str(value).strip()


def _number(name: str, value, where: str = "") -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} is not a number{where}: {value!r}") from None


def _rate_like(name: str, x: float) -> None:
    if abs(x) > 1.0:
        raise ValueError(
            f"{name} = {x:g} looks like a percent. Pass a decimal (0.045 for 4.5%); "
            "values above 1.0 are rejected."
        )
    if abs(x) > 0.5:
        raise ValueError(f"{name} = {x:g} is above 50%. Check the units; a decimal is expected.")


def _timestamp(name: str, text: str, *, default_time: time | None = None) -> tuple[datetime, bool]:
    """Parse an ISO timestamp. Returns (datetime, whether a default time was applied)."""
    raw = text.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"{name} is not an ISO date or timestamp: {text!r}") from None
    defaulted = False
    if len(raw) == 10:  # date only
        if default_time is None:
            raise ValueError(f"{name} needs a time of day, e.g. 2026-11-13T10:00 (got {text!r})")
        parsed = datetime.combine(parsed.date(), default_time)
        defaulted = True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ET)
    return parsed, defaulted


def build_chain(
    rows: Sequence[Mapping], *, quote_date: str, expiry: str, spot, risk_free_rate, dividend_yield
) -> Chain:
    """Validate market fields and strike rows. Used by both the CSV reader and the manual form."""
    qt_text = _required("quote_date", quote_date)
    ex_text = _required("expiry", expiry)
    quote_time, _ = _timestamp("quote_date", qt_text)
    expiry_time, expiry_defaulted = _timestamp("expiry", ex_text, default_time=DEFAULT_CLOSE)
    s = _number("spot", _required("spot", spot))
    r = _number("risk_free_rate", _required("risk_free_rate", risk_free_rate))
    q = _number("dividend_yield", _required("dividend_yield", dividend_yield))
    if s is None or s <= 0:
        raise ValueError("spot must be a positive number")
    _rate_like("risk_free_rate", r)
    _rate_like("dividend_yield", q)
    if expiry_time <= quote_time:
        raise ValueError(
            f"expiry {expiry_time.isoformat()} is not after the quote time "
            f"{quote_time.isoformat()}: "
            "the options have expired or the timestamps are wrong"
        )

    notes: list[DataWarning] = []
    if expiry_defaulted:
        notes.append(DataWarning(None, None, "expiry has no time of day; 16:00 US/Eastern assumed"))

    quote_rows = []
    for i, row in enumerate(rows, start=1):
        where = f" (row {i})"
        strike = _number("strike", _required("strike", row.get("strike")), where)
        if strike is None or strike <= 0:
            raise ValueError(f"strike must be positive{where}")
        quotes = {k: _number(k, row.get(k), where) for k in QUOTE_FIELDS}
        quote_rows.append(
            QuoteRow(
                strike, quotes["call_bid"], quotes["call_ask"], quotes["put_bid"], quotes["put_ask"]
            )
        )
    if not quote_rows:
        raise ValueError("the chain has no strike rows")
    return Chain(
        quote_time=quote_time,
        expiry=expiry_time,
        spot=s,
        rate=r,
        dividend_yield=q,
        rows=tuple(sorted(quote_rows, key=lambda x: x.strike)),
        notes=tuple(notes),
    )


def chain_from_csv(source: str | Path | TextIO) -> Chain:
    """Read one expiry from CSV (a path or an open text file). Every required column must be
    present, and the
    market fields must agree across rows."""
    if isinstance(source, (str, Path)):
        with open(source, newline="", encoding="utf-8") as handle:
            return _chain_from_handle(handle)
    return _chain_from_handle(source)


def _chain_from_handle(handle: TextIO) -> Chain:
    reader = csv.DictReader(handle)
    columns = set(reader.fieldnames or ())
    for name in CHAIN_FIELDS:
        if name not in columns:
            raise ValueError(f"missing required column: {name}")
    rows = list(reader)
    if not rows:
        raise ValueError("the file has no data rows")
    first = rows[0]
    market = {
        k: first[k] for k in ("quote_date", "expiry", "spot", "risk_free_rate", "dividend_yield")
    }
    for i, row in enumerate(rows, start=2):
        for k, v in market.items():
            if (row.get(k) or "").strip() != (v or "").strip():
                raise ValueError(
                    f"line {i}: {k} differs from line 2 ({row.get(k)!r} vs {v!r}); "
                    "one file must hold one expiry and one quote time"
                )
    return build_chain(rows, **market)


# ---------------------------------------------------------------- analysis


def _mid(bid: float | None, ask: float | None, cfg: SmileConfig) -> tuple[float | None, str | None]:
    if bid is None or ask is None:
        return None, "missing bid or ask"
    if bid <= 0:
        return None, "zero bid"
    if ask <= 0:
        return None, "zero ask"
    if bid > ask:
        return None, f"crossed market (bid {bid:g} above ask {ask:g})"
    mid = 0.5 * (bid + ask)
    spread = (ask - bid) / mid
    if spread > cfg.max_spread_frac:
        return None, f"spread {spread:.0%} of mid exceeds {cfg.max_spread_frac:.0%}"
    return mid, None


def _implied_vol(
    price: float, spot: float, strike: float, t: float, r: float, q: float, ot: OptionType
) -> tuple[float | None, str | None]:
    try:
        return solve_implied_vol(price, lambda v: bsm_price(spot, strike, t, r, v, ot, q)), None
    except ValueError as error:
        return None, f"no identified vol ({error})"


def analyse(chain: Chain, config: SmileConfig | None = None) -> SmileResult:
    config = config or SmileConfig()
    S, r, q = chain.spot, chain.rate, chain.dividend_yield
    T = (chain.expiry - chain.quote_time) / timedelta(minutes=1) / MINUTES_PER_YEAR
    warnings: list[DataWarning] = list(chain.notes)
    if T < 1 / 365:
        warnings.append(
            DataWarning(
                None,
                None,
                f"very short expiry (T = {T * 365 * 24:.1f} hours): implied vols are unstable",
            )
        )
    F = S * math.exp((r - q) * T)
    df_r, df_q = math.exp(-r * T), math.exp(-q * T)

    prices: dict[float, dict[str, float | None]] = {}
    ivs: dict[float, dict[str, float | None]] = {}
    for row in chain.rows:
        prices[row.strike], ivs[row.strike] = {}, {}
        for side, ot, bid, ask in (
            ("call", OptionType.CALL, row.call_bid, row.call_ask),
            ("put", OptionType.PUT, row.put_bid, row.put_ask),
        ):
            mid, reason = _mid(bid, ask, config)
            if reason:
                warnings.append(DataWarning(row.strike, side, f"quote dropped: {reason}"))
            prices[row.strike][side] = mid
            iv = None
            if mid is not None:
                iv, why = _implied_vol(mid, S, row.strike, T, r, q, ot)
                if why:
                    warnings.append(DataWarning(row.strike, side, f"quote dropped: {why}"))
            ivs[row.strike][side] = iv

    rows: list[SmileRow] = []
    tol = config.parity_tol_frac * S
    for row in chain.rows:
        k = row.strike
        c, p = prices[k]["call"], prices[k]["put"]
        gap = None
        parity_ok: bool | None = None
        if c is not None and p is not None:
            gap = (c - p) - (S * df_q - k * df_r)
            parity_ok = abs(gap) <= tol
            if not parity_ok:
                warnings.append(
                    DataWarning(
                        k,
                        None,
                        f"put-call parity gap {gap:+.4f} exceeds {tol:.4f} "
                        f"({config.parity_tol_frac:.1%} of spot)",
                    )
                )
        else:
            warnings.append(
                DataWarning(k, None, "parity not checked: a call or put mid is missing")
            )
        civ, piv = ivs[k]["call"], ivs[k]["put"]
        agree_ok: bool | None = None
        if civ is not None and piv is not None:
            agree_ok = abs(civ - piv) <= config.iv_agreement_tol
            if not agree_ok:
                warnings.append(
                    DataWarning(
                        k,
                        None,
                        f"call IV {civ:.4f} and put IV {piv:.4f} disagree by "
                        f"{abs(civ - piv):.4f} (limit {config.iv_agreement_tol:.4f})",
                    )
                )
        basis = "call" if k >= F else "put"
        smile_vol = ivs[k][basis]
        usable = smile_vol is not None and parity_ok is not False and agree_ok is not False
        if smile_vol is None:
            warnings.append(DataWarning(k, basis, f"not in the smile: no {basis} vol"))
        rows.append(
            SmileRow(k, civ, piv, gap, parity_ok, usable, basis, smile_vol if usable else None)
        )

    usable_rows = [r_ for r_ in rows if r_.usable]
    x = np.array([math.log(r_.strike / F) for r_ in usable_rows])
    v = np.array([r_.smile_vol for r_ in usable_rows])
    order = np.argsort(x)
    x, v = x[order], v[order]

    def at(xq: float) -> float | None:
        if len(x) < 2 or not (x[0] <= xq <= x[-1]):
            return None
        return float(np.interp(xq, x, v))

    atm = at(0.0)
    if atm is None:
        warnings.append(
            DataWarning(None, None, "ATM vol not bracketed by usable strikes around the forward")
        )
    m = config.skew_moneyness
    lo, hi = at(-m), at(m)
    skew = (lo - hi) if (lo is not None and hi is not None) else None
    if skew is None:
        warnings.append(
            DataWarning(
                None, None, f"skew not computed: usable strikes do not bracket log(K/F) = +/-{m:g}"
            )
        )
    slope = float(np.polyfit(x, v, 1)[0]) if len(x) >= 2 else None
    move = S * atm * math.sqrt(T) if atm is not None else None
    quad, rmse = None, None
    if len(x) >= 3:
        a, b, c = (float(t) for t in np.polyfit(x, v, 2))
        quad = (a, b, c)
        rmse = float(np.sqrt(np.mean((np.polyval([a, b, c], x) - v) ** 2)))

    density: list[tuple[float, float]] = []
    mass = neg_share = None
    if config.density:
        calls = sorted(
            (r_.strike, prices[r_.strike]["call"])
            for r_ in chain.rows
            if prices[r_.strike]["call"] is not None and ivs[r_.strike]["call"] is not None
        )
        if len(calls) >= 3:
            K = np.array([c_[0] for c_ in calls])
            C = np.array([c_[1] for c_ in calls])
            h0, h1 = K[1:-1] - K[:-2], K[2:] - K[1:-1]
            d2 = 2 * ((C[2:] - C[1:-1]) / h1 - (C[1:-1] - C[:-2]) / h0) / (h0 + h1)
            dens = math.exp(r * T) * d2
            density = [(float(k_), float(d_)) for k_, d_ in zip(K[1:-1], dens, strict=True)]
            for k_, d_ in density:
                if d_ < 0:
                    warnings.append(
                        DataWarning(
                            k_,
                            "call",
                            f"risk-neutral density negative ({d_:.4g}): "
                            "no-arbitrage check fails or the quote is noisy",
                        )
                    )
            area = np.trapezoid(dens, K[1:-1])
            pos = np.trapezoid(np.clip(dens, 0, None), K[1:-1])
            neg = np.trapezoid(np.clip(-dens, 0, None), K[1:-1])
            mass = float(area)
            neg_share = float(neg / (pos + neg)) if (pos + neg) > 0 else None
        else:
            warnings.append(
                DataWarning(None, None, "density not computed: fewer than three call mids")
            )

    summary = SmileSummary(
        forward=F,
        t_years=T,
        atm_vol=atm,
        skew_vol_points=skew,
        skew_slope=slope,
        one_sd_move=move,
        one_sd_pct=(move / S if move is not None else None),
        one_sd_down=(S - move if move is not None else None),
        one_sd_up=(S + move if move is not None else None),
        quadratic_fit=quad,
        quadratic_rmse=rmse,
        density_mass=mass,
        density_negative_share=neg_share,
    )
    return SmileResult(
        chain=chain,
        config=config,
        rows=tuple(rows),
        summary=summary,
        warnings=tuple(warnings),
        density=tuple(density),
    )


# ---------------------------------------------------------------- output


def _cell(x: float | None, fmt: str) -> str:
    return "-" if x is None else fmt.format(x)


def render_text(result: SmileResult) -> str:
    s, c = result.summary, result.chain
    lines = [
        f"Quote {c.quote_time.isoformat()}  expiry {c.expiry.isoformat()}  "
        f"T = {s.t_years:.5f} years",
        f"Spot {c.spot:.4f}  rate {c.rate:.4f} (decimal)  "
        f"dividend yield {c.dividend_yield:.4f} (decimal)",
        f"Forward F = S exp((r-q)T) = {s.forward:.4f}",
    ]

    def vol(x):
        return "n/a" if x is None else f"{x:.4f} (annualised decimal, {x:.2%})"

    lines.append(f"ATM vol at F: {vol(s.atm_vol)}")
    if s.skew_vol_points is not None:
        lines.append(
            f"Skew: vol at K/F=e^-{result.config.skew_moneyness:g} minus vol at K/F=e^+"
            f"{result.config.skew_moneyness:g} = {s.skew_vol_points:+.4f} (annualised decimal)"
        )
    if s.skew_slope is not None:
        lines.append(
            f"Skew slope: d vol / d log(K/F) = {s.skew_slope:+.4f} "
            "(annualised decimal per unit log-moneyness)"
        )
    if s.one_sd_move is not None:
        lines.append(
            f"One-standard-deviation move: S sigma sqrt(T) = ${s.one_sd_move:.2f} "
            f"({s.one_sd_pct:.2%} of spot); range ${s.one_sd_down:.2f} to ${s.one_sd_up:.2f} "
            f"(down ${c.spot - s.one_sd_down:.2f}, up ${s.one_sd_up - c.spot:.2f})"
        )
    if s.quadratic_fit is not None:
        a, b, cc = s.quadratic_fit
        lines.append(
            f"Quadratic smile fit: vol = {a:.4f} x^2 {b:+.4f} x {cc:+.4f}, x = log(K/F); "
            f"RMSE {s.quadratic_rmse:.4f}"
        )
    if s.density_mass is not None:
        neg = "n/a" if s.density_negative_share is None else f"{s.density_negative_share:.1%}"
        lines.append(
            f"Breeden-Litzenberger density: integral over quoted strikes {s.density_mass:.4f} "
            f"(about e^rT = {math.exp(c.rate * s.t_years):.4f} if the strikes covered the mass); "
            f"negative share {neg}"
        )
    lines.append("")
    lines.append(
        f"{'strike':>10} {'call IV':>10} {'put IV':>10} {'parity gap':>12} "
        f"{'basis':>6} {'usable':>7}"
    )
    for r_ in result.rows:
        lines.append(
            f"{r_.strike:>10.2f} {_cell(r_.call_iv, '{:.4f}'):>10} "
            f"{_cell(r_.put_iv, '{:.4f}'):>10} "
            f"{_cell(r_.parity_gap, '{:+.4f}'):>12} {r_.basis:>6} {str(r_.usable):>7}"
        )
    lines.append("")
    lines.append(f"Warnings ({len(result.warnings)}):")
    if result.warnings:
        lines.extend(f"  - {w.text()}" for w in result.warnings)
    else:
        lines.append("  none")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Volatility smile for one expiry from a CSV chain."
    )
    parser.add_argument("csv")
    parser.add_argument(
        "--max-spread", type=float, default=0.25, help="max (ask-bid)/mid, default 0.25"
    )
    args = parser.parse_args(argv)
    try:
        chain = chain_from_csv(args.csv)
    except ValueError as error:
        print(f"error: {error}")
        return 2
    print(render_text(analyse(chain, SmileConfig(max_spread_frac=args.max_spread))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
