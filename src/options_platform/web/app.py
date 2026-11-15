"""Web API for the options PoC. FastAPI JSON backend. Serves the static frontend from ../web/static.

Every response carries an `explanations` list so the page can say what each number means.
"""

from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from scipy.interpolate import make_smoothing_spline

from options_platform.data.market_data import (
    YFinanceAdapter,
    rate_from_irx_percent,
    trailing_dividend_yield,
)
from options_platform.data.quotes import (
    MIN_MID_PRICE as SURFACE_MIN_MID,
)
from options_platform.data.quotes import (
    SURFACE_IV_RANGE,
    SURFACE_MONEYNESS_BAND,
    SURFACE_SMOOTHING,
    checked_mid,
)
from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import (
    AMERICAN_VOL_FLOOR,
    DEFAULT_TREE_STEPS,
    REFERENCE_TREE_STEPS,
    crr_price,
    crr_price_detail,
    leisen_reimer_price,
)
from options_platform.pricing.bsm import bsm_greeks, bsm_price
from options_platform.pricing.greeks import fd_greeks
from options_platform.pricing.implied_vol import solve_implied_vol
from options_platform.pricing.signals import mispricing

STATIC_DIR = Path(__file__).parent / "static"
BLOOMBERG_QUOTE_URL = "http://127.0.0.1:8080/api/stock/{ticker}"
CACHE_TTL = 900
# Ticker symbols: a letter, then up to nine letters, digits, dots or dashes (AAPL, BRK.B, BF-B,
# BRK2).
# Anything else is rejected before it can reach an internal URL or a cache key (#15).
# fullmatch on an uppercased string rules out query strings, slashes, whitespace and traversal
# segments like "..".
TICKER_PATTERN = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
CACHE_MAX_ENTRIES = 512

# Rate limit (#15, #35): each client may send RATE_LIMIT_REQUESTS requests to /api/* routes per
# RATE_LIMIT_WINDOW seconds; the next one gets 429 with a Retry-After header.
#
# The client key is the socket peer address, except when that peer is a trusted tunnel peer. Only
# then is the CF-Connecting-IP header read (it is the visitor's address as Cloudflare saw it), and
# only if it parses as an IP address. Any other header, such as X-Forwarded-For, is ignored, and
# CF-Connecting-IP from an untrusted peer is ignored too, because any caller can set it.
#
# Trusted peers come from the environment variable OPTIONS_TRUSTED_PROXIES: a comma-separated list
# of IP addresses or CIDR networks, e.g. OPTIONS_TRUSTED_PROXIES=127.0.0.1,::1 when cloudflared runs
# on this host and connects to the app over loopback. The default is empty: nothing is trusted, so
# behind a tunnel all clients share the connector's bucket until the variable is set. Set it only
# when the app cannot be reached except through the tunnel; otherwise a client that reaches the app
# directly could set CF-Connecting-IP to any address and get a fresh bucket each time.
TRUSTED_PROXY_ENV = "OPTIONS_TRUSTED_PROXIES"
TRUSTED_PROXY_NETWORKS = tuple(
    ipaddress.ip_network(item.strip(), strict=False)
    for item in os.environ.get(TRUSTED_PROXY_ENV, "").split(",")
    if item.strip()
)
RATE_LIMIT_REQUESTS = 60
RATE_LIMIT_WINDOW = 60.0
RATE_LIMIT_MAX_CLIENTS = (
    4096  # bounds memory: at the cap, the client with the oldest hit is forgotten
)


