// Chrome above the tabs (#118): title bar, subtitle and the two strips. Every value comes from the API as
// a Val and is shown with its state. No financial arithmetic here: formatting only.
import { missingVal } from "../pages/shared/data";
import type { Val } from "../api/val";
import { ValueCell } from "../design/ValueCell";
import { quoteTime, type Delay } from "../format/dates";
import { fxRate, money, price, pctChg, qty, ratePct } from "../format/numbers";
import { cssVar } from "../theme/tokens";
import { TradingSessions } from "./TradingSessions";

export interface TitleBarProps {
  context: string;
  fn: string;
  onBack: () => void;
  onExport: () => void;
  onSettings: () => void;
  exportAvailable: boolean;
}

/** TitleBar: context block, ◀ 94) Back, 95) Export, 96) Settings, and the function block as the page h1. */
export function TitleBar({ context, fn, onBack, onExport, onSettings, exportAvailable }: TitleBarProps) {
  const btn = { background: "transparent", border: 0, font: "inherit", cursor: "pointer", padding: "2px 8px" } as const;
  return (
    <header style={{ display: "flex", alignItems: "center", gap: "8px", background: cssVar("bg.titleBar"), fontSize: "14px" }}>
      <span style={{ background: cssVar("bg.contextBlock"), color: cssVar("text.onAmber"), fontWeight: 700, padding: "2px 10px" }}>{context}</span>
      <button type="button" data-cmd="94" onClick={onBack} style={{ ...btn, color: cssVar("text.secondary") }}>
        ◀ 94) Back
      </button>
      <button type="button" data-cmd="95" onClick={onExport} disabled={!exportAvailable} style={{ ...btn, color: cssVar("text.action") }}>
        95) Export
      </button>
      <button type="button" data-cmd="96" onClick={onSettings} style={{ ...btn, color: cssVar("text.action") }}>
        96) Settings
      </button>
      <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: "8px" }}>
        <TradingSessions />
        <h1
          style={{
            background: cssVar("bg.functionBlock"),
            color: cssVar("text.onFunction"),
            fontWeight: 700,
            fontSize: "14px",
            minWidth: "220px",
            textAlign: "right",
            padding: "2px 10px",
            margin: 0,
          }}
        >
          {fn}
        </h1>
      </div>
    </header>
  );
}

export function Subtitle({ text, resolving = false }: { text: string; resolving?: boolean }) {
  return (
    <div style={{ color: cssVar("text.onAmber"), background: cssVar("bg.contextBlock"), fontWeight: 700, fontSize: "13px", padding: "1px 8px" }}>
      {text}
      {resolving && <span style={{ color: cssVar("text.muted"), fontWeight: 400 }}> [resolving…]</span>}
    </div>
  );
}

export interface QuoteData {
  last: string;
  change: string;
  at: string;
  delay: Delay;
  bid: string | null;
  ask: string | null;
  bidVenue?: string;
  askVenue?: string;
  bidSize?: string | null;
  askSize?: string | null;
  volume: string | null;
  open: string | null;
  high: string | null;
  low: string | null;
  valueTraded: string | null;
}

/**
 * Maps the API's quote response (snake_case, no change or day range) to the strip's
 * QuoteData. Fields the API does not supply are null, and the strip shows them as n/a.
 */
export function quoteFromApi(raw: unknown): Val<QuoteData> | undefined {
  if (raw === undefined || raw === null) return undefined;
  const r = raw as { status?: string; value?: unknown; reason?: string; as_of?: string | null; source?: string | null };
  if (r.value === null || r.value === undefined) {
    return { status: "unavailable", reason: r.reason ?? "no data" } as Val<QuoteData>;
  }
  const s = r.value as Record<string, string | null | undefined>;
  const value: QuoteData = {
    last: s.last ?? "",
    change: s.change ?? "",
    at: r.as_of ?? "",
    delay: "delayed",
    bid: s.bid ?? null,
    ask: s.ask ?? null,
    bidSize: s.bid_size ?? null,
    askSize: s.ask_size ?? null,
    volume: s.volume ?? null,
    open: s.open ?? null,
    high: s.high ?? null,
    low: s.low ?? null,
    valueTraded: s.value_traded ?? null,
  };
  return { status: "ok", value, source: r.source ?? "", as_of: r.as_of ?? "" } as Val<QuoteData>;
}

export interface QuoteStripProps {
  ticker: string;
  exchange: string;
  currency: string;
  /** undefined while loading. */
  quote?: Val<QuoteData>;
}

const NA = "n/a";
const orNA = (s: string | null, f: (x: string) => string) => (s === null ? NA : f(s));

