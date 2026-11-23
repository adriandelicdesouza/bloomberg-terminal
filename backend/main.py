"""
Bloomberg-style Financial Terminal — Backend
FastAPI + SQLite + yfinance + FRED + RSS
"""

from fastapi import FastAPI, HTTPException, BackgroundTasks, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi import WebSocket, WebSocketDisconnect
import urllib.request
import urllib.parse
import uvicorn
import asyncio
import json
import time
import logging
import sqlite3
import os
from pathlib import Path

# SEC asks for a contact in the User-Agent; set ND_SEC_USER_AGENT in the
# service environment. No personal default lives in source.
SEC_USER_AGENT = os.environ.get("ND_SEC_USER_AGENT", "bloomberg-terminal research-client")
SEC_HEADERS = {
    "User-Agent": SEC_USER_AGENT,
    "Accept-Encoding": "identity",
}

# ── Config ────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent
DATA_DIR = BASE_DIR / "data"
LOG_DIR  = BASE_DIR / "logs"
DB_PATH  = DATA_DIR / "terminal.db"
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
CSP = "; ".join([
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
])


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
    from .engine_api import router as engine_router  # noqa: E402
except ImportError:
    from engine_api import router as engine_router  # noqa: E402
app.include_router(engine_router)
try:
    from .options_api import router as options_router, value_error_handler as _opt_ve
except ImportError:
    from options_api import router as options_router, value_error_handler as _opt_ve
app.include_router(options_router)
try:
    from .portfolio_api import router as pf_router
except ImportError:
    from portfolio_api import router as pf_router
app.include_router(pf_router)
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
    log.error(f"Global exception [{request_id}] {request.method} {request.url.path}: {exc}\n{traceback.format_exc()}")
    return JSONResponse(status_code=500, content={
        "error": "Internal server error",
        "detail": "Internal server error. Check logs for details.",
        "request_id": request_id,
        "status": 500
    })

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
    "price": 60,       # 1 min
    "macro": 3600,     # 1 hour
    "news":  600,      # 5 min
    "history": 300,
}

def cache_get(table: str, key: str, ttl: int):
    conn = get_db()
    row = conn.execute(f"SELECT data, updated_at FROM {table} WHERE {'ticker' if table == 'price_cache' else 'key'} = ?", (key,)).fetchone()
    conn.close()
    if row and (time.time() - row["updated_at"]) < ttl:
        return json.loads(row["data"])
    return None