class _RevalidatingStatic(StaticFiles):
    """Static files that browsers and Cloudflare must revalidate, so a deploy is never served from
    a stale cached copy (an old app.js against a new page left a button doing nothing)."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _asset_version() -> str:
    """Changes when a static file changes; appended to asset URLs so each deploy busts caches."""
    newest = max(f.stat().st_mtime_ns for f in STATIC_DIR.iterdir() if f.is_file())
    return str(newest // 1_000_000_000)


def _page(name: str) -> HTMLResponse:
    html = (STATIC_DIR / name).read_text(encoding="utf-8").replace("{{v}}", _asset_version())
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


app = FastAPI(title="Options pricing PoC")
app.mount("/static", _RevalidatingStatic(directory=STATIC_DIR), name="static")
_cache: dict[str, tuple[float, object]] = {}
_rate_hits: dict[str, deque[float]] = {}
_rate_lock = threading.Lock()


def _clean_ticker(raw: str) -> str:
    """Uppercase and validate a ticker path parameter. Returns 400 for anything malformed."""
    ticker = raw.strip().upper()
    if not TICKER_PATTERN.fullmatch(ticker):
        raise HTTPException(
            400, "ticker must start with a letter, then 0 to 9 letters, digits, dots or dashes"
        )
    return ticker


def _rate_limit_check(client: str, now: float) -> float | None:
    """Record one request from `client`. Returns None if allowed, else seconds until a slot
    frees."""
    with _rate_lock:
        hits = _rate_hits.get(client)
        if hits is None:
            if len(_rate_hits) >= RATE_LIMIT_MAX_CLIENTS:
                for other in list(_rate_hits):
                    while _rate_hits[other] and now - _rate_hits[other][0] >= RATE_LIMIT_WINDOW:
                        _rate_hits[other].popleft()
                    if not _rate_hits[other]:
                        del _rate_hits[other]
            if len(_rate_hits) >= RATE_LIMIT_MAX_CLIENTS:
                del _rate_hits[min(_rate_hits, key=lambda c: _rate_hits[c][-1])]
            hits = _rate_hits[client] = deque()
        while hits and now - hits[0] >= RATE_LIMIT_WINDOW:
            hits.popleft()
        if len(hits) >= RATE_LIMIT_REQUESTS:
            return RATE_LIMIT_WINDOW - (now - hits[0])
        hits.append(now)
        return None


def _is_trusted_proxy(peer: str) -> bool:
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return any(address in network for network in TRUSTED_PROXY_NETWORKS)


def _client_key(request: Request) -> str:
    """The address the rate limit is keyed on (#35). See the comment above RATE_LIMIT_REQUESTS."""
    peer = request.client.host if request.client else "unknown"
    if _is_trusted_proxy(peer):
        forwarded = request.headers.get("cf-connecting-ip", "").strip()
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            pass
    return peer


@app.middleware("http")
async def _rate_limit_middleware(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    wait = _rate_limit_check(_client_key(request), time.monotonic())
    if wait is not None:
        retry_after = str(max(1, math.ceil(wait)))
        return JSONResponse(
            status_code=429,
            content={
                "detail": f"Rate limit: {RATE_LIMIT_REQUESTS} API requests per "
                f"{int(RATE_LIMIT_WINDOW)} s per client. "
                f"Try again in {retry_after} s."
            },
            headers={"Retry-After": retry_after},
        )
    return await call_next(request)


def _cache_lookup(key: str):
    """A cached value younger than CACHE_TTL, or None."""
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    return None


def _cache_store(key: str, value) -> None:
    """Store a value, evicting expired and then oldest entries when the cache is full."""
    now = time.time()
    if len(_cache) >= CACHE_MAX_ENTRIES:
        for stale_key in [k for k, (ts, _) in _cache.items() if now - ts >= CACHE_TTL]:
            del _cache[stale_key]
        while len(_cache) >= CACHE_MAX_ENTRIES:
            del _cache[min(_cache, key=lambda k: _cache[k][0])]
    _cache[key] = (now, value)


def _cached(key: str, fn):
    """Return a cached value younger than CACHE_TTL, evicting expired and oldest entries."""
    hit = _cache_lookup(key)
    if hit is not None:
        return hit
    value = fn()
    _cache_store(key, value)
    return value


def _note(title: str, text: str, level: str = "info") -> dict:
    return {"level": level, "title": title, "text": text}


def _intrinsic(spot: float, strike: float, ot: OptionType) -> float:
    return max(spot - strike, 0.0) if ot is OptionType.CALL else max(strike - spot, 0.0)


# ---------------- quote ----------------


def _quote_from_terminal(ticker: str) -> dict | None:
    """Reuse the Bloomberg-style terminal backend on this box. None if it is down."""
    try:
        url = BLOOMBERG_QUOTE_URL.format(ticker=urllib.parse.quote(ticker, safe=""))
        with urllib.request.urlopen(url, timeout=8) as r:
            data = json.loads(r.read())
    except Exception:
        return None
    price = data.get("price") or data.get("current_price") or data.get("regularMarketPrice")
    if price is None:
        return None
    return {
        "ticker": ticker,
        "name": data.get("name") or ticker,
        "price": float(price),
        "change_pct": data.get("change_pct"),
        "source": "bloomberg-terminal",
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


@app.get("/api/quote/{ticker}")
def quote(ticker: str):
    ticker = _clean_ticker(ticker)

    def load():
        q = _quote_from_terminal(ticker)
        if q is None:
            try:
                q = _quote_from_yfinance(ticker)
            except Exception as exc:
                raise HTTPException(503, f"no quote for {ticker}: {exc}") from exc
        return q

    q = dict(_cached(f"quote:{ticker}", load))
    q["explanations"] = [
        _note(
            "Quote source",
            "Pulled from the Bloomberg-style terminal on this server."
            if q["source"] == "bloomberg-terminal"
            else "Terminal was unreachable, so this came straight from yfinance.",
        ),
        _note(
            "Delay", "Free market data can lag real time. Treat as indicative, not a trade price."
        ),
    ]
    return q


# ---------------- market snapshot ----------------


@app.get("/api/expiries/{ticker}")
def expiries(ticker: str):
    ticker = _clean_ticker(ticker)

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
                "Listed expiry dates from the data feed. Past dates are not useful for pricing.",
            )
        ],
    }