/** QuoteStrip: two lines. Quotes are delayed or end-of-day and say so; never labelled real-time. */
export function QuoteStrip({ ticker, exchange, currency, quote }: QuoteStripProps) {
  const head = (
    <span style={{ fontSize: "17px", fontWeight: 700 }}>
      {ticker} {exchange} <span style={{ color: cssVar("text.label") }}>{currency}</span>
    </span>
  );
  if (quote === undefined) {
    return (
      <section aria-label="Quote" style={{ padding: "2px 8px", color: cssVar("text.label") }}>
        <div>{head}</div>
        <div style={{ fontSize: "14px" }}>At Vol O H L Val</div>
      </section>
    );
  }
  if (!("value" in quote) || quote.value === null) {
    return (
      <section aria-label="Quote" style={{ padding: "2px 8px" }}>
        <div>
          {head} <span style={{ color: cssVar("text.label") }}>{NA}</span> <span style={{ color: cssVar("text.label") }}>{NA}</span>
        </div>
        <div style={{ fontSize: "14px" }}>
          <span style={{ color: cssVar("text.warning") }}>{"reason" in quote ? quote.reason : "no data"}</span>{" "}
          <span style={{ color: cssVar("text.label") }}>Vol</span> {NA}{" "}
          <span style={{ color: cssVar("text.label") }}>O</span> {NA}{" "}
          <span style={{ color: cssVar("text.label") }}>H</span> {NA}{" "}
          <span style={{ color: cssVar("text.label") }}>L</span> {NA}{" "}
          <span style={{ color: cssVar("text.label") }}>Val</span> {NA}
        </div>
      </section>
    );
  }
  const q = quote.value;
  const stale = quote.status === "stale";
  const ts = quoteTime(q.at, q.delay);
  return (
    <section aria-label="Quote" style={{ padding: "2px 8px" }}>
      <div>
        {head}{" "}
        <span style={{ fontWeight: 700 }}>{price(q.last)}</span>{" "}
        {q.change ? (
          // The arrow and colour follow the change, not the price level.
          <ValueCell
            value={{ ...quote, value: q.change }}
            format={(s) => (s.startsWith("-") ? `-${price(s.slice(1))}` : `+${price(s)}`)}
            arrow
            colour="sign"
          />
        ) : (
          NA
        )}{" "}
        <span style={{ fontWeight: 500 }}>
          {q.bid === null ? NA : `${price(q.bid)}${q.bidVenue ?? ""}`}/{q.ask === null ? NA : `${price(q.ask)}${q.askVenue ?? ""}`}
        </span>{" "}
        <span>{q.bidSize && q.askSize ? `${qty(q.bidSize)}x${qty(q.askSize)}` : NA}</span>
      </div>
      <div style={{ fontSize: "14px" }}>
        <span style={{ color: cssVar("text.label") }}>At</span> {ts}
        {stale && <span style={{ color: cssVar("text.warning"), fontWeight: 700 }}> STALE</span>}{" "}
        <span style={{ color: cssVar("text.label") }}>Vol</span> {orNA(q.volume, qty)}{" "}
        <span style={{ color: cssVar("text.label") }}>O</span> {orNA(q.open, price)}{" "}
        <span style={{ color: cssVar("text.label") }}>H</span> {orNA(q.high, price)}{" "}
        <span style={{ color: cssVar("text.label") }}>L</span> {orNA(q.low, price)}{" "}
        <span style={{ color: cssVar("text.label") }}>Val</span> {orNA(q.valueTraded, money)}
      </div>
    </section>
  );
}

export interface PortfolioSummary {
  nav: string;
  dayPnl: string;
  dayPct: string;
  totalPnl: string;
  cash: string;
  /** Holdings market value in USD. NAV = Holdings + Cash + Other. */
  holdings?: string | null;
  other?: string | null;
  positions: string;
  asOf: string;
  rates: { key: string; value: Val<string> }[];
}

export interface PortfolioStripProps {
  summary?: Val<PortfolioSummary>;
}

/** PortfolioStrip: the strip on non-security pages (components.md). */
export function PortfolioStrip({ summary }: PortfolioStripProps) {
  if (summary === undefined) {
    return (
      <section aria-label="Portfolio" style={{ padding: "2px 8px", color: cssVar("text.label") }}>
        <div>PORT USD</div>
      </section>
    );
  }
  if (!("value" in summary) || summary.value === null) {
    const reason = "reason" in summary ? summary.reason : "no data";
    return (
      <section aria-label="Portfolio" style={{ padding: "2px 8px" }}>
        <div>PORT USD</div>
        <div style={{ color: cssVar("text.warning") }}>Portfolio unavailable: {reason}</div>
      </section>
    );
  }
  const s = summary.value;
  return (
    <section aria-label="Portfolio" style={{ padding: "2px 8px" }}>
      <div>
        <span style={{ fontWeight: 700 }}>PORT</span> <span style={{ color: cssVar("text.label") }}>USD</span>{" "}
        <span style={{ color: cssVar("text.label") }}>NAV</span> <span>{s.nav === "" ? "n/a" : money(s.nav)}</span>{" "}
        <ValueCell value={s.dayPnl === "" ? missingVal("no value") : { ...summary, value: s.dayPnl }} format={money} arrow colour="sign" />{" "}
        <ValueCell value={s.dayPct === "" ? missingVal("no value") : { ...summary, value: s.dayPct }} format={pctChg} colour="sign" />
      </div>
      <div style={{ fontSize: "14px" }}>
        <span style={{ color: cssVar("text.label") }}>At</span> {s.asOf}{" "}
        <span style={{ color: cssVar("text.label") }}>Tot P&amp;L</span> {s.totalPnl === "" ? "n/a" : money(s.totalPnl)}{" "}
        {s.holdings != null && (
          <>
            <span style={{ color: cssVar("text.label") }}>Holdings</span> {money(s.holdings)}{" "}
          </>
        )}
        <span style={{ color: cssVar("text.label") }}>Cash</span> {s.cash === "" ? "n/a" : money(s.cash)}{" "}
        {s.other != null && !/^-?0\.00$/.test(money(s.other)) && (
          <>
            <span style={{ color: cssVar("text.label") }}>Other</span> {money(s.other)}{" "}
          </>
        )}
        <span style={{ color: cssVar("text.label") }}>Pos</span> {s.positions}
        {s.rates.map((r) => (
          <span key={r.key}>
            {" "}
            <span style={{ color: cssVar("text.label") }}>{r.key}</span>{" "}
            {"value" in r.value ? (r.key === "EURUSD" ? fxRate(r.value.value, r.key) : ratePct(r.value.value)) : <span style={{ color: cssVar("text.muted") }}>n/a</span>}
          </span>
        ))}
      </div>
    </section>
  );
}