def cache_set(table: str, key: str, data):
    conn = get_db()
    key_col = "ticker" if table == "price_cache" else "key"
    conn.execute(
        f"INSERT OR REPLACE INTO {table} ({key_col}, data, updated_at) VALUES (?, ?, ?)",
        (key, json.dumps(data), time.time())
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
        price      = float(info.last_price) if hasattr(info, "last_price") else None

        if price is None and len(hist) > 0:
            price = float(hist["Close"].iloc[-1])

        change_pct = ((price - prev_close) / prev_close * 100) if price and prev_close else None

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
        raise HTTPException(status_code=503, detail=f"Could not fetch {ticker}: {e}")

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
        cache_set("price_cache", cache_key, result)
        return result
    except Exception as e:
        log.error(f"History fetch failed for {ticker}: {e}")
        raise HTTPException(status_code=503, detail=str(e))

def fetch_stock_detail(ticker: str) -> dict:
    cache_key = f"detail_{ticker}"
    cached = cache_get("price_cache", cache_key, CACHE_TTL["history"])
    if cached:
        return cached

    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        info = t.info  # info dict is cached, no timeout needed for it
        result = {
            "ticker": ticker,
            "name":       info.get("longName", ticker),
            "price":      info.get("currentPrice") or info.get("regularMarketPrice"),
            "change_pct": round(((info.get("currentPrice", 0) - info.get("previousClose", 1)) / info.get("previousClose", 1)) * 100, 2) if info.get("previousClose") else 0,
            "pe_ratio":   info.get("trailingPE"),
            "market_cap": info.get("marketCap"),
            "volume":     info.get("volume"),
            "avg_volume": info.get("averageVolume"),
            "52w_high":   info.get("fiftyTwoWeekHigh"),
            "52w_low":    info.get("fiftyTwoWeekLow"),
            "sector":     info.get("sector"),
            "industry":   info.get("industry"),
            "description":info.get("longBusinessSummary", "")[:400],
        }
        cache_set("price_cache", cache_key, result)
        return result
    except Exception as e:
        log.error(f"Detail fetch failed for {ticker}: {e}")
        raise HTTPException(status_code=503, detail=str(e))

# ── Macro Data (FRED) ─────────────────────────────────────────────────────────
FRED_SERIES = {
    "fed_rate":       "FEDFUNDS",
    "cpi_us":         "CPIAUCSL",
    "unemployment_us":"UNRATE",
    "gdp_us":         "A191RL1Q225SBEA",
}

EXTRA_FRED_SERIES = {
    "us2y": "DGS2",              # 2-year Treasury yield
    "spread_10y2y": "T10Y2Y",    # 10y-2y curve slope
    "cpi": "CPIAUCSL",           # CPI, all urban consumers
    "core_pce": "PCEPILFE",      # core PCE price index
    "breakeven_10y": "T10YIE",   # 10-year breakeven inflation
    "unemployment": "UNRATE",
    "payrolls": "PAYEMS",        # nonfarm payrolls, thousands
    "init_claims": "ICSA",       # initial jobless claims, weekly
    "indpro": "INDPRO",          # industrial production index
    "sentiment": "UMCSENT",      # U. Michigan consumer sentiment
    "vix": "VIXCLS",
    "hy_spread": "BAMLH0A0HYM2", # high-yield option-adjusted spread
    "dollar": "DTWEXBGS",        # broad trade-weighted dollar index
    "wti": "DCOILWTICO",
    "m2": "M2SL",
    "retail_sales": "RSXFS",
}


MACRO_FETCH_WORKERS = 6


def fetch_fred_series(series_id: str, limit: int = 24) -> list:
    import urllib.request
    import urllib.error
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                lines = r.read().decode().strip().split("\n")[1:]
            data = []
            for line in lines[-limit:]:
                parts = line.split(",")
                if len(parts) == 2 and parts[1].strip() not in ("", "."):
                    data.append({"date": parts[0].strip(), "value": float(parts[1].strip())})
            return data
        except (urllib.error.URLError, urllib.error.HTTPError, Exception) as e:
            if attempt < 2:
                log.warning(f"FRED fetch attempt {attempt + 1} failed for {series_id}: {e}, retrying...")
                time.sleep(2 ** attempt)
            else:
                log.error(f"FRED fetch failed for {series_id} after 3 attempts: {e}")
                return []

def fetch_boc_rate() -> dict:
    cached = cache_get("macro_cache", "boc_rate", CACHE_TTL["macro"])
    if cached:
        return cached
    try:
        url = "https://www.bankofcanada.ca/valet/observations/V39079/json?recent=1"
        with urllib.request.urlopen(url, timeout=15) as r:
            obs = json.loads(r.read().decode("utf-8"))["observations"][-1]
        result = {"date": obs["d"], "value": float(obs["V39079"]["v"])}
        cache_set("macro_cache", "boc_rate", result)
        return result
    except Exception as e:
        log.error(f"BoC rate fetch failed: {e}")
        return {}

def get_macro_data() -> dict:
    cached = cache_get("macro_cache", "all_macro", CACHE_TTL["macro"])
    if cached:
        return cached

    from concurrent.futures import ThreadPoolExecutor

    all_series = {**FRED_SERIES, **EXTRA_FRED_SERIES}
    with ThreadPoolExecutor(max_workers=MACRO_FETCH_WORKERS) as pool:
        fetched = dict(zip(all_series, pool.map(
            lambda sid: fetch_fred_series(sid, limit=24), all_series.values())))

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
    ("Yahoo Finance",      "https://finance.yahoo.com/news/rssindex"),
    ("Google — Markets",   "https://news.google.com/rss/search?q=stock+market&hl=en-US&gl=US&ceid=US:en"),
    ("Google — Economy",   "https://news.google.com/rss/search?q=economy+fed+rates&hl=en-US&gl=US&ceid=US:en"),
    ("Google — Crypto",    "https://news.google.com/rss/search?q=bitcoin+crypto&hl=en-US&gl=US&ceid=US:en"),
    ("Google — Canada",    "https://news.google.com/rss/search?q=tsx+bank+of+canada+economy&hl=en-CA&gl=CA&ceid=CA:en"),
]

