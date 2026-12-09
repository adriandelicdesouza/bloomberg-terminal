"""Portfolio tool v2 engine: average-cost trade ledger, holdings, summary and
reconciliation checks.

Pure functions, no I/O. Mirrors the logic of the Portfolio tool v2 workbook (Trades,
Holdings, Portfolio, tStrat).
"""

from __future__ import annotations

from collections import defaultdict


def run_ledger(trades: list[dict], capital: float) -> dict:
    """Apply trades in date order (stable) with average-cost accounting.

    Invalid trades are flagged and not applied. Returns rows, positions, cash, realized
    totals.
    """
    order = sorted(range(len(trades)), key=lambda i: (str(trades[i]["date"]), i))
    pos: dict[str, list[float]] = {}  # ticker -> [shares, cost]
    realized_by: dict[str, float] = defaultdict(float)
    cash = float(capital)
    rows = []
    for i in order:
        tr = trades[i]
        tk = str(tr.get("ticker") or "").strip().upper()
        act = str(tr.get("action") or "").strip().upper()
        qty = float(tr.get("quantity") or 0)
        # The ledger runs in USD. A fill with a recorded currency carries its USD price;
        # older fills
        # without one are taken as USD (#24).
        px = float(tr.get("fill_price_usd") or tr.get("fill_price") or 0)
        shares, cost = pos.get(tk, [0.0, 0.0])
        note = "OK"
        if not tk:
            note = "INVALID - Missing Ticker"
        elif act not in ("BUY", "SELL"):
            note = "INVALID - Bad Action"
        elif qty <= 0:
            note = "INVALID - Bad Quantity"
        elif px <= 0:
            note = "INVALID - Bad Price"
        elif act == "SELL" and qty > shares + 1e-9:
            note = "INVALID - Insufficient Shares"
        realized = 0.0
        change = 0.0
        if note == "OK":
            if act == "BUY":
                shares += qty
                cost += qty * px
                cash -= qty * px
                change = qty
            else:
                avg = cost / shares if shares else 0.0
                realized = (px - avg) * qty
                cost -= avg * qty
                shares -= qty
                cash += qty * px
                change = -qty
                if shares < 1e-9:
                    shares, cost = 0.0, 0.0
            pos[tk] = [shares, cost]
            realized_by[tk] += realized
        rows.append(
            {
                "id": tr.get("id"),
                "date": str(tr["date"]),
                "ticker": tk,
                "action": act,
                "quantity": qty,
                "fill_price": px,
                "share_change": change,
                "shares_after": shares,
                "cost_basis_after": cost,
                "realized": realized,
                "validation": note,
                "notional": qty * px if act == "BUY" else -qty * px,
                "price_source": tr.get("price_source", "manual"),
                "currency": tr.get("currency"),
                "fill_price_local": tr.get("fill_price"),
                "fx_usd": tr.get("fx_usd"),
            }
        )
    invested = sum(
        r["quantity"] * r["fill_price"]
        for r in rows
        if r["validation"] == "OK" and r["action"] == "BUY"
    )
    return {
        "rows": rows,
        "positions": {k: v for k, v in pos.items() if v[0] > 1e-9},
        "cash": cash,
        "invested_total": invested,
        "realized_by": dict(realized_by),
        "realized_total": sum(realized_by.values()),
    }


def build_holdings(
    ledger: dict, prices: dict, info: dict, groups: dict, targets: dict
) -> list[dict]:
    pos = ledger["positions"]
    mv_total = 0.0
    cost_total = 0.0
    for tk, (sh, cost) in pos.items():
        px = prices.get(tk) or (cost / sh if sh else 0.0)
        mv_total += sh * px
        cost_total += cost
    out = []
    for tk, (sh, cost) in sorted(pos.items()):
        live = prices.get(tk)
        px = live if live else (cost / sh if sh else 0.0)
        avg = cost / sh if sh else 0.0
        mv = sh * px
        inf = info.get(tk) or {}
        street = inf.get("target")
        tfs = targets.get(tk)
        outst = inf.get("shares_out")
        realized = ledger["realized_by"].get(tk, 0.0)
        out.append(
            {
                "ticker": tk,
                "group": groups.get(tk, "Unassigned"),
                "industry": inf.get("industry"),
                "weight": mv / mv_total if mv_total else 0.0,
                "shares": sh,
                "avg_cost": avg,
                "price": px,
                "priced": bool(live),
                "ret": px / avg - 1 if avg else 0.0,
                "mv": mv,
                "shares_out": outst,
                "own_per_b": sh / outst * 1e9 if outst else None,
                "cost": cost,
                "cost_pct": cost / cost_total if cost_total else 0.0,
                "street_target": street,
                "street_upside": street / px - 1 if street and px else None,
                "tfs_target": tfs,
                "tfs_upside": tfs / px - 1 if tfs and px else None,
                "realized": realized,
                "unrealized": mv - cost,
                "total": realized + mv - cost,
            }
        )
    return out


def summarize(ledger: dict, holdings: list[dict], capital: float) -> dict:
    cash = ledger["cash"]
    mv = sum(h["mv"] for h in holdings)
    cost = sum(h["cost"] for h in holdings)
    value = cash + mv
    gain = value - capital
    unreal = sum(h["unrealized"] for h in holdings)
    # Return on invested capital: total gain (realized + unrealized) over the cumulative
    # cost of every buy. Open-position cost alone would leave closed positions' cost out
    # of the denominator while their realized gains sit in the numerator.
    invested = ledger.get("invested_total", 0.0)
    return {
        "initial_capital": capital,
        "cash": cash,
        "holdings_mv": mv,
        "value": value,
        "gain": gain,
        "total_return": value / capital - 1 if capital else 0.0,
        "cash_pct": cash / value if value else 0.0,
        "invested_pct": mv / value if value else 0.0,
        "cost_basis": cost,
        "unrealized": unreal,
        "realized": ledger["realized_total"],
        "invested_total": invested,
        "return_on_cost": gain / invested if invested else 0.0,
        "gross_exposure": mv / capital if capital else 0.0,
        "largest_position": max((h["weight"] for h in holdings), default=0.0),
        "n_holdings": len(holdings),
    }


