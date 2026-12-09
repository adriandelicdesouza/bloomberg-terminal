"""
Bloomberg-style Financial Terminal — Backend
FastAPI + SQLite + yfinance + FRED + RSS
"""

import asyncio
import functools
import json
import logging
import math
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from platform_data.result import Err

# SEC asks for a contact in the User-Agent ("Name you@example.com"); www.sec.gov answers
# 403
# without one, and the geometry package refuses to call SEC without an "@". It comes
# from
# SEC_USER_AGENT (standard name, DG-10), or the legacy ND_SEC_USER_AGENT, or the
# git-ignored file
# data/sec_user_agent. No personal default lives in source.
SEC_UA_FILE = Path(__file__).resolve().parent.parent / "data" / "sec_user_agent"


def _sec_user_agent() -> str:
    ua = (
        os.environ.get("SEC_USER_AGENT") or os.environ.get("ND_SEC_USER_AGENT") or ""
    ).strip()
    if not ua:
        try:
            ua = SEC_UA_FILE.read_text().strip()
        except OSError:
            ua = ""
    return ua or "bloomberg-terminal research-client"


SEC_USER_AGENT = _sec_user_agent()
SEC_CONTACT_CONFIGURED = "@" in SEC_USER_AGENT
SEC_HEADERS = {
    "User-Agent": SEC_USER_AGENT,
    "Accept-Encoding": "identity",
}

# ── Config ────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent
DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"
DB_PATH = DATA_DIR / "terminal.db"
ALERT_LOG = LOG_DIR / "alerts.log"

DATA_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("terminal")

app = FastAPI(title="Bloomberg Terminal", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://terminal.delicsouza.com", "http://localhost:8080"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
    max_age=3600,
)

# Content-Security-Policy for HTML pages. The UI relies on inline scripts and
# onclick handlers, so 'unsafe-inline' stays for now; the policy still blocks
# scripts from other hosts, plugins, <base> hijacking and framing.
CSP = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' data: https://fonts.gstatic.com",
        "img-src 'self' data: blob:",
        "connect-src 'self' ws: wss:",
        "worker-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "frame-ancestors 'self'",
    ]
)


AUTH_MESSAGES = {
    "no_token": "Changes from outside the local network need the terminal write token.",
    "bad_token": "The terminal write token is wrong.",
    "no_token_configured": "Changes from outside the local network are disabled: "
    "no write token is set on the server "
    "(TERMINAL_API_TOKEN or data/api_token). Use the terminal from the LAN or "
    "Tailscale.",
}


@app.middleware("http")
async def require_write_auth(request: Request, call_next):
    """State-changing /api routes need the write token unless they come straight from
    the LAN (#25)."""
    ok, reason = write_auth.check(
        request.method,
        request.url.path,
        request.client.host if request.client else None,
        request.headers,
    )
    if not ok:
        log.warning(f"write refused ({reason}): {request.method} {request.url.path}")
        return JSONResponse(
            status_code=401,
            content={
                "detail": {
                    "code": "auth_required",
                    "reason": reason,
                    "message": AUTH_MESSAGES[reason],
                }
            },
        )
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


# ── Valuation engine (assumptions, densities, polytope, options) ─────────────
os.environ.setdefault("ND_SEC_USER_AGENT", SEC_USER_AGENT)
try:  # imported as a package in tests, run as a script in production
    from app.api import auth as write_auth  # noqa: E402  (#112 moved auth)

    from . import (
        dcf_adapter,  # noqa: E402
        dividends,  # noqa: E402
        fundamentals,  # noqa: E402
    )
    from . import valuation_defaults as vd  # noqa: E402
    from .symbols import normalize_symbol  # noqa: E402
except ImportError:
    # run as a script: the repo root must be importable for app.api
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import dcf_adapter  # noqa: E402
    import dividends  # noqa: E402
    import fundamentals  # noqa: E402
    import valuation_defaults as vd  # noqa: E402
    from symbols import normalize_symbol  # noqa: E402

    from app.api import auth as write_auth  # noqa: E402
try:
    from .engine_api import router as engine_router  # noqa: E402
except ImportError:
    from engine_api import router as engine_router  # noqa: E402
app.include_router(engine_router)
try:
    from .options_api import router as options_router
    from .options_api import value_error_handler as _opt_ve
except ImportError:
    from options_api import router as options_router
    from options_api import value_error_handler as _opt_ve
app.include_router(options_router)
try:
    from .portfolio_api import router as pf_router
except ImportError:
    from portfolio_api import router as pf_router
app.include_router(pf_router)
try:
    from .pf_spec_api import router as pf_spec_router
except ImportError:
    from pf_spec_api import router as pf_spec_router
app.include_router(pf_spec_router)
try:
    from .pf_spec_api import trades_router, wl_router
except ImportError:
    from pf_spec_api import trades_router, wl_router
app.include_router(trades_router)
app.include_router(wl_router)
try:
    from .signals_api import router as sig_router
except ImportError:
    from signals_api import router as sig_router
app.include_router(sig_router)
app.add_exception_handler(ValueError, _opt_ve)


# ── Exception Handlers ────────────────────────────────────────────────────────
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    import traceback
    import uuid

    request_id = uuid.uuid4().hex[:12]
    log.error(
        f"Global exception [{request_id}] {request.method} "
        f"{request.url.path}: {exc}\n{traceback.format_exc()}"
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "detail": "Internal server error. Check logs for details.",
            "request_id": request_id,
            "status": 500,
        },
    )


