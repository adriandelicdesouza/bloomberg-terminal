"""Web API for the options PoC. FastAPI JSON backend. Serves the static frontend from
../web/static.

Every response carries an `explanations` list so the page can say what each number
means.
"""

from __future__ import annotations

import json
import math
import time
import urllib.request
from datetime import date
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from scipy.interpolate import griddata

try:  # package import in tests, flat import when run as a script
    from . import dividends
except ImportError:
    import dividends
from options_platform.data.market_data import YFinanceAdapter, rate_from_irx_percent
from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import crr_price
from options_platform.pricing.bsm import bsm_greeks, bsm_price
from options_platform.pricing.greeks import fd_greeks
from options_platform.pricing.implied_vol import solve_implied_vol
from options_platform.pricing.signals import mispricing

BLOOMBERG_QUOTE_URL = "http://127.0.0.1:8080/api/stock/{ticker}"
CACHE_TTL = 900
# Option-chain snapshots live under the repository's data/ directory, not the options
# package's
# default (which resolved to backend/data/cache) (#35).
OPTIONS_CACHE = Path(__file__).resolve().parent.parent / "data" / "options_cache"

router = APIRouter(prefix="/api/options")
_cache: dict[str, tuple[float, object]] = {}


def _cached(key: str, fn):
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1]
    value = fn()
    _cache[key] = (now, value)
    return value


def _note(title: str, text: str, level: str = "info") -> dict:
    return {"level": level, "title": title, "text": text}


def _intrinsic(spot: float, strike: float, ot: OptionType) -> float:
    return max(spot - strike, 0.0) if ot is OptionType.CALL else max(strike - spot, 0.0)


# ---------------- quote ----------------


def _quote_from_terminal(ticker: str) -> dict | None:
    """Reuse the Bloomberg-style terminal backend on this box. None if it is down."""
    try:
        with urllib.request.urlopen(
            BLOOMBERG_QUOTE_URL.format(ticker=ticker), timeout=8
        ) as r:
            data = json.loads(r.read())
    except Exception:
        return None
    price = (
        data.get("price") or data.get("current_price") or data.get("regularMarketPrice")
    )
    if price is None:
        return None
    return {
        "ticker": ticker,
        "name": data.get("name") or ticker,
        "price": float(price),
        "change_pct": data.get("change_pct"),
        "source": "bloomberg-terminal",
        "dividend_yield": data.get("dividend_yield"),
    }


def _quote_from_yfinance(ticker: str) -> dict:
    import yfinance as yf

    price = float(yf.Ticker(ticker).fast_info.last_price)
    return {
        "ticker": ticker,
        "name": ticker,
        "price": price,
        "change_pct": None,
        "source": "yfinance",
    }


@router.get("/quote/{ticker}")
def quote(ticker: str):
    ticker = ticker.upper()

    def load():
        q = _quote_from_terminal(ticker)
        if q is None:
            try:
                q = _quote_from_yfinance(ticker)
            except Exception as exc:
                raise HTTPException(503, f"no quote for {ticker}: {exc}") from exc
        return q

    q = dict(_cached(f"quote:{ticker}", load))
    if (
        q.get("dividend_yield") is None
    ):  # the terminal had no info payload: use dividend history
        q["dividend_yield"] = _cached(
            f"div:{ticker}",
            lambda: dividends.trailing_dividend_yield(ticker, q["price"]),
        )
    dy = q.get("dividend_yield")
    q["explanations"] = [
        _note(
            "Dividend yield",
            f"Trailing 12-month dividend yield {dy['value']:.2%} "
            f"({dy['source']}, as of {dy['as_of']}). "
            "It pre-fills q."
            if dy
            else "No dividend data for this ticker, so q is assumed to be 0. "
            "For a dividend payer that overprices "
            "calls and underprices puts.",
            "info" if dy else "warn",
        ),
        _note(
            "Quote source",
            "Pulled from the Bloomberg-style terminal on this server."
            if q["source"] == "bloomberg-terminal"
            else "Terminal was unreachable, so this came straight from yfinance.",
        ),
        _note(
            "Delay",
            "Free market data can lag real time. Treat as indicative, not a trade "
            "price.",
        ),
    ]
    return q


# ---------------- market snapshot ----------------