def fetch_news(limit: int = 150) -> list:
    cached = cache_get("macro_cache", "news_feed", CACHE_TTL["news"])
    if cached:
        return cached

    import urllib.request
    import urllib.error
    import xml.etree.ElementTree as ET

    items = []
    for source, url in NEWS_FEEDS:
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    root = ET.fromstring(r.read())
                ns = ""
                for item in root.iter("item"):
                    title   = item.findtext("title", "").strip()
                    link    = item.findtext("link", "").strip()
                    pubdate = item.findtext("pubDate", "").strip()
                    # Google News puts actual source in <source> tag, fall back to feed source name
                    src_el  = item.find("source")
                    src     = src_el.text.strip() if src_el is not None and src_el.text else source
                    if title and link:
                        items.append({
                            "source": src,
                            "title": title,
                            "link": link,
                            "date": pubdate,
                        })
                break  # Success, move to next feed
            except (urllib.error.URLError, urllib.error.HTTPError, Exception) as e:
                if attempt < 1:
                    log.warning(f"RSS fetch attempt {attempt + 1} failed [{source}]: {e}, retrying...")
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
            msg = f"ALERT [{alert['ticker']}] {alert['condition']} {alert['threshold']} | price={ev['last_price']}"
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
        "database": "connected" if DB_PATH.exists() else "missing"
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
        yf.Ticker("AAPL").info  # Quick call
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

@app.get("/api/market/overview")
def market_overview():
    results = []
    labels = {"^GSPC": "S&P 500", "^IXIC": "NASDAQ", "XIU.TO": "TSX", "BTC-USD": "BTC/USD"}
    for ticker in WATCHLIST:
        try:
            q = fetch_quote(ticker)
            q["label"] = labels.get(ticker, ticker)
            results.append(q)
        except Exception:
            results.append({"ticker": ticker, "label": labels.get(ticker, ticker), "price": None, "change_pct": None})
    return {"data": results}

@app.get("/api/market/history/{ticker}")
def market_history(ticker: str, period: str = "1mo"):
    if period not in ("1d", "5d", "1mo", "3mo", "1y"):
        raise HTTPException(400, "Invalid period")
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
        raise HTTPException(503, str(e))

@app.get("/api/stock/{ticker}")
def stock_detail(ticker: str):
    return fetch_stock_detail(ticker.upper())

@app.get("/api/stock/{ticker}/history")
def stock_history(ticker: str, period: str = "3mo"):
    return {"ticker": ticker, "data": fetch_history(ticker.upper(), period)}

@app.get("/api/macro")
def macro_data():
    return get_macro_data()

@app.get("/api/news")
def news_feed(limit: int = 150):
    return {"items": fetch_news(limit)}

# Portfolio endpoints
@app.get("/api/portfolio")
def get_portfolio():
    conn = get_db()
    holdings = [dict(r) for r in conn.execute("SELECT * FROM portfolio").fetchall()]
    conn.close()

    enriched = []
    total_value = 0
    total_cost  = 0
    for h in holdings:
        try:
            q = fetch_quote(h["ticker"])
            price = q.get("price") or h["avg_cost"]
            value = price * h["shares"]
            cost  = h["avg_cost"] * h["shares"]
            pnl   = value - cost
            pnl_pct = (pnl / cost * 100) if cost else 0
            total_value += value
            total_cost  += cost
            enriched.append({
                **h,
                "current_price": price,
                "value": round(value, 2),
                "pnl": round(pnl, 2),
                "pnl_pct": round(pnl_pct, 2),
                "change_pct": q.get("change_pct", 0),
            })
        except Exception:
            enriched.append({**h, "current_price": None, "value": 0.0, "price_error": True, "pnl": 0, "pnl_pct": 0, "change_pct": 0})

    total_pnl = total_value - total_cost
    return {
        "holdings": enriched,
        "total_value": round(total_value, 2),
        "total_cost": round(total_cost, 2),
        "total_pnl": round(total_pnl, 2),
        "total_pnl_pct": round((total_pnl / total_cost * 100) if total_cost else 0, 2),
    }

@app.post("/api/portfolio")
def add_holding(ticker: str, shares: float, avg_cost: float):
    conn = get_db()
    conn.execute("INSERT INTO portfolio (ticker, shares, avg_cost) VALUES (?, ?, ?)",
                 (ticker.upper(), shares, avg_cost))
    conn.commit()
    conn.close()
    return {"status": "ok"}

@app.delete("/api/portfolio/{id}")
def delete_holding(id: int):
    conn = get_db()
    conn.execute("DELETE FROM portfolio WHERE id = ?", (id,))
    conn.commit()
    conn.close()
    return {"status": "ok"}

# Alert endpoints
@app.get("/api/alerts")
def get_alerts():
    conn = get_db()
    alerts = [dict(r) for r in conn.execute("SELECT * FROM alerts").fetchall()]
    conn.close()
    for a in alerts:
        a.update(ALERT_STATE.get(a["id"], {"state": "unchecked"}) if a.get("active") else {"state": "inactive"})
    return {"alerts": alerts}