# ── Database ──────────────────────────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS portfolio (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            shares REAL NOT NULL,
            avg_cost REAL NOT NULL,
            created_at TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            condition TEXT NOT NULL,
            threshold REAL NOT NULL,
            active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS price_cache (
            ticker TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS macro_cache (
            key TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at REAL NOT NULL
        );
    """)
    conn.commit()
    conn.close()


init_db()

# ── Cache helpers ─────────────────────────────────────────────────────────────
CACHE_TTL = {
    "price": 60,  # 1 min
    "macro": 3600,  # 1 hour
    "news": 600,  # 5 min
    "history": 300,
}


def cache_get(table: str, key: str, ttl: int):
    conn = get_db()
    row = conn.execute(
        f"SELECT data, updated_at FROM {table} WHERE "
        f"{'ticker' if table == 'price_cache' else 'key'} = ?",
        (key,),
    ).fetchone()
    conn.close()
    if row and (time.time() - row["updated_at"]) < ttl:
        return json.loads(row["data"])
    return None


def cache_set(table: str, key: str, data):
    conn = get_db()
    key_col = "ticker" if table == "price_cache" else "key"
    conn.execute(
        f"INSERT OR REPLACE INTO {table} ({key_col}, data, updated_at) "
        "VALUES (?, ?, ?)",
        (key, json.dumps(data), time.time()),
    )
    conn.commit()
    conn.close()


# ── Market Data (yfinance) ────────────────────────────────────────────────────
def fetch_quote(ticker: str) -> dict:
    cached = cache_get("price_cache", ticker, CACHE_TTL["price"])
    if cached:
        return cached

    try:
        import yfinance as yf

        t = yf.Ticker(ticker, session=None)  # Use default session with timeouts
        info = t.fast_info
        hist = t.history(period="2d", interval="1d", timeout=10)

        prev_close = float(hist["Close"].iloc[-2]) if len(hist) >= 2 else None
        price = float(info.last_price) if hasattr(info, "last_price") else None

        if price is None and len(hist) > 0:
            price = float(hist["Close"].iloc[-1])

        change_pct = (
            ((price - prev_close) / prev_close * 100) if price and prev_close else None
        )

        result = {
            "ticker": ticker,
            "price": round(price, 2) if price else None,
            "change_pct": round(change_pct, 2) if change_pct is not None else None,
            "prev_close": round(prev_close, 2) if prev_close else None,
            "market_cap": getattr(info, "market_cap", None),
            "volume": getattr(info, "three_month_average_volume", None),
        }
        cache_set("price_cache", ticker, result)
        return result
    except Exception as e:
        log.error(f"Quote fetch failed for {ticker}: {e}")
        raise HTTPException(
            status_code=503, detail=f"Could not fetch {ticker}: {e}"
        ) from e


def fetch_history(ticker: str, period: str = "1mo") -> list:
    cache_key = f"{ticker}_{period}"
    cached = cache_get("price_cache", cache_key, CACHE_TTL["history"])
    if cached:
        return cached

    try:
        import yfinance as yf

        hist = yf.Ticker(ticker).history(period=period, interval="1d", timeout=10)
        result = [
            {"date": str(idx.date()), "close": round(float(row["Close"]), 2)}
            for idx, row in hist.iterrows()
        ]
    except Exception as e:
        log.error(f"History fetch failed for {ticker}: {e}")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "provider_error",
                "message": f"Price history for {ticker} is unavailable right now.",
            },
        ) from e
    if not result:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "no_history",
                "message": f"No price history found for {ticker}.",
            },
        )
    cache_set("price_cache", cache_key, result)
    return result


def fetch_stock_detail(ticker: str) -> dict:
    """Quote plus optional company metadata (#9).

    `Ticker.info` (metadata, P/E, description) fails often upstream; when it does, the
    price
    comes from fast_info / recent history and the metadata fields are null. Only a
    ticker with
    no price from any source is an error (404).
    """
    cache_key = f"detail_{ticker}"
    cached = cache_get("price_cache", cache_key, CACHE_TTL["history"])
    if cached:
        return cached

    import yfinance as yf

    t = yf.Ticker(ticker)
    info: dict = {}
    warnings = []
    try:
        info = t.info or {}
    except Exception as e:  # optional metadata: keep going with the quote
        log.warning(f"Ticker.info failed for {ticker}: {type(e).__name__}: {e}")
        warnings.append(
            "Company details are unavailable from the data provider right now."
        )

    price = info.get("currentPrice") or info.get("regularMarketPrice")
    prev = info.get("previousClose") or info.get("regularMarketPreviousClose")
    currency = info.get("currency")
    if price is None or prev is None or currency is None:
        try:
            q = fetch_quote(ticker)
            price = price if price is not None else q.get("price")
            prev = prev if prev is not None else q.get("prev_close")
        except HTTPException as e:
            log.warning(f"Quote fallback failed for {ticker}: {e.detail}")
        if currency is None:
            try:
                currency = t.fast_info["currency"]
            except Exception:
                currency = None
    if price is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "unknown_ticker",
                "message": f"No market data found for {ticker}.",
            },
        )

    change_pct = (
        round((price - prev) / prev * 100, 2) if price is not None and prev else None
    )
    result = {
        "ticker": ticker,
        "name": info.get("longName") or info.get("shortName") or ticker,
        "price": price,
        "prev_close": prev,
        "change_pct": change_pct,
        "currency": currency,
        "pe_ratio": info.get("trailingPE"),
        "market_cap": info.get("marketCap"),
        "volume": info.get("volume"),
        "avg_volume": info.get("averageVolume"),
        "52w_high": info.get("fiftyTwoWeekHigh"),
        "52w_low": info.get("fiftyTwoWeekLow"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "description": (info.get("longBusinessSummary") or "")[:400] or None,
        "dividend_yield": dividend_yield_from_info(info, price),
        "partial": bool(warnings),
        "warnings": warnings,
    }
    if (
        not warnings
    ):  # partial answers are not cached, so the next lookup retries the metadata
        cache_set("price_cache", cache_key, result)
    return result


def dividend_yield_from_info(info: dict, price: float | None) -> dict | None:
    """Trailing dividend yield from Yahoo info (#29); see dividends.py."""
    return dividends.from_info(info, price)


# ── Macro Data (FRED) ─────────────────────────────────────────────────────────
FRED_SERIES = {
    "fed_rate": "FEDFUNDS",
    "cpi_us": "CPIAUCSL",
    "unemployment_us": "UNRATE",
    "gdp_us": "A191RL1Q225SBEA",
}

EXTRA_FRED_SERIES = {
    "us2y": "DGS2",  # 2-year Treasury yield
    "spread_10y2y": "T10Y2Y",  # 10y-2y curve slope
    "cpi": "CPIAUCSL",  # CPI, all urban consumers
    "core_pce": "PCEPILFE",  # core PCE price index
    "breakeven_10y": "T10YIE",  # 10-year breakeven inflation
    "unemployment": "UNRATE",
    "payrolls": "PAYEMS",  # nonfarm payrolls, thousands
    "init_claims": "ICSA",  # initial jobless claims, weekly
    "indpro": "INDPRO",  # industrial production index
    "sentiment": "UMCSENT",  # U. Michigan consumer sentiment
    "vix": "VIXCLS",
    "hy_spread": "BAMLH0A0HYM2",  # high-yield option-adjusted spread
    "dollar": "DTWEXBGS",  # broad trade-weighted dollar index
    "wti": "DCOILWTICO",
    "m2": "M2SL",
    "retail_sales": "RSXFS",
}


MACRO_FETCH_WORKERS = 6


def fetch_fred_series(series_id: str, limit: int = 24) -> list:
    import urllib.error
    import urllib.request

    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"

    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                lines = r.read().decode().strip().split("\n")[1:]
            data = []
            for line in lines[-limit:]:
                parts = line.split(",")
                if len(parts) == 2 and parts[1].strip() not in ("", "."):
                    data.append(
                        {"date": parts[0].strip(), "value": float(parts[1].strip())}
                    )
            return data
        except (urllib.error.URLError, urllib.error.HTTPError, Exception) as e:
            if attempt < 2:
                log.warning(
                    f"FRED fetch attempt {attempt + 1} failed for {series_id}: "
                    f"{e}, retrying..."
                )
                time.sleep(2**attempt)
            else:
                log.error(f"FRED fetch failed for {series_id} after 3 attempts: {e}")
                return []


MACRO_HISTORY_START = date(1900, 1, 1)


@functools.lru_cache(maxsize=1)
def _econ_source():
    """The economics layer (issue #77), shared so the per-provider rate limiters hold.
    FRED key from env or secrets dir, else keyless CSV."""
    from platform_data.adapters.boc_valet import BocValetProvider
    from platform_data.adapters.fred import FredProvider, load_api_key
    from platform_data.economics import EconSeries, SeedRegistry

    return EconSeries(
        SeedRegistry(),
        {"FRED": FredProvider(api_key=load_api_key()), "BOC": BocValetProvider()},
    )


def _macro_rows(series_id: str, limit: int = 24) -> list:
    """Last ``limit`` non-missing observations for a registered series, as the
    ``{"date", "value"}`` dicts this route has always returned."""
    result = _econ_source().observations(series_id, MACRO_HISTORY_START, date.today())
    if isinstance(result, Err):
        log.error(f"macro series {series_id} failed: {result.error.message}")
        return []
    rows = [o for o in result.value if o.value is not None]
    return [
        {"date": o.as_of.isoformat(), "value": float(o.value)} for o in rows[-limit:]
    ]


def fetch_boc_rate() -> dict:
    cached = cache_get("macro_cache", "boc_rate", CACHE_TTL["macro"])
    if cached:
        return cached
    result = _econ_source().observations(
        "BOC:V39079", MACRO_HISTORY_START, date.today()
    )
    if isinstance(result, Err) or not result.value or result.value[-1].value is None:
        log.error("BoC rate fetch failed")
        return {}
    last = result.value[-1]
    out = {"date": last.as_of.isoformat(), "value": float(last.value)}
    cache_set("macro_cache", "boc_rate", out)
    return out


def get_macro_data() -> dict:
    cached = cache_get("macro_cache", "all_macro", CACHE_TTL["macro"])
    if cached:
        return cached

    from concurrent.futures import ThreadPoolExecutor

    all_series = {**FRED_SERIES, **EXTRA_FRED_SERIES}
    with ThreadPoolExecutor(max_workers=MACRO_FETCH_WORKERS) as pool:
        fetched = dict(
            zip(
                all_series,
                pool.map(
                    lambda native: _macro_rows(f"FRED:{native}", limit=24),
                    all_series.values(),
                ),
                strict=False,
            )
        )

    result = {}
    for key, data in fetched.items():
        result[key] = {
            "series": data,
            "latest": data[-1] if data else None,
            "error": None if data else "unavailable",
        }
    result["boc_rate"] = {"series": [], "latest": fetch_boc_rate()}

    # Only cache when at least one series came back; an all-failed result
    # would otherwise pin blank cards for the full TTL.
    if any(v["series"] for k, v in result.items() if k != "boc_rate"):
        cache_set("macro_cache", "all_macro", result)
    return result


# ── News Feed (RSS) ───────────────────────────────────────────────────────────
NEWS_FEEDS = [
    ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex"),
    (
        "Google — Markets",
        "https://news.google.com/rss/search?q=stock+market&hl=en-US&gl=US&ceid=US:en",
    ),
    (
        "Google — Economy",
        "https://news.google.com/rss/search?q=economy+fed+rates&hl=en-US&gl=US&ceid=US:en",
    ),
    (
        "Google — Crypto",
        "https://news.google.com/rss/search?q=bitcoin+crypto&hl=en-US&gl=US&ceid=US:en",
    ),
    (
        "Google — Canada",
        "https://news.google.com/rss/search?q=tsx+bank+of+canada+economy&hl=en-CA&gl=CA&ceid=CA:en",
    ),
]


def fetch_news(limit: int = 150) -> list:
    cached = cache_get("macro_cache", "news_feed", CACHE_TTL["news"])
    if cached:
        return cached

    import urllib.error
    import urllib.request
    import xml.etree.ElementTree as ET

    items = []
    for source, url in NEWS_FEEDS:
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    root = ET.fromstring(r.read())
                for item in root.iter("item"):
                    title = item.findtext("title", "").strip()
                    link = item.findtext("link", "").strip()
                    pubdate = item.findtext("pubDate", "").strip()
                    # Google News puts actual source in <source> tag, fall back to feed
                    # source name
                    src_el = item.find("source")
                    src = (
                        src_el.text.strip()
                        if src_el is not None and src_el.text
                        else source
                    )
                    if title and link:
                        items.append(
                            {
                                "source": src,
                                "title": title,
                                "link": link,
                                "date": pubdate,
                            }
                        )
                break  # Success, move to next feed
            except (urllib.error.URLError, urllib.error.HTTPError, Exception) as e:
                if attempt < 1:
                    log.warning(
                        f"RSS fetch attempt {attempt + 1} failed [{source}]: "
                        f"{e}, retrying..."
                    )
                    time.sleep(1)
                else:
                    log.warning(f"RSS fetch failed [{source}]: {e}")

    items = items[:limit]
    if items:  # don't cache a total failure for the full TTL
        cache_set("macro_cache", "news_feed", items)
    return items


# ── Alert Engine ──────────────────────────────────────────────────────────────
# Last evaluation per alert id (in memory; re-evaluated on page load / Check).
ALERT_STATE: dict[int, dict] = {}


def evaluate_alert(alert, quote: dict | None) -> dict:
    """State of one alert against a quote: armed, triggered or error."""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    price = (quote or {}).get("price")
    chg = (quote or {}).get("change_pct")
    base = {"last_price": price, "last_change_pct": chg, "checked_at": now}
    if price is None:
        return {**base, "state": "error", "reason": "no quote"}
    cond, thr = alert["condition"], alert["threshold"]
    if cond == "above":
        hit = price > thr
    elif cond == "below":
        hit = price < thr
    elif cond == "change_pct_above":
        if chg is None:
            return {**base, "state": "error", "reason": "no previous close"}
        hit = abs(chg) > thr
    else:
        return {**base, "state": "error", "reason": f"unknown condition {cond}"}
    return {**base, "state": "triggered" if hit else "armed", "reason": None}


def check_alerts() -> list[dict]:
    conn = get_db()
    alerts = conn.execute("SELECT * FROM alerts WHERE active = 1").fetchall()
    conn.close()
    results = []
    for alert in alerts:
        try:
            q = fetch_quote(alert["ticker"])
        except Exception as e:
            log.warning(f"Alert quote failed for {alert['ticker']}: {e}")
            q = None
        ev = evaluate_alert(alert, q)
        prev = ALERT_STATE.get(alert["id"], {}).get("state")
        ALERT_STATE[alert["id"]] = ev
        if ev["state"] == "triggered" and prev != "triggered":
            msg = (
                f"ALERT [{alert['ticker']}] {alert['condition']} "
                f"{alert['threshold']} | price={ev['last_price']}"
            )
            log.warning(msg)
            with open(ALERT_LOG, "a") as f:
                f.write(f"{ev['checked_at']} {msg}\n")
        results.append({**dict(alert), **ev})
    return results


# ── API Routes ────────────────────────────────────────────────────────────────

WATCHLIST = ["^GSPC", "^IXIC", "XIU.TO", "BTC-USD"]


@app.get("/api/health")
def health_check():
    """Health check endpoint for monitoring."""
    return {
        "status": "ok",
        "timestamp": time.time(),
        "database": "connected" if DB_PATH.exists() else "missing",
        # False until ND_SEC_USER_AGENT or data/sec_user_agent names a contact; SEC
        # lookups then fail.
        "sec_contact_configured": SEC_CONTACT_CONFIGURED,
    }


@app.get("/api/diagnostics")
def diagnostics():
    """Diagnostic endpoint to test all systems."""
    import socket

    diagnostics_report = {
        "backend": "ok",
        "database": "ok" if DB_PATH.exists() else "missing",
        "filesystem": "ok" if DATA_DIR.exists() and LOG_DIR.exists() else "missing",
        "hostname": socket.gethostname(),
        "timestamp": time.time(),
    }

    # Test yfinance
    try:
        import yfinance as yf

        _ = yf.Ticker("AAPL").info  # Quick call
        diagnostics_report["yfinance"] = "ok"
    except Exception as e:
        diagnostics_report["yfinance"] = f"error: {str(e)[:50]}"

    # Test FRED
    try:
        data = fetch_fred_series("FEDFUNDS", limit=1)
        diagnostics_report["fred"] = "ok" if data else "no_data"
    except Exception as e:
        diagnostics_report["fred"] = f"error: {str(e)[:50]}"

    # Test news
    try:
        fetch_news(limit=1)
        diagnostics_report["news_feed"] = "ok"
    except Exception as e:
        diagnostics_report["news_feed"] = f"error: {str(e)[:50]}"

    return diagnostics_report


# The ticker bar shows a cross-asset strip; the market cards show the WATCHLIST indices
# with charts.
# They no longer repeat the same quotes (#36).
STRIP = [
    ("^DJI", "DOW"),
    ("^RUT", "RUSSELL 2K"),
    ("^VIX", "VIX"),
    ("^TNX", "US 10Y %"),
    ("GC=F", "GOLD"),
    ("CL=F", "WTI OIL"),
    ("CADUSD=X", "CAD/USD"),
    ("EURUSD=X", "EUR/USD"),
    ("ETH-USD", "ETH/USD"),
]
WATCH_LABELS = {
    "^GSPC": "S&P 500",
    "^IXIC": "NASDAQ",
    "XIU.TO": "TSX",
    "BTC-USD": "BTC/USD",
}


def _quotes(pairs) -> list[dict]:
    """Quotes for (ticker, label) pairs, fetched in parallel; a failed quote has price
    None."""
    from concurrent.futures import ThreadPoolExecutor

    pairs = list(pairs)

    def one(pair):
        ticker, label = pair
        try:
            q = dict(fetch_quote(ticker))
        except Exception:
            q = {"ticker": ticker, "price": None, "change_pct": None}
        q["label"] = label
        return q

    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(one, pairs))


@app.get("/api/market/overview")
def market_overview():
    return {
        "data": _quotes((t, WATCH_LABELS.get(t, t)) for t in WATCHLIST),
        "strip": _quotes(STRIP),
    }


@app.get("/api/market/history/{ticker}")
def market_history(ticker: str, period: str = "1mo"):
    if period not in ("1d", "5d", "1mo", "3mo", "1y"):
        raise HTTPException(400, "Invalid period")
    ticker = normalize_symbol(ticker)
    interval = "5m" if period == "1d" else "1d"
    try:
        import yfinance as yf

        hist = yf.Ticker(ticker).history(period=period, interval=interval, timeout=10)
        data = [
            {"date": str(idx), "close": round(float(row["Close"]), 2)}
            for idx, row in hist.iterrows()
        ]
        return {"ticker": ticker, "period": period, "data": data}
    except Exception as e:
        log.error(f"Market history failed for {ticker}: {e}")
        raise HTTPException(
            503,
            {
                "code": "provider_error",
                "message": f"History for {ticker} is unavailable right now.",
            },
        ) from e


@app.get("/api/stock/{ticker}")
def stock_detail(ticker: str):
    return fetch_stock_detail(normalize_symbol(ticker).upper())


@app.get("/api/stock/{ticker}/history")
def stock_history(ticker: str, period: str = "3mo"):
    ticker = normalize_symbol(ticker)
    return {"ticker": ticker, "data": fetch_history(ticker.upper(), period)}


@app.get("/api/macro")
def macro_data():
    return get_macro_data()


@app.get("/api/news")
def news_feed(limit: int = 150):
    return {"items": fetch_news(limit)}


# The legacy /api/portfolio endpoints were removed (#32); the portfolio tool is /api/pf
# (portfolio_api.py).
# The old `portfolio` table stays in terminal.db, untouched (it held no rows when the
# routes were removed).


# Alert endpoints
@app.get("/api/alerts")
def get_alerts():
    conn = get_db()
    alerts = [dict(r) for r in conn.execute("SELECT * FROM alerts").fetchall()]
    conn.close()
    for a in alerts:
        a.update(
            ALERT_STATE.get(a["id"], {"state": "unchecked"})
            if a.get("active")
            else {"state": "inactive"}
        )
    return {"alerts": alerts}


@app.post("/api/alerts")
def add_alert(ticker: str, condition: str, threshold: float):
    if condition not in ("above", "below", "change_pct_above"):
        raise HTTPException(400, "Invalid condition")
    conn = get_db()
    conn.execute(
        "INSERT INTO alerts (ticker, condition, threshold) VALUES (?, ?, ?)",
        (ticker.upper(), condition, threshold),
    )
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.delete("/api/alerts/{id}")
def delete_alert(id: int):
    ALERT_STATE.pop(id, None)
    conn = get_db()
    conn.execute("DELETE FROM alerts WHERE id = ?", (id,))
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/alerts/check")
def trigger_alert_check():
    results = check_alerts()
    return {
        "status": "checked",
        "alerts": results,
        "triggered": [r for r in results if r["state"] == "triggered"],
    }


# ── Platform API (#112) ──────────────────────────────────────────────────────
# Every /api/* request goes to the platform API on loopback. It runs before routing,
# so the legacy /api handlers are no longer reached. Loopback only: nothing is exposed.
PLATFORM_API_URL = os.environ.get("PLATFORM_API_URL", "http://127.0.0.1:8198").rstrip(
    "/"
)
_PROXY_DROP = {
    "host",
    "content-length",
    "connection",
    "accept-encoding",
    "transfer-encoding",
}


def _forward_to_platform(
    method: str, target: str, body: bytes, headers: dict[str, str]
):
    req = urllib.request.Request(
        target, data=body or None, method=method, headers=headers
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers.get("content-type", "application/json"), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("content-type", "application/json"), e.read()
    except (urllib.error.URLError, OSError):
        return None


@app.middleware("http")
async def platform_api_proxy(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    from starlette.concurrency import run_in_threadpool

    body = await request.body()
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _PROXY_DROP}
    target = (
        PLATFORM_API_URL
        + request.url.path
        + (f"?{request.url.query}" if request.url.query else "")
    )
    result = await run_in_threadpool(
        _forward_to_platform, request.method, target, body, headers
    )
    if result is None:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "value": None,
                "reason": "platform API unreachable",
                "source": None,
                "as_of": None,
            },
            headers={"cache-control": "no-cache"},
        )
    status, content_type, data = result
    return Response(
        content=data,
        status_code=status,
        media_type=content_type,
        headers={"cache-control": "no-cache"},
    )


# Serve frontend
# New web app build (app/web, `npm run build` -> app/web/dist). Served at "/".
NEW_WEB_DIST = BASE_DIR / "app" / "web" / "dist"
if (NEW_WEB_DIST / "assets").is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=str(NEW_WEB_DIST / "assets")),
        name="web-assets",
    )

