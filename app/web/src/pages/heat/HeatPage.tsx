// HEAT: S&P 500 heatmap (treemap). Consumes the general market-data endpoints:
//   GET /api/market/indices/sp500/constituents   (sector, name, yahoo symbol)
//   GET /api/market/quotes?symbols=...           (last, previous close, market cap, chg %)
// Filtering, sizing and grouping happen here; no financial maths beyond the % change the API returns.
// Period changes (1D, 1W, 1M) come from batched daily closes; the API computes them.
import { useContext, useMemo, useState } from "react";

import type { PageProps } from "../../codes/registry";
import { moneyAbbr, pctChg, price } from "../../format";
import { plotNumber } from "../../charts/geometry";
import { ShellContext } from "../../shell/context";
import { cssVar } from "../../theme/tokens";
import { useLoaded } from "../shared/apiData";
import { colourFor, groupedSquarify, type LayoutItem } from "./heatLayout";

export interface ConstituentRow {
  symbol: string;
  yahoo_symbol: string;
  name: string;
  sector: string | null;
}

/** PROPOSED: the market-data constituents body is not in schema.gen.ts yet. */
interface ConstituentsBody {
  status: string;
  value: { index: string; count: number; constituents: ConstituentRow[] };
}

/** PROPOSED: the quotes body is not in schema.gen.ts yet. Decimal values arrive as strings. */
interface QuoteRow {
  symbol: string;
  status: "ok" | "warming_up";
  last?: string | null;
  previous_close?: string | null;
  chg_pct?: string | null;
  period?: string;
  market_cap?: string | null;
  currency?: string | null;
  source?: string;
  as_of?: string | null;
}
interface QuotesBody {
  status: string;
  reason?: string | null;
  value: { rows: QuoteRow[] };
  source: string;
}

type SizeMode = "cap" | "equal";
type Period = "1D" | "1W" | "1M";
const PERIOD_LABEL: Record<Period, string> = { "1D": "1 day", "1W": "1 week", "1M": "1 month" };
const UNSET_SECTOR = "Unclassified";
const BOX = 1000;