@app.post("/api/alerts")
def add_alert(ticker: str, condition: str, threshold: float):
    if condition not in ("above", "below", "change_pct_above"):
        raise HTTPException(400, "Invalid condition")
    conn = get_db()
    conn.execute("INSERT INTO alerts (ticker, condition, threshold) VALUES (?, ?, ?)",
                 (ticker.upper(), condition, threshold))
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
    return {"status": "checked", "alerts": results,
            "triggered": [r for r in results if r["state"] == "triggered"]}

# Serve frontend
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "frontend" / "static")), name="static")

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
            data = await asyncio.to_thread(market_overview)  # blocking yfinance I/O off the loop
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


def lookup_cik(ticker: str) -> str | None:
    """Map any SEC-listed ticker to its 10-digit CIK. Cached on disk for 7 days."""
    global _CIK_MAP
    if _CIK_MAP is None:
        path = DATA_DIR / "sec_company_tickers.json"
        raw = None
        if path.exists() and time.time() - path.stat().st_mtime < 7 * 86400:
            raw = json.loads(path.read_text())
        else:
            try:
                req = urllib.request.Request("https://www.sec.gov/files/company_tickers.json", headers=SEC_HEADERS)
                with urllib.request.urlopen(req, timeout=15) as r:
                    raw = json.loads(r.read().decode("utf-8"))
                path.write_text(json.dumps(raw))
            except Exception as exc:
                log.warning(f"SEC ticker list fetch failed: {exc}")
                if path.exists():
                    raw = json.loads(path.read_text())
        _CIK_MAP = {v["ticker"].upper(): str(v["cik_str"]).zfill(10) for v in (raw or {}).values()}
    t = ticker.upper()
    return _CIK_MAP.get(t) or _CIK_MAP.get(t.replace(".", "-"))