# ── WebSocket live prices ─────────────────────────────────────────────────────
connected_clients: list[WebSocket] = []


@app.websocket("/ws/prices")
async def websocket_prices(websocket: WebSocket):
    await websocket.accept()
    connected_clients.append(websocket)
    try:
        while True:
            await websocket.receive_text()  # keep alive
    except WebSocketDisconnect:
        connected_clients.remove(websocket)


async def broadcast_prices():
    while True:
        await asyncio.sleep(5)
        if not connected_clients:
            continue
        try:
            data = await asyncio.to_thread(
                market_overview
            )  # blocking yfinance I/O off the loop
            msg = json.dumps(data)
            for ws in connected_clients.copy():
                try:
                    await ws.send_text(msg)
                except Exception:
                    connected_clients.remove(ws)
        except Exception:
            pass


@app.on_event("startup")
async def startup():
    log.info("=" * 60)
    log.info("Bloomberg Terminal Backend Starting")
    log.info(f"Database: {DB_PATH} {'✓' if DB_PATH.exists() else '✗ MISSING'}")
    log.info(f"Data Dir: {DATA_DIR} {'✓' if DATA_DIR.exists() else '✗ MISSING'}")
    log.info(f"Logs Dir: {LOG_DIR} {'✓' if LOG_DIR.exists() else '✗ MISSING'}")
    log.info("CORS: Enabled for all origins")
    log.info("Features: yfinance, FRED, RSS, WebSocket prices")
    log.info("=" * 60)
    asyncio.create_task(broadcast_prices())