@router.get("/expiries/{ticker}")
def expiries(ticker: str):
    ticker = ticker.upper()

    def load():
        import yfinance as yf

        try:
            return sorted(yf.Ticker(ticker).options or ())
        except Exception as exc:
            raise HTTPException(503, str(exc)) from exc

    return {
        "ticker": ticker,
        "expiries": _cached(f"expiries:{ticker}", load),
        "explanations": [
            _note(
                "Expiries",
                "Listed expiry dates from the data feed. Past dates are not useful for "
                "pricing.",
            )
        ],
    }


@router.get("/market/{ticker}")
def market(ticker: str, expiry: date | None = None):
    ticker = ticker.upper()
    snap = YFinanceAdapter(cache_dir=OPTIONS_CACHE).fetch(ticker, expiry)
    rows = [
        {
            "strike": r.strike,
            "type": r.option_type.value,
            "bid": r.bid,
            "ask": r.ask,
            "last": r.last,
            "mid": r.mid,
            "market_iv": r.market_iv,
        }
        for r in snap.rows
    ]
    notes = []
    if snap.risk_free_rate is None:
        notes.append(
            _note("Rate missing", "Could not read ^IRX. Type a rate by hand.", "warn")
        )
    if snap.realized_vol is None:
        notes.append(
            _note(
                "Vol missing",
                "Not enough history for realized vol. Type a vol by hand.",
                "warn",
            )
        )
    if not rows:
        notes.append(
            _note(
                "No chain",
                "No option rows came back for this expiry. Market comparison is off.",
                "warn",
            )
        )
    for n in snap.notes:
        notes.append(_note("Data note", n, "warn"))
    notes.append(
        _note(
            "Realized vs implied",
            "Default vol is 30-day realized vol, a backward-looking stand-in. "
            "The market IV column is what options actually trade at.",
        )
    )
    return {
        "ticker": snap.ticker,
        "spot": snap.spot,
        "risk_free_rate": snap.risk_free_rate,
        "realized_vol": snap.realized_vol,
        "expiry": snap.expiry.isoformat() if snap.expiry else None,
        "rows": rows,
        "explanations": notes,
    }


# ---------------- pricing ----------------


class PriceRequest(BaseModel):
    spot: float = Field(gt=0)
    strike: float = Field(gt=0)
    t: float = Field(gt=0, description="years to expiry")
    rate: float
    vol: float = Field(gt=0)
    q: float = 0.0
    option_type: Literal["call", "put"]
    exercise: Literal["european", "american"] = "european"
    steps: int = Field(300, ge=20, le=2000)
    market_price: float | None = None