def dashboard(holdings: list[dict]) -> dict:
    top = sorted(holdings, key=lambda h: -h["weight"])[:10]
    other = 1 - sum(h["weight"] for h in top)
    groups: dict[str, dict] = {}
    for h in holdings:
        g = groups.setdefault(
            h["group"],
            {
                "group": h["group"],
                "weight": 0.0,
                "mv": 0.0,
                "cost": 0.0,
                "n": 0,
                "rets": [],
            },
        )
        g["weight"] += h["weight"]
        g["mv"] += h["mv"]
        g["cost"] += h["cost"]
        g["n"] += 1
        g["rets"].append(h["ret"])
    glist = [
        {
            "group": g["group"],
            "weight": g["weight"],
            "n": g["n"],
            "avg_return": sum(g["rets"]) / len(g["rets"]),
            "return": g["mv"] / g["cost"] - 1 if g["cost"] else 0.0,
        }
        for g in groups.values()
    ]
    glist.sort(key=lambda g: -g["weight"])
    return {
        "top": [
            {"ticker": h["ticker"], "weight": h["weight"], "ret": h["ret"]} for h in top
        ],
        "other": max(other, 0.0),
        "groups": glist,
    }


def checks(
    ledger: dict, holdings: list[dict], s: dict, dash: dict, capital: float
) -> list[dict]:
    rows = [r for r in ledger["rows"] if not r["validation"].startswith("INVALID")]
    buys = sum(r["quantity"] * r["fill_price"] for r in rows if r["action"] == "BUY")
    sells = sum(r["quantity"] * r["fill_price"] for r in rows if r["action"] == "SELL")
    net_sh: dict[str, float] = defaultdict(float)
    for r in rows:
        net_sh[r["ticker"]] += r["share_change"]
    open_names = {k for k, v in net_sh.items() if v > 1e-9}
    out = []

    def add(name, ok, detail=""):
        out.append({"name": name, "ok": bool(ok), "detail": detail})

    add(
        "Gain/Loss reconciliation",
        round(s["unrealized"] + s["realized"], 2) == round(s["gain"], 2),
        "unrealized + realized = value - capital",
    )
    add(
        "Position reconciliation",
        abs(sum(h["shares"] for h in holdings) - sum(net_sh.values())) < 1e-6,
        "sum of shares = buys - sells",
    )
    add(
        "Cost basis reconciliation",
        abs(s["cost_basis"] - (buys - sells + s["realized"])) < 0.01,
        "cost = buys - sells + realized",
    )
    add(
        "Market value reconciliation",
        abs(s["holdings_mv"] - sum(h["shares"] * h["price"] for h in holdings)) < 0.01,
    )
    add(
        "Unrealized P&L reconciliation",
        abs(s["unrealized"] - (s["holdings_mv"] - s["cost_basis"])) < 0.01,
    )
    add(
        "Portfolio value reconciliation",
        abs(s["value"] - (s["cash"] + s["holdings_mv"])) < 0.01,
    )
    add(
        "Cash reconciliation",
        abs(s["cash"] - (capital - buys + sells)) < 0.01,
        "cash = capital - buys + sells",
    )
    add(
        "Trade status",
        all(not r["validation"].startswith("INVALID") for r in ledger["rows"]),
        "no invalid trades",
    )
    add("Cash balance validity", s["cash"] >= -0.005)
    add("Negative position check", all(h["shares"] >= 0 for h in holdings))
    add("Cost basis validity", all(h["cost"] >= 0 for h in holdings))
    add("Market value validity", all(h["mv"] >= 0 for h in holdings))
    add("Price validity", all(h["price"] > 0 for h in holdings))
    add("Average cost validity", all(h["avg_cost"] > 0 for h in holdings))
    add(
        "Position weight reconciliation",
        not holdings or abs(sum(h["weight"] for h in holdings) - 1) < 1e-4,
    )
    add(
        "Total return reconciliation",
        abs(s["total_return"] - s["gain"] / capital) < 1e-4,
    )
    add("Cash % + invested %", abs(s["cash_pct"] + s["invested_pct"] - 1) < 1e-4)
    add(
        "Return on cost reconciliation",
        buys == 0 or abs(s["return_on_cost"] - s["gain"] / buys) < 1e-4,
        "gain / cumulative buy cost",
    )
    add(
        "Gross exposure reconciliation",
        abs(s["gross_exposure"] - s["holdings_mv"] / capital) < 1e-4,
    )
    add(
        "Largest position reconciliation",
        not holdings
        or abs(s["largest_position"] - max(h["weight"] for h in holdings)) < 1e-9,
    )
    add("Holdings count reconciliation", s["n_holdings"] == len(open_names))
    add(
        "Allocation reconciliation",
        not holdings
        or abs(sum(x["weight"] for x in dash["top"]) + dash["other"] - 1) < 1e-4,
    )
    add(
        "Live price coverage",
        all(h["priced"] for h in holdings),
        "every holding has a live price",
    )
    return out