# ── DCF Engine ────────────────────────────────────────────────────────────────


def fetch_sec_company_facts(cik: str) -> dict:
    """Fetch SEC XBRL company facts for a company."""
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik.zfill(10)}.json"

    req = urllib.request.Request(
        url,
        headers=SEC_HEADERS,
    )

    with urllib.request.urlopen(req, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


_CIK_MAP: dict | None = None

# Yahoo exchange suffixes for non-US listings. A share-class suffix (BRK.B) is one
# letter and
# maps to the SEC's dash form; these are exchanges, whose listings file outside the SEC.
NON_US_SUFFIXES = {
    "TO": "Toronto (TSX)",
    "V": "TSX Venture",
    "CN": "Canadian Securities Exchange",
    "NE": "Cboe Canada",
    "L": "London",
    "IL": "London (international)",
    "PA": "Paris",
    "DE": "Xetra",
    "F": "Frankfurt",
    "AS": "Amsterdam",
    "BR": "Brussels",
    "MI": "Milan",
    "MC": "Madrid",
    "LS": "Lisbon",
    "SW": "SIX Swiss",
    "ST": "Stockholm",
    "OL": "Oslo",
    "CO": "Copenhagen",
    "HE": "Helsinki",
    "IR": "Dublin",
    "VI": "Vienna",
    "WA": "Warsaw",
    "HK": "Hong Kong",
    "T": "Tokyo",
    "SS": "Shanghai",
    "SZ": "Shenzhen",
    "KS": "Korea",
    "KQ": "KOSDAQ",
    "TW": "Taiwan",
    "NS": "India NSE",
    "BO": "India BSE",
    "AX": "ASX",
    "NZ": "New Zealand",
    "SI": "Singapore",
    "JK": "Jakarta",
    "BK": "Bangkok",
    "KL": "Kuala Lumpur",
    "SA": "Sao Paulo",
    "MX": "Mexico",
    "JO": "Johannesburg",
    "TA": "Tel Aviv",
    "IS": "Istanbul",
}


class SecDataError(Exception):
    """The classic DCF cannot get SEC annual financials for a ticker; `code` says
    why."""

    STATUS = {
        "non_us_listing": 422,
        "not_sec_registered": 404,
        "no_sec_financials": 422,
        "sec_unavailable": 503,
    }

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message

    def http(self) -> HTTPException:
        return HTTPException(
            self.STATUS.get(self.code, 422),
            detail={"code": self.code, "message": self.message},
        )


def exchange_suffix(ticker: str) -> tuple[str, str] | None:
    """(suffix, exchange name) when a Yahoo ticker carries a non-US exchange suffix,
    else None."""
    base, _, suf = ticker.upper().rpartition(".")
    if base and suf in NON_US_SUFFIXES:
        return suf, NON_US_SUFFIXES[suf]
    return None


def lookup_cik(ticker: str) -> str | None:
    """Map an SEC-listed ticker to its 10-digit CIK. Cached on disk for 7 days.

    Non-US exchange listings (RY.TO, VOD.L) return None even when the company also has a
    US
    listing: the classic DCF does not silently swap a TSX quote for a US filer's
    statements.
    """
    if exchange_suffix(ticker):
        return None
    global _CIK_MAP
    if _CIK_MAP is None:
        path = DATA_DIR / "sec_company_tickers.json"
        raw = None
        if path.exists() and time.time() - path.stat().st_mtime < 7 * 86400:
            raw = json.loads(path.read_text())
        else:
            try:
                req = urllib.request.Request(
                    "https://www.sec.gov/files/company_tickers.json",
                    headers=SEC_HEADERS,
                )
                with urllib.request.urlopen(req, timeout=15) as r:
                    raw = json.loads(r.read().decode("utf-8"))
                path.write_text(json.dumps(raw))
            except Exception as exc:
                log.warning(f"SEC ticker list fetch failed: {exc}")
                if path.exists():
                    raw = json.loads(path.read_text())
        _CIK_MAP = {
            v["ticker"].upper(): str(v["cik_str"]).zfill(10)
            for v in (raw or {}).values()
        }
    t = ticker.upper()
    return _CIK_MAP.get(t) or _CIK_MAP.get(t.replace(".", "-"))


def sec_cik_or_error(ticker: str) -> str:
    """CIK for an SEC filer, else SecDataError (non-US listing or not registered)."""
    ex = exchange_suffix(ticker)
    if ex:
        base = ticker.upper().rpartition(".")[0]
        raise SecDataError(
            "non_us_listing",
            f"{ticker.upper()} is listed on {ex[1]}. SEC filings cover "
            "US-registered companies only. If the "
            f"company also lists in the US, try that ticker (for example {base}).",
        )
    cik = lookup_cik(ticker)
    if not cik:
        raise SecDataError(
            "not_sec_registered",
            f"{ticker.upper()} is not in the SEC ticker list, so there are no "
            "10-K filings for it.",
        )
    return cik


@app.get("/api/fundamentals/{ticker}")
def fundamentals_endpoint(ticker: str):
    """Income statement, balance sheet, cash flow and ratios from SEC filings, with
    market multiples (#28)."""
    t = ticker.upper()
    key = f"fund_v1_{t}"
    cached = cache_get("price_cache", key, 3600)
    if cached:
        return cached
    try:
        cik = sec_cik_or_error(t)
        try:
            facts = fetch_sec_company_facts(cik)
        except Exception as e:
            log.warning(f"SEC company facts fetch failed for {t}: {e}")
            raise SecDataError(
                "sec_unavailable", "SEC EDGAR did not answer; try again in a minute."
            ) from e
    except SecDataError as e:
        raise e.http() from e
    try:
        q = fetch_stock_detail(t)
    except HTTPException:
        q = {}
    res = fundamentals.build(
        facts, q.get("price"), None, q.get("market_cap"), q.get("currency")
    )
    if not res["fiscal_year_ends"]:
        raise SecDataError(
            "no_sec_financials",
            f"{t} has no annual us-gaap statements in its SEC filings "
            "(foreign filers report IFRS).",
        ).http()
    res = {"ticker": t, "cik": cik, "price_as_of": time.strftime("%Y-%m-%d"), **res}
    cache_set("price_cache", key, res)
    return res


def fetch_sec_historicals(ticker: str) -> dict:
    """
    Fetch annual historical financial data from SEC XBRL.

    Uses annual 10-K/FY observations and combines multiple valid
    XBRL concepts where necessary to maximize historical coverage.

    Raises SecDataError when the ticker is not an SEC filer or SEC cannot be reached.
    """

    ex = exchange_suffix(ticker)
    if ex:
        base = ticker.upper().rpartition(".")[0]
        raise SecDataError(
            "non_us_listing",
            f"{ticker.upper()} is listed on {ex[1]}. The classic DCF needs "
            "SEC 10-K filings, so it "
            "covers US-registered companies only. If the company also lists "
            "in the US, try that "
            f"ticker (for example {base}).",
        )

    cik = lookup_cik(ticker)

    if not cik:
        log.warning(f"No SEC CIK mapping for {ticker}")
        raise SecDataError(
            "not_sec_registered",
            f"{ticker.upper()} is not in the SEC ticker list, so there are no "
            "10-K filings to "
            f"build the classic DCF from.",
        )

    try:
        facts = fetch_sec_company_facts(cik)
    except Exception as e:
        log.warning(f"SEC company facts fetch failed for {ticker}: {e}")
        raise SecDataError(
            "sec_unavailable", "SEC EDGAR did not answer; try again in a minute."
        ) from e

    try:
        us_gaap = facts.get("facts", {}).get("us-gaap", {})

        def annual_values(fact):
            if not fact:
                return {}

            values = fact.get("units", {}).get("USD", [])
            candidates = {}

            for item in values:
                if item.get("form") != "10-K":
                    continue

                start = item.get("start")
                end = item.get("end")
                filed = item.get("filed")

                if not start or not end or not filed:
                    continue

                try:
                    from datetime import date

                    start_date = date.fromisoformat(start)
                    end_date = date.fromisoformat(end)

                    days = (end_date - start_date).days

                    # Annual observations only.
                    if not (330 <= days <= 380):
                        continue

                    year = str(end_date.year)

                    candidate = {
                        "value": float(item["val"]),
                        "filed": filed,
                        "end": end,
                    }

                    # Keep the latest filed observation for each fiscal year.
                    if year not in candidates or filed > candidates[year]["filed"]:
                        candidates[year] = candidate

                except (TypeError, ValueError, KeyError):
                    continue

            return {year: data["value"] for year, data in candidates.items()}

        def merge_fact_candidates(names):
            """
            Merge multiple SEC concepts.

            Earlier concepts have priority, but later concepts fill
            missing years.
            """
            merged = {}

            for name in names:
                fact = us_gaap.get(name)

                if not fact:
                    continue

                values = annual_values(fact)

                for year, value in values.items():
                    if year not in merged:
                        merged[year] = value

            return merged

        # Revenue:
        # Use several SEC concepts because issuers do not always expose
        # the same concept consistently across all historical filings.
        revenue = merge_fact_candidates(
            [
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "SalesRevenueNet",
                "Revenues",
                "SalesRevenueGoodsNet",
            ]
        )

        # EBIT / operating income.
        ebit = merge_fact_candidates(
            [
                "OperatingIncomeLoss",
            ]
        )

        # Pretax income.
        pretax = merge_fact_candidates(
            [
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxes",
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxesAndExtraordinaryItemsNoncontrollingInterest",
            ]
        )

        # Tax expense.
        tax = merge_fact_candidates(
            [
                "IncomeTaxExpenseBenefit",
            ]
        )

        # D&A.
        #
        # Different issuers expose different concepts. In particular,
        # Microsoft may not provide the combined D&A concept under the
        # same tag used by Apple.
        da = merge_fact_candidates(
            [
                "DepreciationDepletionAndAmortization",
                "DepreciationAndAmortization",
                "Depreciation",
            ]
        )

        # CapEx.
        capex = merge_fact_candidates(
            [
                "PaymentsToAcquirePropertyPlantAndEquipment",
            ]
        )

        # Normalize CapEx to positive expenditure.
        capex = {year: abs(value) for year, value in capex.items()}

        result = {
            "revenue": revenue,
            "ebit": ebit,
            "pretax": pretax,
            "tax": tax,
            "da": da,
            "capex": capex,
        }

        log.info(
            f"SEC historicals fetched for {ticker}: "
            f"revenue={len(result['revenue'])}, "
            f"ebit={len(result['ebit'])}, "
            f"da={len(result['da'])}, "
            f"capex={len(result['capex'])}"
        )

        return result

    except Exception as e:
        log.warning(f"SEC historical parse failed for {ticker}: {e}")
        raise SecDataError(
            "no_sec_financials",
            f"SEC filings for {ticker.upper()} could not be read as annual statements.",
        ) from e


def calculate_cagr(values, periods=None):
    """Calculate CAGR from chronological revenue observations."""
    valid_idx = [i for i, x in enumerate(values) if x is not None]

    if len(valid_idx) < 2:
        return None

    valid_values = [values[i] for i in valid_idx]
    if periods is None:
        # Span between the first and last valid observation; leading or
        # trailing gaps are not periods of growth.
        periods = valid_idx[-1] - valid_idx[0]

    if periods <= 0:
        return None

    return ((valid_values[-1] / valid_values[0]) ** (1 / periods) - 1) * 100


def fetch_dcf_historicals(ticker: str) -> dict:
    cache_key = f"dcf_v6_{ticker}"
    cached = cache_get("price_cache", cache_key, 3600)
    if cached:
        return cached

    try:
        import yfinance as yf

        # SEC is the authoritative source for annual historical financials, and is
        # checked
        # first so an unsupported ticker fails fast. yfinance supplies market data.
        sec_data = fetch_sec_historicals(ticker)

        if not sec_data or not any(
            v is not None for v in (sec_data.get("revenue") or {}).values()
        ):
            raise SecDataError(
                "no_sec_financials",
                f"{ticker.upper()} files with the SEC but its filings have "
                "no annual us-gaap revenue "
                "(foreign filers report IFRS on Form 20-F or 40-F), so the "
                "classic DCF cannot run.",
            )

        t = yf.Ticker(ticker)
        info = t.info

        revenue_s = sec_data.get("revenue", {})
        ebit_s = sec_data.get("ebit", {})
        da_s = sec_data.get("da", {})
        capex_s = sec_data.get("capex", {})
        tax_s = sec_data.get("tax", {})
        pretax_s = sec_data.get("pretax", {})

        log.info(
            f"DCF using SEC historicals for {ticker}: "
            f"revenue={len(revenue_s)}, "
            f"ebit={len(ebit_s)}, "
            f"da={len(da_s)}, "
            f"capex={len(capex_s)}"
        )

    except SecDataError as e:
        log.info(f"DCF unavailable for {ticker}: {e.code}")
        raise e.http() from e
    except Exception as e:
        log.error(f"DCF fetch failed for {ticker}: {e}")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "provider_error",
                "message": f"Market data for {ticker} is unavailable right now.",
            },
        ) from e

    # Total debt and cash for net debt.
    # These are current market/balance-sheet values from yfinance.
    total_debt = info.get("totalDebt", 0) or 0
    total_cash = info.get("totalCash", 0) or 0
    market_cap = info.get("marketCap") or None
    # Long-term marketable securities are cash-like too. yfinance totalCash leaves them
    # out.
    liquid_investments = 0.0
    try:
        latest = yf.Ticker(ticker).balance_sheet.iloc[:, 0]
        sti = latest.get("Cash Cash Equivalents And Short Term Investments")
        if sti is not None and sti == sti:
            total_cash = float(sti)
        lt = latest.get("Investments And Advances")
        if lt is None or lt != lt:
            lt = latest.get("Available For Sale Securities")
        if lt is not None and lt == lt:
            liquid_investments = float(lt)
    except Exception as exc:
        log.warning(f"DCF balance sheet detail unavailable for {ticker}: {exc}")
    current_price = info.get("currentPrice") or info.get("regularMarketPrice")
    # Never fall back to 1 share: per-share values would equal total equity value.
    shares = info.get("sharesOutstanding") or info.get("impliedSharesOutstanding")
    shares_source = "reported" if shares else None
    if not shares and market_cap and current_price:
        shares = market_cap / current_price
        shares_source = "market_cap / price"
    if not shares:
        shares = None
        shares_source = "unavailable"
    beta_raw = info.get("beta")
    beta, beta_note = vd.blume_beta(beta_raw)
    currency = info.get("currency", "USD")

    # Revenue defines the historical DCF timeline.
    # Select the 10 most recent fiscal years for which revenue exists.
    all_years_chrono = sorted(
        [year for year, value in revenue_s.items() if value is not None],
        key=lambda x: int(x),
    )[-10:]

    log.info(f"DCF years for {ticker}: chronological={all_years_chrono}")

    log.info(
        f"DCF revenue selected for {ticker}: "
        f"{[(y, revenue_s.get(y)) for y in all_years_chrono]}"
    )

    rows = []

    for i, yr in enumerate(all_years_chrono):
        rev = revenue_s.get(yr)
        ebit = ebit_s.get(yr)
        da = da_s.get(yr)
        capex = capex_s.get(yr)
        tax = tax_s.get(yr)
        pretax = pretax_s.get(yr)

        ebit_margin = ebit / rev * 100 if rev and ebit else None

        # Previous fiscal year in chronological order.
        prev_rev = revenue_s.get(all_years_chrono[i - 1]) if i > 0 else None

        rev_growth = (
            (rev - prev_rev) / abs(prev_rev) * 100
            if (rev is not None and prev_rev is not None and prev_rev != 0)
            else None
        )

        tax_rate = (
            tax / pretax * 100
            if (tax is not None and pretax is not None and pretax != 0)
            else None
        )

        capex_abs = abs(capex) if capex is not None else None

        # Missing tax rate falls back to 25%; a real 0% rate is kept. Like
        # /api/dcf/calculate, a loss year gets no tax credit.
        hist_tax = (tax_rate if tax_rate is not None else vd.DEFAULT_TAX_RATE) / 100
        fcf = (
            (ebit - max(ebit, 0.0) * hist_tax + (da or 0) - (capex_abs or 0))
            if ebit is not None
            else None
        )

        fcf_margin = fcf / rev * 100 if fcf is not None and rev else None

        da_pct = da / rev * 100 if da is not None and rev else None

        capex_pct = capex_abs / rev * 100 if capex_abs is not None and rev else None

        rows.append(
            {
                "year": yr,
                "revenue": rev,
                "rev_growth": (
                    round(rev_growth, 1) if rev_growth is not None else None
                ),
                "ebit": ebit,
                "ebit_margin": (
                    round(ebit_margin, 1) if ebit_margin is not None else None
                ),
                "da": da,
                "da_pct": (round(da_pct, 1) if da_pct is not None else None),
                "capex": capex_abs,
                "capex_pct": (round(capex_pct, 1) if capex_pct is not None else None),
                "tax_rate": (round(tax_rate, 1) if tax_rate is not None else None),
                "fcf": fcf,
                "fcf_margin": (
                    round(fcf_margin, 1) if fcf_margin is not None else None
                ),
            }
        )

    # Newest first for API/frontend display
    rows.reverse()

    chronological_rows = list(reversed(rows))

    # Return only the 10 most recent years to the frontend.
    # The 11th year is retained internally only for CAGR calculations.
    rows = rows[:10]

    # derive defaults
    def avg(vals):
        v = [x for x in vals if x is not None]
        return sum(v) / len(v) if v else None

    def median(vals):
        v = sorted(x for x in vals if x is not None)
        if not v:
            return None
        m = len(v) // 2
        return (v[m] + v[m - 1]) / 2 if len(v) % 2 == 0 else v[m]

    ebit_margins = [r["ebit_margin"] for r in chronological_rows]
    da_pcts = [r["da_pct"] for r in chronological_rows]
    capex_pcts = [r["capex_pct"] for r in chronological_rows]
    tax_rates = [r["tax_rate"] for r in chronological_rows]

    # Risk-free rate, ERP, debt spread and beta adjustment are shared with the valuation
    # engine (#17).
    def _fred_dgs10():
        data = fetch_fred_series("DGS10", limit=1)
        return data[-1]["value"] if data else None

    rf_rate, rf_source = vd.risk_free_rate(fred=_fred_dgs10)
    erp = vd.ERP
    # Normalised tax rate (#5): loss years, tax benefits and one-off spikes are left
    # out.
    tax_norm = vd.normalized_tax_rate(
        [(y, tax_s.get(y), pretax_s.get(y)) for y in all_years_chrono]
    )
    tax_w = tax_norm["rate"] / 100
    usable_tax = {y for y in tax_norm["used_years"]}
    tax_rates = [
        r["tax_rate"] if r["year"] in usable_tax else None for r in chronological_rows
    ]
    equity_value_mkt = market_cap or (current_price or 0) * (shares or 0)
    w = vd.wacc(
        rf_rate / 100,
        beta,
        erp / 100,
        vd.DEBT_SPREAD / 100,
        tax_w,
        equity_value_mkt,
        total_debt,
    )
    wacc = round(w["wacc"] * 100, 2)

    # Historical revenue-growth assumption periods.
    # Use only years where both revenue and growth are available.
    valid_growth_rows = [
        r
        for r in chronological_rows
        if r["revenue"] is not None and r["rev_growth"] is not None
    ]

    recent_5_rows = valid_growth_rows[-5:]
    recent_3_rows = valid_growth_rows[-3:]

    recent_5_growth = [r["rev_growth"] for r in recent_5_rows]
    recent_3_growth = [r["rev_growth"] for r in recent_3_rows]

    # The older window (growth rates 6-10 years back) needs 11 revenue years,
    # more than the 10-year table holds, so it is built from the full SEC
    # history. With fewer than five rates it is reported as unavailable.
    full_years = sorted((y for y, v in revenue_s.items() if v is not None), key=int)
    full_growth = [
        (revenue_s[b] - revenue_s[a]) / abs(revenue_s[a]) * 100
        for a, b in zip(full_years, full_years[1:], strict=False)
        if int(b) - int(a) == 1 and revenue_s[a] != 0
    ]
    older_5_growth = full_growth[-10:-5] if len(full_growth) >= 10 else []

    # CAGR uses SEC revenue history directly so the required
    # beginning-year endpoint is available even though only
    # 10 years are displayed in the DCF table.
    all_revenues_chrono = [
        revenue_s[y]
        for y in sorted(revenue_s, key=lambda x: int(x))
        if revenue_s[y] is not None
    ]

    # 5-year CAGR requires 6 annual revenue observations.
    recent_5_revenue = all_revenues_chrono[-6:] if len(all_revenues_chrono) >= 6 else []
    older_5_revenue = (
        all_revenues_chrono[-11:-5] if len(all_revenues_chrono) >= 11 else []
    )

    defaults = {
        "rev_growth_1_5": {
            "avg": avg(recent_5_growth),
            "median": median(recent_5_growth),
            "cagr": calculate_cagr(recent_5_revenue, periods=5),
            "3y": avg(recent_3_growth),
        },
        "rev_growth_6_10": {
            "avg": avg(older_5_growth),
            "median": median(older_5_growth),
            "cagr": calculate_cagr(older_5_revenue, periods=5),
            "3y": avg(older_5_growth[-3:]),
        },
        "ebit_margin": {
            "avg": avg(ebit_margins),
            "median": median(ebit_margins),
            "cagr": None,
            "3y": avg(ebit_margins[-3:]),
        },
        "da_pct": {
            "avg": avg(da_pcts),
            "median": median(da_pcts),
            "cagr": None,
            "3y": avg(da_pcts[-3:]),
        },
        "capex_pct": {
            "avg": avg(capex_pcts),
            "median": median(capex_pcts),
            "cagr": None,
            "3y": avg(capex_pcts[-3:]),
        },
        "tax_rate": {
            # Averages use only the years the normalisation keeps; "normalized" is the
            # DCF default.
            "avg": avg(tax_rates),
            "median": median(tax_rates),
            "cagr": None,
            "3y": avg([t for t in tax_rates if t is not None][-3:]),
            "normalized": round(tax_norm["rate"], 2),
        },
        "wacc": wacc,
        "rf_rate": rf_rate,
        "terminal_growth": vd.TERMINAL_GROWTH,
    }

    # Years 6-10 fade halfway from the years 1-5 rate to terminal growth.
    # Old code took the older 5-year window, which rose above years 1-5.
    tgr_default = vd.TERMINAL_GROWTH
    defaults["history_older_5yr_avg"] = avg(older_5_growth)
    for method in ("avg", "median", "cagr", "3y"):
        g1 = defaults["rev_growth_1_5"].get(method)
        defaults["rev_growth_6_10"][method] = (
            round((g1 + tgr_default) / 2, 2) if g1 is not None else None
        )
    defaults["erp"] = erp
    defaults["debt_spread"] = vd.DEBT_SPREAD
    defaults["beta"] = round(beta, 4)
    defaults["beta_raw"] = beta_raw
    defaults["beta_note"] = beta_note
    defaults["rf_source"] = rf_source
    defaults["tax_normalization"] = tax_norm
    defaults["wacc_detail"] = {
        "cost_of_equity": round(w["cost_of_equity"] * 100, 2),
        "cost_of_debt_pre_tax": round(w["cost_of_debt_pre_tax"] * 100, 2),
        "cost_of_debt_after_tax": round(w["cost_of_debt_after_tax"] * 100, 2),
        "tax_rate": round(tax_w * 100, 2),
        "equity_weight": round(w["equity_weight"], 4),
        "debt_weight": round(w["debt_weight"], 4),
        "flags": w["flags"],
    }
    defaults["net_debt_note"] = vd.NET_DEBT_NOTE

    result = {
        "ticker": ticker,
        "name": info.get("longName", ticker),
        "current_price": current_price,
        "currency": currency,
        "shares": shares,
        "shares_source": shares_source,
        "net_debt": total_debt - total_cash - liquid_investments,
        "market_cap": equity_value_mkt,
        "total_debt": total_debt,
        "liquid_investments": liquid_investments,
        "beta": beta,
        "sector": info.get("sector", ""),
        "rows": rows,
        "defaults": defaults,
    }
    cache_set("price_cache", cache_key, result)
    return result