def fetch_sec_historicals(ticker: str) -> dict:
    """
    Fetch annual historical financial data from SEC XBRL.

    Uses annual 10-K/FY observations and combines multiple valid
    XBRL concepts where necessary to maximize historical coverage.
    """

    cik = lookup_cik(ticker)

    if not cik:
        log.warning(f"No SEC CIK mapping for {ticker}")
        return {}

    try:
        facts = fetch_sec_company_facts(cik)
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
                    if (
                        year not in candidates
                        or filed > candidates[year]["filed"]
                    ):
                        candidates[year] = candidate

                except (TypeError, ValueError, KeyError):
                    continue

            return {
                year: data["value"]
                for year, data in candidates.items()
            }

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
        revenue = merge_fact_candidates([
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
            "Revenues",
            "SalesRevenueGoodsNet",
        ])

        # EBIT / operating income.
        ebit = merge_fact_candidates([
            "OperatingIncomeLoss",
        ])

        # Pretax income.
        pretax = merge_fact_candidates([
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxes",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesAndExtraordinaryItemsNoncontrollingInterest",
        ])

        # Tax expense.
        tax = merge_fact_candidates([
            "IncomeTaxExpenseBenefit",
        ])

        # D&A.
        #
        # Different issuers expose different concepts. In particular,
        # Microsoft may not provide the combined D&A concept under the
        # same tag used by Apple.
        da = merge_fact_candidates([
            "DepreciationDepletionAndAmortization",
            "DepreciationAndAmortization",
            "Depreciation",
        ])

        # CapEx.
        capex = merge_fact_candidates([
            "PaymentsToAcquirePropertyPlantAndEquipment",
        ])

        # Normalize CapEx to positive expenditure.
        capex = {
            year: abs(value)
            for year, value in capex.items()
        }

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
        log.warning(f"SEC historical fetch failed for {ticker}: {e}")
        return {}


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
    cache_key = f"dcf_v5_{ticker}"
    cached = cache_get("price_cache", cache_key, 3600)
    if cached:
        return cached

    try:
        import yfinance as yf

        t = yf.Ticker(ticker)
        info = t.info

        # SEC is the authoritative source for annual historical financials.
        # yfinance remains available for current market/balance-sheet data.
        sec_data = fetch_sec_historicals(ticker)

        if not sec_data:
            raise RuntimeError(
                f"No SEC historical financial data available for {ticker}"
            )

        revenue_s = sec_data.get("revenue", {})
        ebit_s    = sec_data.get("ebit", {})
        da_s      = sec_data.get("da", {})
        capex_s   = sec_data.get("capex", {})
        tax_s     = sec_data.get("tax", {})
        pretax_s  = sec_data.get("pretax", {})

        log.info(
            f"DCF using SEC historicals for {ticker}: "
            f"revenue={len(revenue_s)}, "
            f"ebit={len(ebit_s)}, "
            f"da={len(da_s)}, "
            f"capex={len(capex_s)}"
        )

    except Exception as e:
        log.error(f"DCF fetch failed for {ticker}: {e}")
        raise HTTPException(
            status_code=503,
            detail=f"Could not fetch DCF data for {ticker}: {e}"
        )

    # Total debt and cash for net debt.
    # These are current market/balance-sheet values from yfinance.
    total_debt = info.get("totalDebt", 0) or 0
    total_cash = info.get("totalCash", 0) or 0
    market_cap = info.get("marketCap") or None
    # Long-term marketable securities are cash-like too. yfinance totalCash leaves them out.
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
    current_price = (
        info.get("currentPrice")
        or info.get("regularMarketPrice")
    )
    # Never fall back to 1 share: per-share values would equal total equity value.
    shares = info.get("sharesOutstanding") or info.get("impliedSharesOutstanding")
    shares_source = "reported" if shares else None
    if not shares and market_cap and current_price:
        shares = market_cap / current_price
        shares_source = "market_cap / price"
    if not shares:
        shares = None
        shares_source = "unavailable"
    beta = info.get("beta") or 1.0
    currency = info.get("currency", "USD")

    # Revenue defines the historical DCF timeline.
    # Select the 10 most recent fiscal years for which revenue exists.
    all_years_chrono = sorted(
        [
            year
            for year, value in revenue_s.items()
            if value is not None
        ],
        key=lambda x: int(x)
    )[-10:]

    # Newest first for API/frontend display.
    all_years = list(reversed(all_years_chrono))

    log.info(
        f"DCF years for {ticker}: "
        f"chronological={all_years_chrono}"
    )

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

        ebit_margin = (
            ebit / rev * 100
            if rev and ebit
            else None
        )

        # Previous fiscal year in chronological order.
        prev_rev = (
            revenue_s.get(all_years_chrono[i - 1])
            if i > 0
            else None
        )

        rev_growth = (
            (rev - prev_rev) / abs(prev_rev) * 100
            if (
                rev is not None
                and prev_rev is not None
                and prev_rev != 0
            )
            else None
        )

        tax_rate = (
            tax / pretax * 100
            if (
                tax is not None
                and pretax is not None
                and pretax != 0
            )
            else None
        )

        capex_abs = abs(capex) if capex is not None else None

        # Missing tax rate falls back to 25%; a real 0% rate is kept. Like
        # /api/dcf/calculate, a loss year gets no tax credit.
        hist_tax = (tax_rate if tax_rate is not None else 25) / 100
        fcf = (
            ebit - max(ebit, 0.0) * hist_tax
            + (da or 0)
            - (capex_abs or 0)
        ) if ebit is not None else None

        fcf_margin = (
            fcf / rev * 100
            if fcf is not None and rev
            else None
        )

        da_pct = (
            da / rev * 100
            if da is not None and rev
            else None
        )

        capex_pct = (
            capex_abs / rev * 100
            if capex_abs is not None and rev
            else None
        )

        rows.append({
            "year": yr,
            "revenue": rev,
            "rev_growth": (
                round(rev_growth, 1)
                if rev_growth is not None
                else None
            ),
            "ebit": ebit,
            "ebit_margin": (
                round(ebit_margin, 1)
                if ebit_margin is not None
                else None
            ),
            "da": da,
            "da_pct": (
                round(da_pct, 1)
                if da_pct is not None
                else None
            ),
            "capex": capex_abs,
            "capex_pct": (
                round(capex_pct, 1)
                if capex_pct is not None
                else None
            ),
            "tax_rate": (
                round(tax_rate, 1)
                if tax_rate is not None
                else None
            ),
            "fcf": fcf,
            "fcf_margin": (
                round(fcf_margin, 1)
                if fcf_margin is not None
                else None
            ),
        })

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
        return (v[m] + v[m-1]) / 2 if len(v) % 2 == 0 else v[m]

    rev_growths  = [r["rev_growth"]  for r in chronological_rows]
    ebit_margins = [r["ebit_margin"] for r in chronological_rows]
    da_pcts      = [r["da_pct"]      for r in chronological_rows]
    capex_pcts   = [r["capex_pct"]   for r in chronological_rows]
    tax_rates    = [r["tax_rate"]    for r in chronological_rows]
    revenues     = [r["revenue"]     for r in chronological_rows]

    # risk-free rate from FRED (10Y treasury)
    try:
        rf_data = fetch_fred_series("DGS10", limit=1)
        rf_rate = rf_data[-1]["value"] if rf_data else 4.5
    except Exception:
        rf_rate = 4.5

    # Equity risk premium: Damodaran's implied premium for the S&P 500 (4.23% at the start of 2026, 4.28% on
    # 1 Aug 2026). A higher premium than the market implies makes nearly every stock look overvalued.
    erp   = 4.25
    # WACC = weighted cost of equity and after-tax cost of debt.
    ke = rf_rate + beta * erp
    kd = rf_rate + 1.0  # assumed credit spread over the risk-free rate
    tax_avg = avg(tax_rates)
    tax_w = (min(max(tax_avg, 0), 40) if tax_avg is not None else 21) / 100
    equity_value_mkt = market_cap or (info.get("currentPrice") or 0) * (info.get("sharesOutstanding") or 0)
    w_e = equity_value_mkt / (equity_value_mkt + total_debt) if (equity_value_mkt + total_debt) > 0 else 1.0
    wacc  = round(w_e * ke + (1 - w_e) * kd * (1 - tax_w), 2)

    # Historical revenue-growth assumption periods.
    # Use only years where both revenue and growth are available.
    valid_growth_rows = [
        r for r in chronological_rows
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
        for a, b in zip(full_years, full_years[1:])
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
    older_5_revenue  = (
        all_revenues_chrono[-11:-5]
        if len(all_revenues_chrono) >= 11
        else []
    )

    defaults = {
        "rev_growth_1_5": {
            "avg":    avg(recent_5_growth),
            "median": median(recent_5_growth),
            "cagr": calculate_cagr(recent_5_revenue, periods=5),
            "3y":     avg(recent_3_growth),
        },
        "rev_growth_6_10": {
            "avg":    avg(older_5_growth),
            "median": median(older_5_growth),
            "cagr":   calculate_cagr(older_5_revenue, periods=5),
            "3y":     avg(older_5_growth[-3:]),
        },
        "ebit_margin": {
            "avg":    avg(ebit_margins),
            "median": median(ebit_margins),
            "cagr":   None,
            "3y":     avg(ebit_margins[-3:]),
        },
        "da_pct": {
            "avg":    avg(da_pcts),
            "median": median(da_pcts),
            "cagr":   None,
            "3y":     avg(da_pcts[-3:]),
        },
        "capex_pct": {
            "avg":    avg(capex_pcts),
            "median": median(capex_pcts),
            "cagr":   None,
            "3y":     avg(capex_pcts[-3:]),
        },
        "tax_rate": {
            "avg":    avg(tax_rates),
            "median": median(tax_rates),
            "cagr":   None,
            "3y":     avg(tax_rates[-3:]),
        },
        "wacc":            wacc,
        "rf_rate":         rf_rate,
        "terminal_growth": 2.5,
    }

    # Years 6-10 fade halfway from the years 1-5 rate to terminal growth.
    # Old code took the older 5-year window, which rose above years 1-5.
    tgr_default = 2.5
    defaults["history_older_5yr_avg"] = avg(older_5_growth)
    for method in ("avg", "median", "cagr", "3y"):
        g1 = defaults["rev_growth_1_5"].get(method)
        defaults["rev_growth_6_10"][method] = round((g1 + tgr_default) / 2, 2) if g1 is not None else None
    defaults["erp"] = erp
    defaults["debt_spread"] = 1.0
    defaults["beta"] = beta
    defaults["wacc_detail"] = {
        "cost_of_equity": round(ke, 2),
        "cost_of_debt_pre_tax": round(kd, 2),
        "tax_rate": round(tax_w * 100, 2),
        "equity_weight": round(w_e, 4),
    }

    result = {
        "ticker":        ticker,
        "name":          info.get("longName", ticker),
        "current_price": current_price,
        "currency":      currency,
        "shares":        shares,
        "shares_source": shares_source,
        "net_debt":      total_debt - total_cash - liquid_investments,
        "market_cap":    equity_value_mkt,
        "total_debt":    total_debt,
        "liquid_investments": liquid_investments,
        "beta":          beta,
        "sector":        info.get("sector", ""),
        "rows":          rows,
        "defaults":      defaults,
    }
    cache_set("price_cache", cache_key, result)
    return result


@app.get("/api/dcf/{ticker}")
def dcf_historicals(ticker: str):
    try:
        return fetch_dcf_historicals(ticker.upper())
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"DCF endpoint error for {ticker}: {e}")
        raise HTTPException(
            status_code=503,
            detail=f"DCF data unavailable for {ticker}: {str(e)[:100]}"
        )