@router.post("/price")
def price(req: PriceRequest):
    ot = OptionType(req.option_type)
    ex = ExerciseStyle(req.exercise)
    intrinsic = _intrinsic(req.spot, req.strike, ot)
    bsm_ref = None

    if ex is ExerciseStyle.EUROPEAN:
        value = bsm_price(req.spot, req.strike, req.t, req.rate, req.vol, ot, req.q)
        greeks = bsm_greeks(req.spot, req.strike, req.t, req.rate, req.vol, ot, req.q)
        method = "BSM closed form"
    else:
        value = crr_price(
            req.spot, req.strike, req.t, req.rate, req.vol, ot, ex, req.q, req.steps
        )
        greeks = fd_greeks(
            lambda s, t, r, v: crr_price(
                s, req.strike, t, r, v, ot, ex, req.q, req.steps
            ),
            req.spot,
            req.t,
            req.rate,
            req.vol,
        )
        method = f"CRR binomial, {req.steps} steps, finite-difference Greeks"
        bsm_ref = bsm_price(req.spot, req.strike, req.t, req.rate, req.vol, ot, req.q)

    time_value = value - intrinsic
    expl = [
        _note(
            "Price split",
            f"Intrinsic {intrinsic:.4f} + time value {time_value:.4f} = {value:.4f}. "
            "Time value is what you pay for the chance the option moves further in the "
            "money.",
        )
    ]
    if ex is ExerciseStyle.AMERICAN:
        expl.append(
            _note(
                "American exercise",
                "Priced on a CRR tree that allows early exercise. Early exercise adds "
                "value mainly for puts, "
                "or for calls on stock that pays dividends.",
            )
        )
        expl.append(
            _note(
                "American vs European",
                f"Same inputs under BSM give {bsm_ref:.4f}. "
                f"The gap {value - bsm_ref:+.4f} is the early exercise premium.",
            )
        )
    else:
        expl.append(
            _note(
                "European exercise",
                "Priced with Black-Scholes-Merton. Exercise only at expiry.",
            )
        )
    if req.q == 0:
        expl.append(
            _note(
                "Dividend yield assumed 0",
                "q = 0 was used. If the stock pays dividends, enter its yield (the "
                "quote fills it when the data "
                "feed has one): ignoring it overprices calls and underprices puts.",
                "warn",
            )
        )
    else:
        expl.append(
            _note(
                "Dividend yield",
                f"Continuous dividend yield q = {req.q:.4%} is in the price.",
            )
        )
    if intrinsic > 0 and time_value < 1e-6:
        expl.append(
            _note(
                "No time value",
                "Price sits at intrinsic. Happens near expiry, or when vol is so low "
                "it barely matters.",
                "warn",
            )
        )
    if req.t < 14 / 365:
        expl.append(
            _note(
                "Short dated",
                "Under two weeks. Greeks change fast and small input errors move price "
                "a lot.",
                "warn",
            )
        )

    comparison = None
    if req.market_price and req.market_price > 0:
        sig = mispricing(value, req.market_price, req.vol)
        comparison = {
            "market_price": req.market_price,
            "price_gap": sig.price_gap,
            "price_gap_pct": sig.price_gap_pct,
        }
        if sig.price_gap > 1e-9:
            expl.append(
                _note(
                    "Model above market",
                    "Model says the option is worth more than the quote. Either the "
                    "market is cheap, "
                    "or your vol input is too high.",
                )
            )
        elif sig.price_gap < -1e-9:
            expl.append(
                _note(
                    "Model below market",
                    "Quote is above model value. Either the market is rich, or your "
                    "vol input is too low.",
                )
            )
        else:
            expl.append(_note("Model equals market", "No gap at this vol."))
        expl.append(
            _note(
                "A gap is not an edge",
                "Gaps come from bad inputs, wide bid-ask spreads and stale quotes too. "
                "Check the spread first.",
                "warn",
            )
        )

    one_sd = req.spot * req.vol * math.sqrt(req.t)
    expl.append(
        _note(
            "Expected move",
            f"At this vol the market prices a typical move of about +/-{one_sd:.2f} "
            f"({one_sd / req.spot * 100:.1f}%) by expiry. "
            "That is one standard deviation: "
            "roughly 2 in 3 outcomes should land inside it if the vol is right.",
        )
    )

    return {
        "expected_move": {"dollars": one_sd, "pct": one_sd / req.spot * 100},
        "price": value,
        "intrinsic": intrinsic,
        "time_value": time_value,
        "method": method,
        "greeks": {
            "delta": greeks.delta,
            "gamma": greeks.gamma,
            "theta_per_year": greeks.theta,
            "theta_per_day": greeks.theta / 365,
            "vega_per_vol_point": greeks.vega / 100,
            "rho_per_rate_point": greeks.rho / 100,
        },
        "bsm_reference": bsm_ref,
        "comparison": comparison,
        "explanations": expl,
    }


# ---------------- implied vol ----------------


class IVRequest(BaseModel):
    market_price: float = Field(gt=0)
    spot: float = Field(gt=0)
    strike: float = Field(gt=0)
    t: float = Field(gt=0)
    rate: float
    q: float = 0.0
    option_type: Literal["call", "put"]


@router.post("/iv")
def implied_vol(req: IVRequest):
    ot = OptionType(req.option_type)
    intrinsic = _intrinsic(req.spot, req.strike, ot)
    try:
        iv = solve_implied_vol(
            req.market_price,
            lambda v: bsm_price(req.spot, req.strike, req.t, req.rate, v, ot, req.q),
        )
    except ValueError as exc:
        return {
            "iv": None,
            "explanations": [
                _note(
                    "No implied vol",
                    f"No vol fits price {req.market_price:.4f} "
                    f"(intrinsic {intrinsic:.4f}). Solver said: {exc}.",
                    "warn",
                ),
                _note(
                    "Common causes",
                    "Price below intrinsic, a stale quote, a crossed bid-ask, or a "
                    "deep in-the-money option "
                    "where vol barely changes the price.",
                ),
            ],
        }
    return {
        "iv": iv,
        "explanations": [
            _note(
                "Implied vol",
                f"The vol that makes BSM price equal your price: {iv * 100:.2f}%.",
            ),
            _note(
                "Model assumption",
                "Solved with European BSM. American IV can differ a little.",
            ),
        ],
    }