@app.get("/api/dcf/{ticker}")
def dcf_historicals(ticker: str):
    try:
        return fetch_dcf_historicals(normalize_symbol(ticker).upper())
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"DCF endpoint error for {ticker}: {e}")
        raise HTTPException(
            status_code=503, detail=f"DCF data unavailable for {ticker}: {str(e)[:100]}"
        ) from e


class AssumptionError(ValueError):
    """An input to the DCF calculator is missing, non-numeric, non-finite or out of
    range (#6)."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field, self.message = field, message


# Accepted ranges (percent unless noted). Values outside are refused, not clipped.
DCF_BOUNDS = {
    "growth": (-99.0, 1000.0),
    "margin": (-500.0, 100.0),
    "tax_rate": (0.0, 99.0),
    "da_pct": (0.0, 500.0),
    "capex_pct": (0.0, 500.0),
    "nwc_pct": (-100.0, 100.0),
    "terminal_growth": vd.TERMINAL_GROWTH_BOUNDS,
    "wacc": (0.01, 50.0),
    "rf_rate": (-2.0, 20.0),
    "beta": (-1.0, 5.0),
    "erp": (0.0, 20.0),
    "debt_spread": (0.0, 20.0),
}
# Diagnostic thresholds (#7)
DIAG = {
    "tv_share_pct": 75.0,
    "min_spread_pct": 3.0,
    "growth_pct": 30.0,
    "margin_high_pct": 50.0,
    "margin_low_pct": -20.0,
}


def _num(
    field: str,
    value,
    lo: float | None = None,
    hi: float | None = None,
    *,
    required: bool = True,
    default: float | None = None,
    lo_open: bool = False,
) -> float:
    """A finite float inside [lo, hi] (or (lo, hi] when lo_open), else AssumptionError
    naming the field."""
    if value is None or value == "":
        if required and default is None:
            raise AssumptionError(field, f"{field} is required")
        return float(default) if default is not None else None
    if isinstance(value, bool):
        raise AssumptionError(field, f"{field} must be a number, not a boolean")
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise AssumptionError(
            field, f"{field} must be a number (got {str(value)[:20]!r})"
        ) from None
    if not math.isfinite(x):
        raise AssumptionError(field, f"{field} must be a finite number")
    if lo is not None and (x <= lo if lo_open else x < lo):
        raise AssumptionError(
            field,
            f"{field} = {x:g} is below the accepted range "
            f"({'>' if lo_open else '>='} {lo:g})",
        )
    if hi is not None and x > hi:
        raise AssumptionError(
            field, f"{field} = {x:g} is above the accepted range (<= {hi:g})"
        )
    return x


def dcf_compute(body: dict) -> dict:
    """Classic DCF: validated inputs -> projection, value, sensitivity grid and
    diagnostics.

    Validates the page's inputs and runs them through erp_engine
    (backend/dcf_adapter.py):
    end-of-period discounting, Gordon terminal value on the terminal-year FCF with
    working capital
    growing at terminal growth (#62). Rates in the request and the response are
    percentages.
    Raises AssumptionError for invalid input.
    """
    if not isinstance(body, dict):
        raise AssumptionError("body", "request body must be a JSON object")
    shares = _num("shares", body.get("shares"), 0, None, lo_open=True)
    net_debt = _num("net_debt", body.get("net_debt"))
    current_price = _num(
        "current_price", body.get("current_price"), 0, None, required=False, default=0.0
    )
    last_revenue = _num("last_revenue", body.get("last_revenue"), 0, None, lo_open=True)
    a = body.get("assumptions")
    if not isinstance(a, dict):
        raise AssumptionError("assumptions", "assumptions must be an object")

    raw_periods = a.get("periods", 10)
    try:
        periods = int(raw_periods)
    except (TypeError, ValueError):
        raise AssumptionError(
            "periods", "periods must be a whole number of years"
        ) from None
    if isinstance(raw_periods, float) and raw_periods != periods:
        raise AssumptionError("periods", "periods must be a whole number of years")
    if not 1 <= periods <= 10:
        raise AssumptionError("periods", "periods must be between 1 and 10")

    def pct(key, default, bound):
        lo, hi = DCF_BOUNDS[bound]
        return _num(key, a.get(key), lo, hi, required=False, default=default) / 100

    def series(key, bound, fallback):
        vals = a.get(key)
        if vals in (None, ""):
            return fallback
        if not isinstance(vals, list) or len(vals) < periods:
            raise AssumptionError(key, f"{key} must list at least {periods} values")
        lo, hi = DCF_BOUNDS[bound]
        return [
            _num(f"{key}[{i + 1}]", v, lo, hi) / 100
            for i, v in enumerate(vals[:periods])
        ]

    g1 = pct("rev_growth_1_5", 5.0, "growth")
    g2 = pct("rev_growth_6_10", 4.0, "growth")
    growth = series(
        "growth_by_year", "growth", [g1 if i < 5 else g2 for i in range(periods)]
    )
    margins = series(
        "margin_by_year", "margin", [pct("ebit_margin", 30.0, "margin")] * periods
    )
    tax = pct("tax_rate", vd.DEFAULT_TAX_RATE, "tax_rate")
    da_pct = pct("da_pct", 3.0, "da_pct")
    cx_pct = pct("capex_pct", 3.0, "capex_pct")
    nwc_pct = pct("nwc_pct", 0.0, "nwc_pct")
    tgr = pct("terminal_growth", vd.TERMINAL_GROWTH, "terminal_growth")

    # Where each input came from: the request, or the page default used when it was left
    # blank.
    provenance = {"last_revenue": "request", "shares": "request", "net_debt": "request"}
    for key in (
        "rev_growth_1_5",
        "rev_growth_6_10",
        "growth_by_year",
        "ebit_margin",
        "margin_by_year",
        "tax_rate",
        "da_pct",
        "capex_pct",
        "nwc_pct",
        "terminal_growth",
        "wacc",
        "rf_rate",
        "beta",
        "erp",
        "debt_spread",
        "market_cap",
        "total_debt",
    ):
        provenance[key] = "request" if a.get(key) not in (None, "") else "default"

    # WACC (#4): manual override wins; otherwise CAPM cost of equity blended with
    # after-tax debt.
    if a.get("wacc") not in (None, ""):
        wacc = pct("wacc", None, "wacc")
        wacc_detail = {"source": "manual override"}
    else:
        rf = pct("rf_rate", vd.RISK_FREE_FALLBACK, "rf_rate")
        beta = _num(
            "beta", a.get("beta"), *DCF_BOUNDS["beta"], required=False, default=1.0
        )
        erp = pct("erp", vd.ERP, "erp")
        spread = pct("debt_spread", vd.DEBT_SPREAD, "debt_spread")
        mcap = _num(
            "market_cap", a.get("market_cap"), 0, None, required=False, default=0.0
        )
        debt = _num(
            "total_debt", a.get("total_debt"), 0, None, required=False, default=0.0
        )
        w = vd.wacc(rf, beta, erp, spread, tax, mcap, debt)
        wacc = w["wacc"]
        wacc_detail = {
            "source": "CAPM with debt weight",
            "risk_free_pct": round(rf * 100, 2),
            "cost_of_equity_pct": round(w["cost_of_equity"] * 100, 2),
            "cost_of_debt_after_tax_pct": round(w["cost_of_debt_after_tax"] * 100, 2),
            "equity_weight_pct": round(w["equity_weight"] * 100, 1),
        }
        if w["flags"]:
            wacc_detail["flags"] = w["flags"]
    if wacc <= 0:
        raise AssumptionError("wacc", f"WACC must be positive (got {wacc * 100:.2f}%)")
    if wacc <= tgr:
        # Refuse rather than return a value with the terminal value silently set to
        # zero.
        raise AssumptionError(
            "wacc",
            f"WACC ({wacc * 100:.2f}%) must be greater than terminal growth "
            f"({tgr * 100:.2f}%)",
        )

    # Every number below comes from erp_engine through the adapter (#62, D8).
    classic = dcf_adapter.ClassicInputs(
        last_revenue=last_revenue,
        growth=growth,
        margins=margins,
        tax=tax,
        da_pct=da_pct,
        capex_pct=cx_pct,
        nwc_pct=nwc_pct,
        terminal_growth=tgr,
        wacc=wacc,
        net_debt=net_debt,
        shares=shares,
    )
    run = dcf_adapter.value(classic)
    fcfs, revs = run["fcfs"], run["revenues"]
    table = [
        {
            "year": i + 1,
            "growth_pct": round(growth[i] * 100, 2),
            "margin_pct": round(margins[i] * 100, 2),
            "revenue": round(revs[i]),
            "nopat": round(run["nopats"][i]),
            "fcf": round(fcfs[i]),
        }
        for i in range(periods)
    ]
    terminal_fcf = run["terminal_fcf"]
    pv_fcfs = run["pv_fcfs"]
    pv_tv = run["pv_terminal"]
    enterprise_value = run["enterprise_value"]
    equity_value = run["equity_value"]
    intrinsic_value = run["per_share"]
    upside = (
        ((intrinsic_value - current_price) / current_price * 100)
        if current_price
        else None
    )
    tv_share = (pv_tv / enterprise_value * 100) if enterprise_value > 0 else None

    # Diagnostics (#7): they describe the result; they never change it.
    flags = []

    def flag(code, message):
        flags.append({"code": code, "message": message})

    if tv_share is not None and tv_share > DIAG["tv_share_pct"]:
        flag(
            "high_terminal_share",
            f"Terminal value is {tv_share:.0f}% of enterprise value. "
            "Most of the answer "
            "depends on years after the forecast.",
        )
    if (wacc - tgr) * 100 < DIAG["min_spread_pct"]:
        flag(
            "thin_spread",
            f"WACC is only {(wacc - tgr) * 100:.2f} points above terminal "
            "growth. Small changes "
            "swing the value a lot.",
        )
    neg = [i + 1 for i, f in enumerate(fcfs) if f < 0]
    if neg:
        flag(
            "negative_fcf",
            "Projected free cash flow is negative in year(s) "
            f"{', '.join(map(str, neg))}.",
        )
    if terminal_fcf is None or terminal_fcf <= 0:
        flag(
            "negative_terminal_fcf",
            "The terminal-year free cash flow is not positive, so the terminal value "
            "is "
            "zero or negative and the Gordon formula is not meaningful.",
        )
    if any(abs(g) * 100 > DIAG["growth_pct"] for g in growth):
        flag(
            "extreme_growth",
            "A revenue growth rate beyond "
            f"+/-{DIAG['growth_pct']:.0f}% a year was entered.",
        )
    if any(m * 100 > DIAG["margin_high_pct"] for m in margins):
        flag(
            "extreme_margin",
            f"An EBIT margin above {DIAG['margin_high_pct']:.0f}% was entered. "
            "Check it is intended.",
        )
    elif any(m * 100 < DIAG["margin_low_pct"] for m in margins):
        flag(
            "extreme_margin",
            f"An EBIT margin below {DIAG['margin_low_pct']:.0f}% was entered.",
        )
    if equity_value < 0:
        flag(
            "negative_equity",
            "Equity value is negative: net debt exceeds enterprise value.",
        )

    if upside is None:
        signal = "NO PRICE"
    elif upside > 20:
        signal = "UNDERVALUED"
    elif upside < -20:
        signal = "OVERVALUED"
    else:
        signal = "FAIR VALUE"

    # Sensitivity (#19): computed on the unrounded rates so the centre cell equals the
    # headline.
    wacc_pct, tgr_pct = wacc * 100, tgr * 100
    wacc_steps = [wacc_pct + x * 0.5 for x in range(-2, 3)]
    tgr_steps = [tgr_pct + x * 0.5 for x in range(-2, 3)]
    wacc_range = [round(w_, 2) for w_ in wacc_steps]
    tgr_range = [round(t_, 2) for t_ in tgr_steps]
    sensitivity = []
    for w_pct, w_label in zip(wacc_steps, wacc_range, strict=False):
        row_s = []
        for tg_pct in tgr_steps:
            w_, tg_ = w_pct / 100, tg_pct / 100
            if w_ <= tg_ or w_ <= 0:
                row_s.append(None)
                continue
            row_s.append(
                round(
                    dcf_adapter.value(classic, wacc=w_, terminal_growth=tg_)[
                        "per_share"
                    ],
                    2,
                )
            )
        sensitivity.append({"wacc": w_label, "values": row_s})

    diagnostics = {
        "pv_explicit_fcf": sum(pv_fcfs),
        "pv_terminal_value": pv_tv,
        "terminal_fcf": terminal_fcf,
        "terminal_value_pct_ev": tv_share,
        "enterprise_value": enterprise_value,
        "net_debt": net_debt,
        "equity_value": equity_value,
        "intrinsic_value_per_share": intrinsic_value,
        "wacc_pct": wacc_pct,
        "terminal_growth_pct": tgr_pct,
        "wacc_minus_g_pct": wacc_pct - tgr_pct,
        "flags": flags,
        "thresholds": DIAG,
    }

    return {
        "intrinsic_value": round(intrinsic_value, 2),
        "equity_value": round(equity_value, 0),
        "enterprise_value": round(enterprise_value, 0),
        "pv_fcfs": round(sum(pv_fcfs), 0),
        "pv_tv": round(pv_tv, 0),
        "terminal_share_pct": round(tv_share, 1) if tv_share is not None else None,
        "upside": round(upside, 1) if upside is not None else None,
        "signal": signal,
        "margin_of_safety": round(upside, 1) if upside is not None else None,
        "wacc_used_pct": round(wacc_pct, 2),
        "terminal_growth_pct": round(tgr_pct, 2),
        "wacc_detail": wacc_detail,
        "fcf_table": table,
        "projected_fcfs": [round(f, 0) for f in fcfs],
        "projected_revs": [round(r, 0) for r in revs],
        "sensitivity": sensitivity,
        "wacc_range": wacc_range,
        "tgr_range": tgr_range,
        "diagnostics": diagnostics,
        "warnings": [f["message"] for f in flags],
        "engine": {
            "name": "erp_engine",
            "version": run["engine_version"],
            "input_hash": run["input_hash"],
            "method": "dcf_fcff",
            "convention": run["convention"],
            "terminal_form": run["terminal_form"],
            "checks": run["validation"],
        },
        "input_provenance": provenance,
    }


@app.post("/api/dcf/calculate")
async def dcf_calculate(request: Request):
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_json",
                "field": "body",
                "message": "request body is not valid JSON",
            },
        ) from None
    try:
        return dcf_compute(body)
    except AssumptionError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_assumption",
                "field": e.field,
                "message": e.message,
            },
        ) from None


@app.post("/api/dcf/wacc")
async def dcf_wacc(request: Request):
    """WACC preview for the classic DCF form, from the same formula the calculator uses
    (#12)."""
    try:
        a = await request.json()
        if not isinstance(a, dict):
            raise AssumptionError("body", "request body must be a JSON object")
        rf = (
            _num(
                "rf_rate",
                a.get("rf_rate"),
                *DCF_BOUNDS["rf_rate"],
                required=False,
                default=vd.RISK_FREE_FALLBACK,
            )
            / 100
        )
        beta = _num(
            "beta", a.get("beta"), *DCF_BOUNDS["beta"], required=False, default=1.0
        )
        erp = (
            _num(
                "erp", a.get("erp"), *DCF_BOUNDS["erp"], required=False, default=vd.ERP
            )
            / 100
        )
        spread = (
            _num(
                "debt_spread",
                a.get("debt_spread"),
                *DCF_BOUNDS["debt_spread"],
                required=False,
                default=vd.DEBT_SPREAD,
            )
            / 100
        )
        tax = (
            _num(
                "tax_rate",
                a.get("tax_rate"),
                *DCF_BOUNDS["tax_rate"],
                required=False,
                default=vd.DEFAULT_TAX_RATE,
            )
            / 100
        )
        mcap = _num(
            "market_cap", a.get("market_cap"), 0, None, required=False, default=0.0
        )
        debt = _num(
            "total_debt", a.get("total_debt"), 0, None, required=False, default=0.0
        )
    except AssumptionError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_assumption",
                "field": e.field,
                "message": e.message,
            },
        ) from None
    except Exception:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_json",
                "field": "body",
                "message": "request body is not valid JSON",
            },
        ) from None
    w = vd.wacc(rf, beta, erp, spread, tax, mcap, debt)
    return {k: (round(v * 100, 4) if isinstance(v, float) else v) for k, v in w.items()}