@app.post("/api/dcf/calculate")
async def dcf_calculate(request: Request):
    body = await request.json()
    try:
        shares = float(body["shares"])
        net_debt = float(body["net_debt"])
        current_price = float(body["current_price"])
        last_revenue = float(body["last_revenue"])
        a = body["assumptions"]
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(status_code=400, detail=f"missing or bad input: {e}")
    if shares <= 0:
        raise HTTPException(status_code=400, detail="shares must be positive")

    periods = int(a.get("periods", 10))
    if not 1 <= periods <= 10:
        raise HTTPException(status_code=400, detail="periods must be between 1 and 10")

    def pct(key, default):
        v = a.get(key)
        return float(default) / 100 if v in (None, "") else float(v) / 100

    # Growth: per-year list wins; otherwise years 1-5 and 6-10 use the two rates.
    g1 = pct("rev_growth_1_5", 5)
    g2 = pct("rev_growth_6_10", 4)
    if a.get("growth_by_year") and len(a["growth_by_year"]) >= periods:
        growth = [float(v) / 100 for v in a["growth_by_year"][:periods]]
    else:
        growth = [g1 if i < 5 else g2 for i in range(periods)]

    if a.get("margin_by_year") and len(a["margin_by_year"]) >= periods:
        margins = [float(v) / 100 for v in a["margin_by_year"][:periods]]
    else:
        margins = [pct("ebit_margin", 30)] * periods

    tax = pct("tax_rate", 21)
    da_pct = pct("da_pct", 3)
    cx_pct = pct("capex_pct", 3)
    nwc_pct = pct("nwc_pct", 0)
    tgr = pct("terminal_growth", 2.5)

    # WACC: manual override wins; otherwise CAPM cost of equity blended with after-tax debt.
    if a.get("wacc") not in (None, ""):
        wacc = float(a["wacc"]) / 100
        wacc_detail = {"source": "manual override"}
    else:
        rf = float(a.get("rf_rate", 4.5)) / 100
        beta = float(a.get("beta", 1.0))
        erp = float(a.get("erp", 5.5)) / 100
        spread = float(a.get("debt_spread", 1.0)) / 100
        mcap = float(a.get("market_cap") or 0)
        debt = float(a.get("total_debt") or 0)
        ke = rf + beta * erp
        kd_after_tax = (rf + spread) * (1 - tax)
        w_e = mcap / (mcap + debt) if (mcap + debt) > 0 else 1.0
        wacc = w_e * ke + (1 - w_e) * kd_after_tax
        wacc_detail = {
            "source": "CAPM with debt weight",
            "risk_free_pct": round(rf * 100, 2),
            "cost_of_equity_pct": round(ke * 100, 2),
            "cost_of_debt_after_tax_pct": round(kd_after_tax * 100, 2),
            "equity_weight_pct": round(w_e * 100, 1),
        }

    # Project free cash flow year by year.
    fcfs, revs, table = [], [], []
    rev = last_revenue
    for i in range(periods):
        prev = rev
        rev = rev * (1 + growth[i])
        ebit = rev * margins[i]
        nopat = ebit - max(ebit, 0.0) * tax  # no tax credit on losses
        da = rev * da_pct
        capex = rev * cx_pct
        nwc_change = nwc_pct * (rev - prev)
        fcf = nopat + da - capex - nwc_change
        fcfs.append(fcf)
        revs.append(rev)
        table.append({
            "year": i + 1,
            "growth_pct": round(growth[i] * 100, 2),
            "margin_pct": round(margins[i] * 100, 2),
            "revenue": round(rev),
            "nopat": round(nopat),
            "fcf": round(fcf),
        })

    warnings = []
    if wacc <= tgr:
        # Refuse rather than return a value with the terminal value silently set to zero.
        raise HTTPException(status_code=400, detail="WACC must be greater than terminal growth.")
    tv = fcfs[-1] * (1 + tgr) / (wacc - tgr)
    if wacc - tgr < 0.03:
        warnings.append("WACC is less than 3 points above terminal growth. Small changes swing the value a lot.")

    pv_fcfs = [fcf / (1 + wacc) ** i for i, fcf in enumerate(fcfs, 1)]
    pv_tv = tv / (1 + wacc) ** periods
    enterprise_value = sum(pv_fcfs) + pv_tv
    equity_value = enterprise_value - net_debt
    intrinsic_value = equity_value / shares
    upside = ((intrinsic_value - current_price) / current_price * 100) if current_price else 0
    tv_share = (pv_tv / enterprise_value * 100) if enterprise_value > 0 else None
    if tv_share is not None and tv_share > 75:
        warnings.append(f"Terminal value is {tv_share:.0f}% of enterprise value. Most of the answer depends on years after the forecast.")
    if any(m > 0.5 for m in margins):
        warnings.append("A margin above 50% was entered. Check it is intended.")

    if upside > 20:
        signal = "UNDERVALUED"
    elif upside < -20:
        signal = "OVERVALUED"
    else:
        signal = "FAIR VALUE"

    wacc_pct = wacc * 100
    tgr_pct = tgr * 100
    # Compute on the unrounded rates so the centre cell equals the headline
    # value; round only the labels.
    wacc_steps = [wacc_pct + x * 0.5 for x in range(-2, 3)]
    tgr_steps = [tgr_pct + x * 0.5 for x in range(-2, 3)]
    wacc_range = [round(w, 2) for w in wacc_steps]
    tgr_range = [round(t, 2) for t in tgr_steps]
    sensitivity = []
    for w, w_label in zip(wacc_steps, wacc_range):
        row_s = []
        for tg in tgr_steps:
            w_, tg_ = w / 100, tg / 100
            if w_ <= tg_:
                row_s.append(None)
                continue
            tv_s = fcfs[-1] * (1 + tg_) / (w_ - tg_)
            pv_s = sum(fcf / (1 + w_) ** i for i, fcf in enumerate(fcfs, 1))
            row_s.append(round(((pv_s + tv_s / (1 + w_) ** periods) - net_debt) / shares, 2))
        sensitivity.append({"wacc": w_label, "values": row_s})

    return {
        "intrinsic_value": round(intrinsic_value, 2),
        "equity_value": round(equity_value, 0),
        "enterprise_value": round(enterprise_value, 0),
        "pv_fcfs": round(sum(pv_fcfs), 0),
        "pv_tv": round(pv_tv, 0),
        "terminal_share_pct": round(tv_share, 1) if tv_share is not None else None,
        "upside": round(upside, 1),
        "signal": signal,
        "margin_of_safety": round(upside, 1),
        "wacc_used_pct": round(wacc_pct, 2),
        "wacc_detail": wacc_detail,
        "fcf_table": table,
        "projected_fcfs": [round(f, 0) for f in fcfs],
        "projected_revs": [round(r, 0) for r in revs],
        "sensitivity": sensitivity,
        "wacc_range": wacc_range,
        "tgr_range": tgr_range,
        "warnings": warnings,
    }