# ---------------- volatility surface ----------------


def _mid_from_row(row) -> float | None:
    bid, ask, last = row.get("bid"), row.get("ask"), row.get("lastPrice")
    try:
        if bid and ask and float(bid) > 0 and float(ask) > 0:
            return (float(bid) + float(ask)) / 2
        if last and float(last) > 0:
            return float(last)
    except (TypeError, ValueError):
        return None
    return None


def _build_surface_points(
    ticker: str, n_expiries: int, rate: float | None, q: float
) -> dict:
    import yfinance as yf

    today = date.today()
    tk = yf.Ticker(ticker)
    spot = float(tk.fast_info.last_price)
    r_rate = rate
    if r_rate is None:
        try:
            irx = yf.Ticker("^IRX").history(period="5d", interval="1d")
            r_rate = (
                rate_from_irx_percent(float(irx["Close"].dropna().iloc[-1])) or 0.04
            )
        except Exception:
            r_rate = 0.04

    future = [d for d in sorted(tk.options or ()) if date.fromisoformat(d) > today][
        :n_expiries
    ]
    points, slices = [], []
    for exp in future:
        dte = (date.fromisoformat(exp) - today).days
        t = dte / 365.0
        chain = tk.option_chain(exp)
        used = skipped = 0
        for typ, df in (("call", chain.calls), ("put", chain.puts)):
            ot = OptionType(typ)
            for _, x in df.iterrows():
                k = float(x["strike"])
                if not (
                    (ot is OptionType.CALL and k >= spot)
                    or (ot is OptionType.PUT and k < spot)
                ):
                    continue
                mid = _mid_from_row(x)
                if not mid:
                    continue
                try:
                    iv = solve_implied_vol(
                        mid,
                        lambda v: bsm_price(spot, k, t, r_rate, v, ot, q),  # noqa: B023 - called synchronously in this iteration
                    )
                except ValueError:
                    skipped += 1
                    continue
                points.append((k, dte, iv))
                used += 1
        slices.append({"expiry": exp, "dte": dte, "points": used, "skipped": skipped})
    return {"spot": spot, "rate": r_rate, "points": points, "slices": slices}