@app.get("/api/news/search")
def news_search(q: str, limit: int = 40):
    import urllib.error
    import urllib.request
    import xml.etree.ElementTree as ET

    url = (
        "https://news.google.com/rss/search?"
        f"q={urllib.parse.quote(q)}&hl=en-US&gl=US&ceid=US:en"
    )

    items = []

    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})

            with urllib.request.urlopen(req, timeout=8) as r:
                root = ET.fromstring(r.read())

            for item in root.iter("item"):
                title = item.findtext("title", "").strip()
                link = item.findtext("link", "").strip()
                pubdate = item.findtext("pubDate", "").strip()
                source = item.findtext("source", "Google News").strip()

                if title and link:
                    items.append(
                        {
                            "source": source,
                            "title": title,
                            "link": link,
                            "date": pubdate,
                        }
                    )

            break  # Success

        except (urllib.error.URLError, urllib.error.HTTPError, Exception) as e:
            if attempt < 1:
                log.warning(
                    f"News search attempt {attempt + 1} failed: {e}, retrying..."
                )
                time.sleep(1)
            else:
                log.error(f"News search failed after retries: {e}")

    return {"items": items[:limit]}


@app.options("/{full_path:path}")
async def preflight_handler(full_path: str):
    """Handle CORS preflight requests."""
    return {"status": "ok"}