export function HeatPage(props: Partial<PageProps> & { embedded?: boolean } = {}) {
  void props;
  const shell = useContext(ShellContext);
  const [sector, setSector] = useState<string>("ALL");
  const [query, setQuery] = useState("");
  const [size, setSize] = useState<SizeMode>("cap");
  const [period, setPeriod] = useState<Period>("1D");
  const [grouped, setGrouped] = useState(true);
  const [picked, setPicked] = useState<string | null>(null);

  const cons = useLoaded<ConstituentsBody>(
    ["heat", "sp500", "constituents"],
    "/api/market/indices/sp500/constituents",
    60 * 60 * 1000,
    15_000,
  );
  const constituents = cons.data?.kind === "ok" ? cons.data.data.value.constituents : null;
  const symbols = constituents?.map((c) => c.yahoo_symbol).join(",") ?? "";

  const quotes = useLoaded<QuotesBody>(
    ["heat", "sp500", "quotes", symbols, period],
    constituents ? `/api/market/quotes?symbols=${encodeURIComponent(symbols)}&period=${period}` : null,
    20_000,
    20_000,
  );
  const rowsBySymbol = useMemo(() => {
    const m = new Map<string, QuoteRow>();
    if (quotes.data?.kind === "ok") for (const r of quotes.data.data.value.rows) m.set(r.symbol, r);
    return m;
  }, [quotes.data]);

  const sectors = useMemo(() => {
    const s = new Set<string>();
    for (const c of constituents ?? []) s.add(c.sector ?? UNSET_SECTOR);
    return [...s].sort();
  }, [constituents]);

  const shown = useMemo(() => {
    const q = query.trim().toUpperCase();
    return (constituents ?? []).filter((c) => {
      if (sector !== "ALL" && (c.sector ?? UNSET_SECTOR) !== sector) return false;
      if (q && !c.symbol.toUpperCase().includes(q) && !c.name.toUpperCase().includes(q)) return false;
      return true;
    });
  }, [constituents, sector, query]);

  const layout = useMemo(() => {
    const value = (c: ConstituentRow): number => {
      if (size === "equal") return 1;
      return plotNumber(rowsBySymbol.get(c.yahoo_symbol)?.market_cap ?? undefined) ?? 0;
    };
    const bucket = new Map<string, LayoutItem[]>();
    for (const c of shown) {
      const key = grouped ? (c.sector ?? UNSET_SECTOR) : "ALL";
      const items = bucket.get(key) ?? [];
      items.push({ id: c.symbol, weight: value(c) });
      bucket.set(key, items);
    }
    const groups = [...bucket].map(([key, items]) => ({ key, items }));
    return groupedSquarify(groups, { x: 0, y: 0, w: BOX, h: BOX });
  }, [shown, rowsBySymbol, size, grouped]);

  const byId = useMemo(() => new Map((constituents ?? []).map((c) => [c.symbol, c])), [constituents]);
  const pending = [...rowsBySymbol.values()].filter((r) => r.status === "warming_up").length;
  const pick = picked ? byId.get(picked) : undefined;
  const pickedQuote = pick ? rowsBySymbol.get(pick.yahoo_symbol) : undefined;

  if (cons.data?.kind === "unavailable") {
    return <Notice text={`S&P 500 constituents unavailable: ${cons.data.reason}`} />;
  }
  if (cons.data === undefined) return <Notice text="Loading S&P 500 constituents…" />;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6, height: "100%", fontFamily: "inherit" }}>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", fontSize: 12 }}>
        <span style={{ color: cssVar("text.label") }}>HEAT S&amp;P 500 · {PERIOD_LABEL[period]} change</span>
        <label>
          Period{" "}
          <select value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
            <option value="1D">1D</option>
            <option value="1W">1W</option>
            <option value="1M">1M</option>
          </select>
        </label>
        <label>
          Sector{" "}
          <select value={sector} onChange={(e) => setSector(e.target.value)}>
            <option value="ALL">All</option>
            {sectors.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <label>
          Search{" "}
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="symbol or name" size={14} />
        </label>
        <label>
          Size{" "}
          <select value={size} onChange={(e) => setSize(e.target.value as SizeMode)}>
            <option value="cap">Market cap</option>
            <option value="equal">Equal</option>
          </select>
        </label>
        <label>
          <input type="checkbox" checked={grouped} onChange={(e) => setGrouped(e.target.checked)} /> Group by sector
        </label>
        <span style={{ color: cssVar("text.action") }}>
          {shown.length} of {constituents?.length ?? 0}
          {pending > 0 ? ` · ${pending} quotes loading` : ""}
        </span>
      </div>

      {quotes.data?.kind === "unavailable" && (
        <Notice text={`Quotes unavailable: ${quotes.data.reason}`} />
      )}

      <div
        style={{
          position: "relative",
          flex: 1,
          minHeight: props.embedded ? 420 : "max(420px, calc(100vh - 170px))",
          background: cssVar("bg.base"),
          border: `1px solid ${cssVar("border.divider")}`,
        }}
      >
        {grouped &&
          layout.groups.map((g) => (
            <div
              key={`grp-${g.id}`}
              style={{
                position: "absolute",
                left: `${(g.x / BOX) * 100}%`,
                top: `${(g.y / BOX) * 100}%`,
                width: `${(g.w / BOX) * 100}%`,
                height: `${(g.h / BOX) * 100}%`,
                border: `1px solid ${cssVar("border.divider")}`,
                boxSizing: "border-box",
                pointerEvents: "none",
                // Item tiles fill the group rect and paint over its edge; lift the group outline above them.
                zIndex: 1,
              }}
            >
              <span
                style={{
                  position: "absolute",
                  top: 0,
                  left: 2,
                  padding: "0 3px",
                  fontSize: 10,
                  lineHeight: "12px",
                  background: cssVar("bg.base"),
                  color: cssVar("text.label"),
                  whiteSpace: "nowrap",
                }}
              >
                {g.id}
              </span>
            </div>
          ))}
        {layout.items.map((r) => {
          const c = byId.get(r.id);
          const q = c ? rowsBySymbol.get(c.yahoo_symbol) : undefined;
          const chg = plotNumber(q?.chg_pct ?? undefined) ?? null;
          return (
            <button
              key={r.id}
              type="button"
              onClick={() => setPicked(r.id)}
              onDoubleClick={() => shell?.run(`${r.id} VAL`)}
              title={c ? `${c.symbol} ${c.name} (double-click for VAL)` : r.id}
              style={{
                position: "absolute",
                left: `${(r.x / BOX) * 100}%`,
                top: `${(r.y / BOX) * 100}%`,
                width: `${(r.w / BOX) * 100}%`,
                height: `${(r.h / BOX) * 100}%`,
                background: colourFor(chg),
                color: cssVar("text.value"),
                border: `1px solid ${cssVar("bg.base")}`,
                padding: 2,
                fontSize: 11,
                textAlign: "left",
                overflow: "hidden",
                cursor: "pointer",
              }}
            >
              <div style={{ fontWeight: 700 }}>{r.id}</div>
              <div>{q?.chg_pct != null ? pctChg(q.chg_pct) : q?.status === "warming_up" ? "…" : "n/a"}</div>
            </button>
          );
        })}
      </div>

      <div style={{ fontSize: 12, minHeight: 36, color: cssVar("text.secondary"), display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        {pick ? (
          <>
            <span>
              <strong>{pick.symbol}</strong> {pick.name} · {pick.sector ?? UNSET_SECTOR} · last{" "}
              {pickedQuote?.last != null ? price(pickedQuote.last) : "n/a"} {pickedQuote?.currency ?? ""} · mkt cap{" "}
              {pickedQuote?.market_cap != null ? moneyAbbr(pickedQuote.market_cap) : "n/a"} ·{" "}
              {pickedQuote?.source ?? "source n/a"} (delayed, unofficial)
            </span>
            <button type="button" onClick={() => shell?.run(`${pick.symbol} VAL`)} style={{ cursor: "pointer" }}>
              Open {pick.symbol} VAL
            </button>
            <button type="button" onClick={() => shell?.run(`${pick.symbol} GP`)} style={{ cursor: "pointer" }}>
              Open {pick.symbol} GP
            </button>
          </>
        ) : (
          <span style={{ color: cssVar("text.muted") }}>Click a tile for details or double-click to open VAL. Source: Wikipedia constituents; yfinance prices (delayed).</span>
        )}
      </div>
    </div>
  );
}

function Notice({ text }: { text: string }) {
  return <div style={{ padding: 12, color: cssVar("text.label"), fontSize: 13 }}>{text}</div>;
}

export default HeatPage;