@app.get("/api/market/{ticker}")
def market(ticker: str, expiry: date | None = None):
    ticker = _clean_ticker(ticker)
    snap = YFinanceAdapter().fetch(ticker, expiry)
    rows = [
        {
            "strike": r.strike,
            "type": r.option_type.value,
            "bid": r.bid,
            "ask": r.ask,
            "last": r.last_trade,
            "mid": r.mid,
            "quote_issue": r.quote_issue,
            "market_iv": r.market_iv,
        }
        for r in snap.rows
    ]
    notes = []
    if snap.risk_free_rate is None:
        notes.append(_note("Rate missing", "Could not read ^IRX. Type a rate by hand.", "warn"))
    if snap.realized_vol is None:
        notes.append(
            _note("Vol missing", "Not enough history for realized vol. Type a vol by hand.", "warn")
        )
    if not rows:
        notes.append(
            _note(
                "No chain",
                "No option rows came back for this expiry. Market comparison is off.",
                "warn",
            )
        )
    if snap.dividend_yield is None:
        notes.append(
            _note(
                "Dividend yield missing",
                "No dividend history came back. q = 0 is assumed, not sourced, unless you type a "
                "yield.",
                "warn",
            )
        )
    else:
        notes.append(
            _note(
                "Dividend yield",
                f"q = {snap.dividend_yield:.4%} from {snap.dividend_source}. "
                "Loaded into the q field; "
                "change it by hand if you have a better figure.",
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
        "dividend_yield": snap.dividend_yield,
        "dividend_source": snap.dividend_source,
        "q_assumed_zero": snap.dividend_yield is None,
        "realized_vol": snap.realized_vol,
        "expiry": snap.expiry.isoformat() if snap.expiry else None,
        "rows": rows,
        "explanations": notes,
    }


# ---------------- dividends (#14) ----------------


def _resolve_q(q: float | None) -> tuple[float, str]:
    """Dividend yield used for a request, and where it came from. Never silently zero."""
    if q is None:
        return 0.0, "assumed 0: no dividend yield was supplied"
    return q, "as supplied with the request"


def _q_note(q: float, source: str) -> dict:
    return _note(
        "Dividend yield used",
        f"q = {q:.4%} ({source}). Dividends shift the forward and the early-exercise decision. "
        "Use the yield from the market panel for a dividend payer.",
        "warn" if source.startswith("assumed") else "info",
    )


# ---------------- pricing ----------------


class PriceRequest(BaseModel):
    spot: float = Field(gt=0)
    strike: float = Field(gt=0)
    t: float = Field(gt=0, description="years to expiry")
    rate: float
    vol: float = Field(gt=0)
    q: float | None = Field(
        None, description="continuous dividend yield as a decimal; omitted means 0 and is said so"
    )
    option_type: Literal["call", "put"]
    exercise: Literal["european", "american"] = "european"
    steps: int = Field(DEFAULT_TREE_STEPS, ge=20, le=2000)
    market_price: float | None = None


@app.post("/api/price")
def price(req: PriceRequest):
    ot = OptionType(req.option_type)
    q, q_source = _resolve_q(req.q)
    ex = ExerciseStyle(req.exercise)
    intrinsic = _intrinsic(req.spot, req.strike, ot)
    bsm_ref = None

    if ex is ExerciseStyle.EUROPEAN:
        value = bsm_price(req.spot, req.strike, req.t, req.rate, req.vol, ot, q)
        greeks = bsm_greeks(req.spot, req.strike, req.t, req.rate, req.vol, ot, q)
        method = "BSM closed form"
    else:
        # Issue #34: a vol too small for the tree is floored (AMERICAN_VOL_FLOOR), not rejected.
        # Everything American is then computed at the vol the tree used, and the response says so.
        tree = crr_price_detail(
            req.spot, req.strike, req.t, req.rate, req.vol, ot, ex, q, req.steps
        )
        vol_tree = tree.vol_used
        value = tree.price
        greeks = fd_greeks(
            lambda s, t, r, v: crr_price(s, req.strike, t, r, v, ot, ex, q, req.steps),
            req.spot,
            req.t,
            req.rate,
            vol_tree,
        )
        method = f"CRR binomial, {req.steps} steps, finite-difference Greeks"
        bsm_ref = bsm_price(req.spot, req.strike, req.t, req.rate, vol_tree, ot, q)

    time_value = value - intrinsic
    expl = [
        _note(
            "Price split",
            f"Intrinsic {intrinsic:.4f} + time value {time_value:.4f} = {value:.4f}. "
            "Time value is what you pay for the chance the option moves further in the money.",
        )
    ]
    tree_error = None
    if ex is ExerciseStyle.AMERICAN:
        if tree.floored:
            expl.append(
                _note(
                    "Vol floored",
                    f"Vol {req.vol:.6f} is too small for a {req.steps}-step tree, so the American "
                    f"price, Greeks and tree checks use vol {vol_tree:.4f} (the floor, "
                    f"AMERICAN_VOL_FLOOR = {AMERICAN_VOL_FLOOR}, or the rate-based minimum). "
                    "The figures are for that vol, not the one requested.",
                    "warn",
                )
            )
        # Tree error (issue #9): the distance from the CRR value to a Leisen-Reimer reference at
        # REFERENCE_TREE_STEPS. Leisen-Reimer converges much faster than CRR, so the reference is
        # close to the American price. It is a guide, not a bound. The early exercise premium should
        # be well clear of it
        # before it is read as signal.
        reference = leisen_reimer_price(
            req.spot, req.strike, req.t, req.rate, vol_tree, ot, ex, q, REFERENCE_TREE_STEPS
        )
        tree_error = abs(value - reference)
        expl.append(
            _note(
                "American exercise",
                "Priced on a CRR tree that allows early exercise. Early exercise adds value mainly "
                "for puts, "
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
        premium = value - bsm_ref
        # Smoothed reference (#9): Leisen-Reimer at an odd step count near the requested one. Shown
        # beside the CRR
        # premium so a reader can see whether the two trees agree on its sign and size.
        smoothed = leisen_reimer_price(
            req.spot, req.strike, req.t, req.rate, vol_tree, ot, ex, q, req.steps
        )
        smoothed_premium = smoothed - bsm_ref
        expl.append(
            _note(
                "Smoothed tree check",
                f"Leisen-Reimer at about {req.steps} steps gives {smoothed:.4f}, "
                "an early exercise premium of "
                f"{smoothed_premium:+.4f} against BSM. CRR gives {premium:+.4f}. "
                "Large disagreement means the premium "
                "is tree noise.",
            )
        )
        if abs(premium) <= 2 * tree_error:
            expl.append(
                _note(
                    "Premium within tree error",
                    f"The CRR tree at {req.steps} steps is {tree_error:.4f} from a "
                    f"Leisen-Reimer reference at "
                    f"{REFERENCE_TREE_STEPS} steps. The premium of {premium:+.4f} is not clearly "
                    "larger than that, "
                    "so treat it as noise. This is a guide, not a bound.",
                    "warn",
                )
            )
        else:
            expl.append(
                _note(
                    "Tree error",
                    f"The CRR tree at {req.steps} steps is {tree_error:.4f} from a "
                    "Leisen-Reimer reference at "
                    f"{REFERENCE_TREE_STEPS} steps. The premium is well above that.",
                )
            )
    else:
        expl.append(
            _note("European exercise", "Priced with Black-Scholes-Merton. Exercise only at expiry.")
        )
    expl.append(_q_note(q, q_source))
    if intrinsic > 0 and time_value < 1e-6:
        expl.append(
            _note(
                "No time value",
                "Price sits at intrinsic. Happens near expiry, or when vol is so low it barely "
                "matters.",
                "warn",
            )
        )
    if req.t < 14 / 365:
        expl.append(
            _note(
                "Short dated",
                "Under two weeks. Greeks change fast and small input errors move price a lot.",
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
                    "Model says the option is worth more than the quote. "
                    "Either the market is cheap, "
                    "or your vol input is too high.",
                )
            )
        elif sig.price_gap < -1e-9:
            expl.append(
                _note(
                    "Model below market",
                    "Quote is above model value. Either the market is rich, or your vol input is "
                    "too low.",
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
            f"At this vol the risk-neutral model gives a one-standard-deviation move of about "
            f"+/-{one_sd:.2f} "
            f"({one_sd / req.spot * 100:.1f}%) by expiry. It is risk-neutral: the model-implied "
            "lognormal distribution under this vol, with drift and skew ignored. It is not a "
            "forecast of outcome frequencies, and it is not a real-world probability that the "
            "price lands in that band.",
        )
    )

    return {
        "expected_move": {"dollars": one_sd, "pct": one_sd / req.spot * 100},
        "price": value,
        "intrinsic": intrinsic,
        "time_value": time_value,
        "dividend_yield": q,
        "dividend_source": q_source,
        "q_assumed_zero": req.q is None,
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
        "tree_steps": req.steps if ex is ExerciseStyle.AMERICAN else None,
        "leisen_reimer_price": smoothed if ex is ExerciseStyle.AMERICAN else None,
        "tree_error_estimate": tree_error,
        "tree_vol_used": vol_tree if ex is ExerciseStyle.AMERICAN else None,
        "tree_vol_floored": tree.floored if ex is ExerciseStyle.AMERICAN else None,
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
    q: float | None = Field(
        None, description="continuous dividend yield as a decimal; omitted means 0 and is said so"
    )
    option_type: Literal["call", "put"]


@app.post("/api/iv")
def implied_vol(req: IVRequest):
    ot = OptionType(req.option_type)
    q, q_source = _resolve_q(req.q)
    intrinsic = _intrinsic(req.spot, req.strike, ot)
    try:
        iv = solve_implied_vol(
            req.market_price,
            lambda v: bsm_price(req.spot, req.strike, req.t, req.rate, v, ot, q),
        )
    except ValueError as exc:
        return {
            "iv": None,
            "explanations": [
                _note(
                    "No implied vol",
                    f"No vol fits price {req.market_price:.4f} (intrinsic {intrinsic:.4f}). "
                    f"Solver said: {exc}.",
                    "warn",
                ),
                _note(
                    "Common causes",
                    "Price below intrinsic, a stale quote, a crossed bid-ask, "
                    "or a deep in-the-money "
                    "option "
                    "where vol barely changes the price.",
                ),
                _q_note(q, q_source),
            ],
            "dividend_yield": q,
            "dividend_source": q_source,
            "q_assumed_zero": req.q is None,
        }
    return {
        "iv": iv,
        "dividend_yield": q,
        "dividend_source": q_source,
        "q_assumed_zero": req.q is None,
        "explanations": [
            _note(
                "Implied vol", f"The vol that makes BSM price equal your price: {iv * 100:.2f}%."
            ),
            _note("Model assumption", "Solved with European BSM. American IV can differ a little."),
            _q_note(q, q_source),
        ],
    }


# ---------------- volatility surface ----------------


def _build_surface_points(
    ticker: str, n_expiries: int, rate: float | None, q: float | None
) -> dict:
    import yfinance as yf

    today = date.today()
    tk = yf.Ticker(ticker)
    spot = float(tk.fast_info.last_price)
    q_assumed_zero = False
    if q is not None:
        q_used, q_source = q, "as supplied with the request"
    else:
        q_used, q_source, q_assumed_zero = 0.0, "assumed 0: no dividend yield was supplied", True
        try:
            divs = [(idx.date(), float(v)) for idx, v in tk.dividends.items()]
            derived = trailing_dividend_yield(divs, spot, today)
            if derived is not None:
                q_used = derived
                q_source = "trailing 12-month cash dividends / spot (yfinance dividend history)"
                q_assumed_zero = False
        except Exception:
            pass
    q = q_used
    r_rate = rate
    if r_rate is None:
        try:
            irx = yf.Ticker("^IRX").history(period="5d", interval="1d")
            r_rate = rate_from_irx_percent(float(irx["Close"].dropna().iloc[-1])) or 0.04
        except Exception:
            r_rate = 0.04

    future = [d for d in sorted(tk.options or ()) if date.fromisoformat(d) > today][:n_expiries]
    points, slices = [], []
    for exp in future:
        dte = (date.fromisoformat(exp) - today).days
        t = dte / 365.0
        chain = tk.option_chain(exp)
        used = 0
        dropped: dict[str, int] = {}
        band_lo, band_hi = SURFACE_MONEYNESS_BAND[0] * spot, SURFACE_MONEYNESS_BAND[1] * spot
        for typ, df in (("call", chain.calls), ("put", chain.puts)):
            ot = OptionType(typ)
            for _, x in df.iterrows():
                k = float(x["strike"])
                if not (
                    (ot is OptionType.CALL and k >= spot) or (ot is OptionType.PUT and k < spot)
                ):
                    continue
                if not (band_lo <= k <= band_hi):
                    dropped["outside moneyness band"] = dropped.get("outside moneyness band", 0) + 1
                    continue
                mid, reason = checked_mid(x.get("bid"), x.get("ask"), spot, k, ot)
                if mid is None:
                    dropped[reason] = dropped.get(reason, 0) + 1
                    continue
                if mid < SURFACE_MIN_MID:
                    dropped["mid below minimum"] = dropped.get("mid below minimum", 0) + 1
                    continue
                try:
                    iv = solve_implied_vol(
                        mid, lambda v, k=k, t=t, ot=ot: bsm_price(spot, k, t, r_rate, v, ot, q)
                    )
                except ValueError:
                    dropped["no identified vol"] = dropped.get("no identified vol", 0) + 1
                    continue
                if not (SURFACE_IV_RANGE[0] <= iv <= SURFACE_IV_RANGE[1]):
                    dropped["vol outside range"] = dropped.get("vol outside range", 0) + 1
                    continue
                points.append((k, dte, iv))
                used += 1
        failed = sum(n for reason, n in dropped.items() if reason != "outside moneyness band")
        slices.append(
            {"expiry": exp, "dte": dte, "points": used, "skipped": failed, "dropped": dropped}
        )
    return {
        "spot": spot,
        "rate": r_rate,
        "q": q_used,
        "q_source": q_source,
        "q_assumed_zero": q_assumed_zero,
        "points": points,
        "slices": slices,
    }


@app.get("/api/surface/{ticker}")
def surface(
    ticker: str,
    n_expiries: int = Query(12, ge=2, le=12),
    rate: float | None = None,
    q: float | None = None,
):
    ticker = _clean_ticker(ticker)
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
    # One smoothing spline per expiry, fitted in moneyness (strike / spot) through its real
    # quotes. The smoothing (lam) keeps wings from chasing single noisy quotes, so the surface
    # has fine detail without spikes. Outside a slice's quotes the value is None, never extrapolated.
    spot = data["spot"]
    gm = np.linspace(SURFACE_MONEYNESS_BAND[0], SURFACE_MONEYNESS_BAND[1], 80)
    gx = gm * spot
    gy = np.array(sorted({float(d) for d in ys}))
    z_list = []
    for dte in gy:
        mask = ys == dte
        mu = xs[mask] / spot
        vol = zs[mask]
        uniq, inv = np.unique(mu, return_inverse=True)
        # make_smoothing_spline needs at least 5 distinct strikes in a slice.
        if len(uniq) < 5:
            z_list.append([None] * len(gm))
            continue
        avg = np.bincount(inv, weights=vol) / np.bincount(inv)
        fit = make_smoothing_spline(uniq, avg, lam=SURFACE_SMOOTHING)
        row = np.where((gm >= uniq[0]) & (gm <= uniq[-1]), fit(gm), np.nan)
        z_list.append([None if math.isnan(v) else float(v) for v in row])

    thin = [s["expiry"] for s in data["slices"] if s["points"] < 3]
    skipped_total = sum(s["skipped"] for s in data["slices"])
    expl = [
        _q_note(data["q"], data["q_source"]),
        _note(
            "What this is",
            "Implied vol by strike (x) and days to expiry (y). "
            "Built from out-of-the-money mid prices, "
            "since those are usually the most reliable quotes.",
        ),
        _note(
            "Smile or skew",
            "Vol that changes with strike is the smile or skew. "
            "Index and single-stock puts often trade "
            "higher vol than calls. A flat surface means one vol fits everything.",
        ),
        _note(
            "Term structure",
            "Vol that changes with days to expiry is the term structure. "
            "Near-dated vol above far-dated vol "
            "often means a near-term event is priced in.",
        ),
        _note(
            "Blank regions",
            "Each expiry is a smoothed curve through its quotes. Blank areas have no usable quote, "
            "so nothing is filled in there.",
        ),
    ]
    if skipped_total:
        reasons: dict[str, int] = {}
        for s in data["slices"]:
            for reason, n in s.get("dropped", {}).items():
                reasons[reason] = reasons.get(reason, 0) + n
        detail = "; ".join(
            f"{n} {reason}" for reason, n in sorted(reasons.items(), key=lambda kv: -kv[1])
        )
        expl.append(
            _note(
                "Quotes thrown out",
                f"{skipped_total} quotes are left out, not filled in: {detail}. "
                "Only two-sided, uncrossed quotes "
                f"within {SURFACE_MONEYNESS_BAND[0]:g} to "
                f"{SURFACE_MONEYNESS_BAND[1]:g} times spot, "
                "with a vol "
                f"between {SURFACE_IV_RANGE[0]:.0%} and {SURFACE_IV_RANGE[1]:.0%}, are shown.",
                "warn",
            )
        )
    if thin:
        expl.append(
            _note(
                "Thin expiries",
                f"Fewer than 3 usable quotes for {', '.join(thin)}. Those slices are weak.",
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
                    "The market expects a bigger move soon, "
                    "often around an event such as earnings. "
                    "This shape is called backwardation.",
                )
            )
        elif far["atm_iv_pct"] > near["atm_iv_pct"] + 2:
            read.append(
                _note(
                    "Term structure: rising with time",
                    f"Vol is {near['atm_iv_pct']}% near term and {far['atm_iv_pct']}% further out. "
                    "Calm now, more uncertainty later. This shape is called contango.",
                )
            )
        else:
            read.append(
                _note(
                    "Term structure: flat",
                    "Vol is about the same across expiries. "
                    "No single event dominates the market's view.",
                )
            )
        sk = near["skew_pts"]
        if sk > 2:
            read.append(
                _note(
                    "Skew: puts richer than calls",
                    f"Downside strikes trade {sk} vol points above upside strikes. "
                    "Investors pay extra for "
                    "protection against a fall. This is normal for stocks and indexes.",
                )
            )
        elif sk < -2:
            read.append(
                _note(
                    "Skew: calls richer than puts",
                    f"Upside strikes trade {-sk} vol points above downside strikes. Unusual. "
                    "Could reflect "
                    "demand for upside bets or takeover talk.",
                )
            )
        else:
            read.append(
                _note(
                    "Skew: balanced",
                    "Puts and calls at matching distances from spot trade at similar vol. "
                    "No strong fear or greed tilt.",
                )
            )
        read.append(
            _note(
                "Expected move",
                f"For {near['expiry']} the risk-neutral model implies about "
                f"+/-{near['expected_move_pct']}% by "
                "expiry (one standard deviation of the model-implied distribution). "
                "This is model-implied, "
                "not a probability of outcomes.",
            )
        )
    read.append(
        _note(
            "What this means for the stock",
            "Vol shows how big a move the market expects, not which way the stock will go. "
            "A high surface means "
            "wide swings are priced in. It does not say the stock will rise or fall.",
            "warn",
        )
    )

    return {
        "ticker": ticker,
        "spot": data["spot"],
        "rate": data["rate"],
        "dividend_yield": data["q"],
        "dividend_source": data["q_source"],
        "q_assumed_zero": data["q_assumed_zero"],
        "per_expiry": per_expiry,
        "read": read,
        "x_strikes": [float(v) for v in gx],
        "y_dte": [float(v) for v in gy],
        "z_iv": z_list,
        "points": [{"strike": p[0], "dte": p[1], "iv": p[2]} for p in pts],
        "slices": data["slices"],
        "explanations": expl,
    }


def _implied_curve(result, fd) -> list[list[float]]:
    """Density points for the chart, trimmed to the 0.3% to 99.7% range and thinned to ~200."""
    if fd is not None:
        k = np.array(fd.strikes)
        d = np.array(fd.density)
    else:
        k = np.array([p[0] for p in result.density])
        d = np.clip(np.array([p[1] for p in result.density]), 0.0, None)
        d = d / max(float(np.trapezoid(d, k)), 1e-12)
    cdf = np.concatenate(([0.0], np.cumsum((d[1:] + d[:-1]) / 2 * np.diff(k))))
    cdf = cdf / cdf[-1]
    lo, hi = np.searchsorted(cdf, 0.003), min(np.searchsorted(cdf, 0.997), len(k) - 1)
    idx = np.unique(np.linspace(lo, hi, 200).astype(int))
    return [[float(k[i]), float(d[i])] for i in idx]


def _build_implied(ticker: str, expiry: date | None) -> dict:
    from datetime import datetime

    from options_platform.analytics.implied_price import implied_price
    from options_platform.analytics.smile import SmileConfig, analyse, build_chain
    from options_platform.analytics.smile_density import fitted_density

    snap = YFinanceAdapter().fetch(ticker, expiry)
    if snap.spot is None or snap.expiry is None or not snap.rows:
        raise HTTPException(422, "No option chain came back for this ticker and expiry.")
    by_strike: dict[float, dict] = {}
    for r in snap.rows:
        side = "call" if r.option_type is OptionType.CALL else "put"
        row = by_strike.setdefault(r.strike, {"strike": r.strike})
        row[f"{side}_bid"], row[f"{side}_ask"] = r.bid, r.ask
    notes = []
    rate = snap.risk_free_rate
    if rate is None:
        rate = 0.04
        notes.append(_note("Rate assumed", "Could not read ^IRX; used 4.00%.", "warn"))
    q = snap.dividend_yield or 0.0
    q_source = snap.dividend_source or "assumed 0: no dividend yield was sourced"
    notes.append(_q_note(q, q_source))
    try:
        chain = build_chain(
            list(by_strike.values()),
            quote_date=datetime.now().isoformat(timespec="seconds"),
            expiry=snap.expiry.isoformat(),
            spot=snap.spot,
            risk_free_rate=rate,
            dividend_yield=q,
        )
        result = analyse(chain, SmileConfig())
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    usable = sum(1 for r in result.rows if r.usable)
    ip = implied_price(result)
    if ip is None:
        raise HTTPException(
            422,
            f"Only {usable} strikes passed the quote checks, too few to read a price "
            "distribution. Try a more liquid expiry.",
        )
    fd = fitted_density(result)
    for text in ip.notes:
        notes.append(_note("Check this", text, "warn"))
    notes.append(
        _note(
            "What this is",
            "The share price at expiry that today's option prices imply. It is risk-neutral: it "
            "includes the premium people pay for protection, so read it as what the market is "
            "pricing, not as a forecast.",
        )
    )
    notes.append(
        _note(
            "How to read it",
            "Half the probability sits below the median and half above. The 25th to 75th range "
            "is the middle half of outcomes; the 5th to 95th is the wide range. The peak is the "
            "single most likely level. A mean above the median means the market leaves more room "
            "to the upside than the downside.",
        )
    )
    return {
        "ticker": ticker,
        "expiry": snap.expiry.isoformat(),
        "days": (snap.expiry - date.today()).days,
        "spot": ip.spot,
        "forward": ip.forward,
        "mean": ip.mean,
        "median": ip.median,
        "mode": ip.mode,
        "percentiles": {str(k): v for k, v in ip.percentiles.items()},
        "prob_above_spot": ip.prob_above_spot,
        "prob_below_spot": ip.prob_below_spot,
        "method": ip.method,
        "mass_in_quoted": ip.coverage,
        "quoted_range": [fd.quoted_low, fd.quoted_high] if fd else None,
        "usable_strikes": usable,
        "atm_vol": result.summary.atm_vol,
        "curve": _implied_curve(result, fd),
        "explanations": notes,
    }


# ---------------- diagnostic: surface datapoints ----------------
# Same build and cache as /api/surface, returned as raw data so it can be saved and fed back to a
# model. JSON carries everything; CSV is a flat table with kind = quote (raw) or fit (grid).


@app.get("/api/surface/{ticker}/datapoints")
def surface_datapoints(
    ticker: str,
    n_expiries: int = Query(12, ge=2, le=12),
    rate: float | None = None,
    q: float | None = None,
    format: Literal["json", "csv"] = "json",
):
    ticker = _clean_ticker(ticker)
    fit = surface(ticker, n_expiries, rate, q)
    if isinstance(fit, JSONResponse):
        fit = json.loads(fit.body)
    data = _cached(
        f"surface:{ticker}:{n_expiries}:{rate}:{q}",
        lambda: _build_surface_points(ticker, n_expiries, rate, q),
    )
    spot = data["spot"]
    expiry_of = {int(s["dte"]): s["expiry"] for s in data["slices"]}
    quotes = [
        {
            "expiry": expiry_of.get(int(dte)),
            "dte": int(dte),
            "strike": round(float(k), 4),
            "moneyness": round(float(k) / spot, 4),
            "iv_pct": round(float(iv) * 100, 3),
        }
        for k, dte, iv in data["points"]
    ]
    fit_iv = [[None if v is None else round(v * 100, 3) for v in row] for row in fit["z_iv"]]
    fit_grid = {
        "strike": [round(v, 4) for v in fit["x_strikes"]],
        "moneyness": [round(v / spot, 4) for v in fit["x_strikes"]],
        "dte": [int(v) for v in fit["y_dte"]],
        "iv_pct": fit_iv,
    }
    if format == "csv":
        lines = ["kind,ticker,expiry,dte,strike,moneyness,iv_pct"]
        lines += [
            f"quote,{ticker},{pt['expiry'] or ''},{pt['dte']},{pt['strike']},{pt['moneyness']},{pt['iv_pct']}"
            for pt in quotes
        ]
        for dte, row in zip(fit_grid["dte"], fit_iv):
            for k, m, v in zip(fit_grid["strike"], fit_grid["moneyness"], row):
                if v is not None:
                    lines.append(f"fit,{ticker},{expiry_of.get(dte, '')},{dte},{k},{m},{v}")
        return PlainTextResponse(
            "\n".join(lines) + "\n",
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{ticker}_surface.csv"'},
        )
    return JSONResponse(
        {
            "ticker": ticker,
            "spot": spot,
            "rate": data["rate"],
            "q": data["q"],
            "q_source": data["q_source"],
            "n_expiries_requested": n_expiries,
            "moneyness_band": list(SURFACE_MONEYNESS_BAND),
            "iv_range_pct": [SURFACE_IV_RANGE[0] * 100, SURFACE_IV_RANGE[1] * 100],
            "slices": [
                {"expiry": s["expiry"], "dte": s["dte"], "quotes_used": s["points"], "dropped": s["dropped"]}
                for s in data["slices"]
            ],
            "quotes": quotes,
            "fit_grid": fit_grid,
        }
    )


@app.get("/diag/surface")
def diag_surface_page():
    return _page("diag_surface.html")


@app.get("/api/implied/{ticker}")
def implied(ticker: str, expiry: date | None = None):
    """What the option prices imply for the share price at expiry (risk-neutral)."""
    ticker = _clean_ticker(ticker)
    return _cached(f"implied:{ticker}:{expiry}", lambda: _build_implied(ticker, expiry))


# ---------------- frontend ----------------


@app.get("/")
def index():
    return _page("index.html")


@app.get("/api/health")
def health():
    return JSONResponse({"status": "ok", "time": time.time()})


@app.get("/combined")
def combined_page():
    return RedirectResponse("/", status_code=307)  # combined view now lives on the one page


# The combined view takes about 30 s cold (issue #17). It runs on a small worker pool, not in the
# request thread. A request that finds its job still running gets 202 and polls again; a finished
# job is returned and cached.
COMBINED_WORKERS = 2
COMBINED_MAX_PENDING = 8
# A request waits at most this long for its job. Anything slower is answered with 202 and the job
# keeps running;
# the page polls the same URL. Cached and fast results come back in the normal 200 shape.
COMBINED_WAIT_SECONDS = 2.0
_combined_pool = ThreadPoolExecutor(max_workers=COMBINED_WORKERS, thread_name_prefix="combined")
_combined_jobs: dict[str, Future] = {}
_jobs_lock = threading.Lock()


def _prune_done_jobs() -> None:
    for job_key in [k for k, f in _combined_jobs.items() if f.done()]:
        del _combined_jobs[job_key]


@app.get("/api/combined/{ticker}")
def combined(
    ticker: str,
    expiry: date | None = None,
    draws: int = Query(3000, ge=500, le=20000),
    wacc_build: bool = True,
    per_year: bool = True,
    years: int = Query(5, ge=1, le=10),
    directions: Annotated[int | None, Query(ge=20, le=300)] = None,
):
    from options_platform.combined import DEFAULT_DIRECTIONS, combined_payload

    ticker = _clean_ticker(ticker)
    directions = DEFAULT_DIRECTIONS if directions is None else directions
    key = f"combined|{ticker}|{expiry}|{draws}|{wacc_build}|{per_year}|{years}|{directions}"

    def compute():
        payload = combined_payload(
            ticker,
            expiry,
            draws=draws,
            wacc_build=wacc_build,
            per_year=per_year,
            years=years,
            directions=directions,
        )
        _cache_store(key, payload)
        return payload

    with _jobs_lock:
        hit = _cache_lookup(key)
        if hit is not None:
            _combined_jobs.pop(key, None)
            return JSONResponse(hit)
        job = _combined_jobs.get(key)
        if job is None:
            _prune_done_jobs()
            if len(_combined_jobs) >= COMBINED_MAX_PENDING:
                raise HTTPException(
                    429, "Too many combined views are being computed. Try again in a minute."
                )
            job = _combined_pool.submit(compute)
            _combined_jobs[key] = job
    try:
        job.result(timeout=COMBINED_WAIT_SECONDS)  # re-raises the job's error if it failed in time
    except FutureTimeout:
        return JSONResponse(
            status_code=202,
            content={
                "status": "running",
                "detail": "Computing the combined view. Poll this URL again.",
                "key": key,
            },
        )
    with _jobs_lock:
        _combined_jobs.pop(key, None)
    return JSONResponse(job.result())  # re-raises the job's error: ValueError becomes HTTP 400


@app.exception_handler(ValueError)
async def _value_error_handler(request, exc):
    return JSONResponse(status_code=400, content={"detail": str(exc)})