# Homepage is the new web app build (app/web/dist). Unknown paths fall back to it too.
NEW_HOME_PAGE = BASE_DIR / "app" / "web" / "dist" / "index.html"
HOME_PAGE = NEW_HOME_PAGE


def _page(path: Path):
    if path.exists():
        return FileResponse(
            str(path), headers={"Cache-Control": "no-cache"}
        )  # new deploys show at once
    return JSONResponse(status_code=404, content={"error": "Frontend not found"})


@app.get("/")
def serve_home():
    return _page(HOME_PAGE)


@app.get("/{full_path:path}")
def serve_frontend(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse(
            status_code=404,
            content={"error": "Not found", "path": f"/{full_path}", "status": 404},
        )
    return _page(HOME_PAGE)


# Bind address (#25): 0.0.0.0:8080 so LAN and Tailscale clients reach the terminal
# directly; the Cloudflare tunnel
# connects over loopback. TERMINAL_HOST=127.0.0.1 limits it to the tunnel and this
# machine. Changing the default
# changes network exposure and needs the owner's approval.
BIND_HOST = os.environ.get("TERMINAL_HOST", "0.0.0.0")
BIND_PORT = int(os.environ.get("TERMINAL_PORT", "8080"))

if __name__ == "__main__":
    uvicorn.run("main:app", host=BIND_HOST, port=BIND_PORT, reload=False)