@router.get("/surface/{ticker}")
def surface(
    ticker: str,
    n_expiries: int = Query(6, ge=2, le=12),
    rate: float | None = None,
    q: float = 0.0,
):
    ticker = ticker.upper()
    data = _cached(
        f"surface:{ticker}:{n_expiries}:{rate}:{q}",
        lambda: _build_surface_points(ticker, n_expiries, rate, q),
    )
    pts = data["points"]
    if len(pts) < 4:
        raise HTTPException(422, "Not enough solvable quotes to build a surface.")

    xs = np.array([p[0] for p in pts], dtype=float)
    ys = np.array([p[1] for p in pts], dtype=float)
    zs = np.array([p[2] for p in pts], dtype=float)
    gx = np.linspace(xs.min(), xs.max(), 40)
    gy = np.linspace(ys.min(), ys.max(), 30)
    gX, gY = np.meshgrid(gx, gy)
    gZ = griddata((xs, ys), zs, (gX, gY), method="linear")
    z_list = [[None if math.isnan(v) else float(v) for v in row] for row in gZ]

    thin = [s["expiry"] for s in data["slices"] if s["points"] < 3]
    skipped_total = sum(s["skipped"] for s in data["slices"])
    expl = [
        _note(
            "What this is",
            "Implied vol by strike (x) and days to expiry (y). Built from "
            "out-of-the-money mid prices, "
            "since those are usually the most reliable quotes.",
        ),
        _note(
            "Smile or skew",
            "Vol that changes with strike is the smile or skew. Index and single-stock "
            "puts often trade "
            "higher vol than calls. A flat surface means one vol fits everything.",
        ),
        _note(
            "Term structure",
            "Vol that changes with days to expiry is the term structure. Near-dated "
            "vol above far-dated vol "
            "often means a near-term event is priced in.",
        ),
        _note(
            "Blank regions",
            "Blank areas sit outside the quoted points. The grid between points is "
            "interpolated, "
            "so edges are less reliable than the dots.",
        ),
    ]
    if skipped_total:
        expl.append(
            _note(
                "Quotes thrown out",
                f"{skipped_total} quotes had no solvable vol and are left out, "
                "not filled in.",
                "warn",
            )
        )
    if thin:
        expl.append(
            _note(
                "Thin expiries",
                f"Fewer than 3 usable quotes for {', '.join(thin)}. "
                "Those slices are weak.",
                "warn",
            )
        )

    spot = data["spot"]
    per_expiry = []
    for s in data["slices"]:
        dte = s["dte"]
        pts_s = [p for p in pts if p[1] == dte]
        if len(pts_s) < 2:
            continue
        atm = min(pts_s, key=lambda p: abs(p[0] - spot))
        lo = min(pts_s, key=lambda p: abs(p[0] - 0.95 * spot))
        hi = min(pts_s, key=lambda p: abs(p[0] - 1.05 * spot))
        per_expiry.append(
            {
                "expiry": s["expiry"],
                "dte": dte,
                "atm_iv_pct": round(atm[2] * 100, 2),
                "skew_pts": round((lo[2] - hi[2]) * 100, 2),
                "expected_move_pct": round(atm[2] * math.sqrt(dte / 365) * 100, 2),
            }
        )

    read = []
    if per_expiry:
        near, far = per_expiry[0], per_expiry[-1]
        if near["atm_iv_pct"] > far["atm_iv_pct"] + 2:
            read.append(
                _note(
                    "Term structure: near is higher",
                    f"Vol for {near['expiry']} is {near['atm_iv_pct']}%, "
                    f"above {far['atm_iv_pct']}% further out. "
                    "The market expects a bigger move soon, often around an event such "
                    "as earnings. "
                    "This shape is called backwardation.",
                )
            )
        elif far["atm_iv_pct"] > near["atm_iv_pct"] + 2:
            read.append(
                _note(
                    "Term structure: rising with time",
                    f"Vol is {near['atm_iv_pct']}% near term and "
                    f"{far['atm_iv_pct']}% further out. "
                    "Calm now, more uncertainty later. This shape is called contango.",
                )
            )
        else:
            read.append(
                _note(
                    "Term structure: flat",
                    "Vol is about the same across expiries. No single event dominates "
                    "the market's view.",
                )
            )
        sk = near["skew_pts"]
        if sk > 2:
            read.append(
                _note(
                    "Skew: puts richer than calls",
                    f"Downside strikes trade {sk} vol points above upside "
                    "strikes. Investors pay extra for "
                    "protection against a fall. This is normal for stocks and indexes.",
                )
            )
        elif sk < -2:
            read.append(
                _note(
                    "Skew: calls richer than puts",
                    f"Upside strikes trade {-sk} vol points above downside "
                    "strikes. Unusual. Could reflect "
                    "demand for upside bets or takeover talk.",
                )
            )
        else:
            read.append(
                _note(
                    "Skew: balanced",
                    "Puts and calls at matching distances from spot trade at similar "
                    "vol. No strong fear or greed tilt.",
                )
            )
        read.append(
            _note(
                "Expected move",
                f"For {near['expiry']} the market prices about "
                f"+/-{near['expected_move_pct']}% by expiry "
                "(one standard deviation).",
            )
        )
    read.append(
        _note(
            "What this means for the stock",
            "Vol shows how big a move the market expects, not which way the stock will "
            "go. A high surface means "
            "wide swings are priced in. It does not say the stock will rise or fall.",
            "warn",
        )
    )

    return {
        "ticker": ticker,
        "spot": data["spot"],
        "rate": data["rate"],
        "per_expiry": per_expiry,
        "read": read,
        "x_strikes": [float(v) for v in gx],
        "y_dte": [float(v) for v in gy],
        "z_iv": z_list,
        "points": [{"strike": p[0], "dte": p[1], "iv": p[2]} for p in pts],
        "slices": data["slices"],
        "explanations": expl,
    }


async def value_error_handler(request, exc):
    return JSONResponse(status_code=400, content={"detail": str(exc)})