@app.get("/api/news/search")
def news_search(q: str, limit: int = 40):
    import urllib.request
    import urllib.error
    import xml.etree.ElementTree as ET

    url = (
        "https://news.google.com/rss/search?"
        f"q={urllib.parse.quote(q)}&hl=en-US&gl=US&ceid=US:en"
    )

    items = []

    for attempt in range(2):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0"}
            )

            with urllib.request.urlopen(req, timeout=8) as r:
                root = ET.fromstring(r.read())

            for item in root.iter("item"):
                title   = item.findtext("title", "").strip()
                link    = item.findtext("link", "").strip()
                pubdate = item.findtext("pubDate", "").strip()
                source  = item.findtext(
                    "source",
                    "Google News"
                ).strip()

                if title and link:
                    items.append({
                        "source": source,
                        "title": title,
                        "link": link,
                        "date": pubdate
                    })

            break  # Success

        except (
            urllib.error.URLError,
            urllib.error.HTTPError,
            Exception
        ) as e:
            if attempt < 1:
                log.warning(
                    f"News search attempt {attempt + 1} failed: "
                    f"{e}, retrying..."
                )
                time.sleep(1)
            else:
                log.error(
                    f"News search failed after retries: {e}"
                )

    return {"items": items[:limit]}


@app.options("/{full_path:path}")
async def preflight_handler(full_path: str):
    """Handle CORS preflight requests."""
    return {"status": "ok"}


@app.get("/{full_path:path}")
def serve_frontend(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"error": "Not found", "path": f"/{full_path}", "status": 404})
    index = BASE_DIR / "frontend" / "index.html"

    if index.exists():
        return FileResponse(str(index), headers={"Cache-Control": "no-cache"})  # new deploys show at once

    return {"error": "Frontend not found"}


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8080,
        reload=False
    )