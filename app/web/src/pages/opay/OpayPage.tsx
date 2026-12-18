// OPAY: option payoff at expiry for up to four legs (docs/spec/frontend/pages/OPAY.md).
// Every number comes from POST /api/opay/payoff. The page only lays out the legs and draws the
// returned rows; it does no financial arithmetic.
import { useState } from "react";

import { Panel } from "../../design";

export type Kind = "call" | "put";

export interface Leg {
  kind: Kind;
  side: 1 | -1;
  strike: string;
  premium: string;
  quantity: string;
}

export interface PayoffRow {
  price: string;
  intrinsic_usd: string;
  profit_usd: string;
}

/** Numeric series for drawing only. The server computes it; the page only maps it to pixels. */
export interface ChartPoint {
  x: number;
  y: number;
}

export interface Metrics {
  max_profit_usd_in_range: string;
  max_loss_usd_in_range: string;
  reward_to_risk_in_range?: string;
  profit_open_upside: boolean;
  range_note: string;
  expected_move_1sd_per_share?: string;
  expected_move_1sd_usd_per_contract?: string;
  expected_move_note?: string;
}

export interface GreekLeg {
  kind: Kind;
  side: "long" | "short";
  strike: string;
  delta: string;
  gamma: string;
  theta_per_day: string;
  vega_per_vol_pt: string;
}

export interface Greeks {
  legs: GreekLeg[];
  position: {
    delta_shares: string;
    gamma_shares_per_dollar: string;
    theta_usd_per_day: string;
    vega_usd_per_vol_pt: string;
  };
  model: string;
  vol_used: string;
  days: number | null;
  rate_note: string;
}

export interface PayoffValue {
  multiplier: number;
  metrics: Metrics;
  greeks?: Greeks;
  multiplier_source: string;
  net_premium_per_share: string;
  net_premium_usd: string;
  breakevens: string[];
  rows: PayoffRow[];
  note: string;
  profit_at_spot_usd?: string;
  chart_points: ChartPoint[];
}

export const MAX_LEGS = 4;

export const EMPTY_LEG: Leg = {
  kind: "call",
  side: 1,
  strike: "50",
  premium: "0.70",
  quantity: "1",
};

/** Request body for the route. Values go as typed text; the server parses them with Decimal. */
export interface Inputs {
  spot: string;
  vol: string;
  days: string;
  rate: string;
}

export function toRequest(legs: Leg[], inputs: Inputs) {
  const opt = (k: keyof Inputs, key: string) =>
    inputs[k].trim() === "" ? {} : { [key]: inputs[k] };
  const days = inputs.days.trim();
  return {
    legs: legs.map((l) => ({
      kind: l.kind,
      side: l.side,
      strike: l.strike,
      premium: l.premium,
      quantity: l.quantity,
    })),
    ...opt("spot", "spot"),
    ...opt("vol", "vol"),
    ...(days === "" ? {} : { days }),
    ...opt("rate", "rate"),
  };
}

/** Points for the profit line, in SVG units. Only maps the server's series to pixels. */
export function plotPoints(
  points: ChartPoint[],
  width: number,
  height: number,
): string {
  if (points.length < 2) return "";
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  const [y0, y1] = [Math.min(...ys, 0), Math.max(...ys, 0)];
  const sx = (x: number) => (x1 === x0 ? 0 : ((x - x0) / (x1 - x0)) * width);
  const sy = (y: number) =>
    y1 === y0 ? height : height - ((y - y0) / (y1 - y0)) * height;
  return points
    .map((p) => `${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`)
    .join(" ");
}

export interface QuoteValue {
  status: "ok" | "unavailable";
  reason?: string;
  mid?: string;
  as_of?: string;
  source?: string;
  terms?: {
    symbol: string;
    kind: string;
    strike: string;
    expiry: string;
    label: string;
  };
  quote?: {
    bid: string | null;
    ask: string | null;
    last: string | null;
    iv: string | null;
    as_of: string;
    source: string;
    retrieved_at: string;
  };
}

export interface ChainItem {
  symbol: string;
  kind: Kind;
  strike: string;
  expiry: string;
  days: number;
  mid: string | null;
  mid_reason: string | null;
  iv: string | null;
  as_of: string;
  source: string;
}

export interface ChainValue {
  status: "ok" | "unavailable";
  reason?: string;
  underlying?: string;
  as_of?: string;
  delayed?: boolean;
  items: ChainItem[];
}

/** Fills one leg from a stored contract. The server supplies every value; nothing is computed here. */
export function legFromItem(item: ChainItem): {
  leg: Leg;
  inputs: Partial<Inputs>;
} {
  return {
    leg: {
      kind: item.kind,
      side: 1,
      strike: item.strike,
      premium: item.mid ?? "",
      quantity: "1",
    },
    inputs: {
      days: String(item.days),
      vol: item.iv ?? "",
    },
  };
}

export function OpayPage() {
  const [underlying, setUnderlying] = useState("");
  const [chain, setChain] = useState<ChainValue | null>(null);
  const [pick, setPick] = useState("");

  const [legs, setLegs] = useState<Leg[]>([EMPTY_LEG]);
  const [inputs, setInputs] = useState<Inputs>({
    spot: "",
    vol: "",
    days: "",
    rate: "",
  });
  const [contract, setContract] = useState("");
  const [quote, setQuote] = useState<QuoteValue | null>(null);
  const setInput = (k: keyof Inputs, v: string) =>
    setInputs((p) => ({ ...p, [k]: v }));
  const [result, setResult] = useState<PayoffValue | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const update = (i: number, patch: Partial<Leg>) =>
    setLegs((prev) => prev.map((l, j) => (j === i ? { ...l, ...patch } : l)));

  async function calculate() {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/opay/payoff", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(toRequest(legs, inputs)),
      });
      const body = await res.json();
      if (!res.ok) {
        setResult(null);
        setError(`Rejected: ${JSON.stringify(body.detail ?? body)}`);
      } else {
        setResult(body.value as PayoffValue);
      }
    } catch {
      setResult(null);
      setError("API unreachable");
    } finally {
      setBusy(false);
    }
  }

  async function loadChain() {
    setError(null);
    try {
      const res = await fetch(
        `/api/opay/contracts?underlying=${encodeURIComponent(underlying.trim())}`,
      );
      const body = await res.json();
      if (!res.ok) {
        setChain(null);
        setError(`Chain rejected: ${JSON.stringify(body.detail ?? body)}`);
      } else {
        setChain(body.value as ChainValue);
        setPick("");
      }
    } catch {
      setChain(null);
      setError("API unreachable");
    }
  }

  function useContract() {
    const item = chain?.items.find((c) => c.symbol === pick);
    if (!item) return;
    const { leg, inputs: fill } = legFromItem(item);
    setLegs((prev) => {
      if (prev.length < MAX_LEGS) return [...prev, leg];
      return prev.map((l, j) => (j === prev.length - 1 ? leg : l));
    });
    setInputs((p) => ({ ...p, ...fill }));
  }

  const stepRows = result ? result.rows.filter((_, i) => i % 10 === 0) : [];

  async function lookupQuote() {
    setError(null);
    try {
      const res = await fetch(
        `/api/opay/quote?contract=${encodeURIComponent(contract.trim())}`,
      );
      const body = await res.json();
      if (!res.ok) {
        setQuote(null);
        setError(`Quote rejected: ${JSON.stringify(body.detail ?? body)}`);
      } else {
        setQuote(body.value as QuoteValue);
      }
    } catch {
      setQuote(null);
      setError("API unreachable");
    }
  }

  return (
    <Panel title="Option payoff at expiry (OPAY)" state={{ kind: "default" }}>
      <p
        style={{
          color: "var(--text-secondary)",
          fontSize: 13,
          margin: "0 0 12px",
        }}
      >
        Expiry value per position, before fees. Premiums are per share; dollars
        use the contract multiplier.
      </p>
      <table
        style={{ borderCollapse: "collapse", width: "100%", fontSize: 14 }}
      >
        <thead>
          <tr style={{ color: "var(--text-secondary)", textAlign: "left" }}>
            <th scope="col">Type</th>
            <th scope="col">Side</th>
            <th scope="col">Strike</th>
            <th scope="col">Premium / share</th>
            <th scope="col">Contracts</th>
            <th scope="col" />
          </tr>
        </thead>
        <tbody>
          {legs.map((l, i) => (
            <tr key={i}>
              <td>
                <select
                  value={l.kind}
                  onChange={(e) => update(i, { kind: e.target.value as Kind })}
                  aria-label={`Leg ${i + 1} type`}
                >
                  <option value="call">Call</option>
                  <option value="put">Put</option>
                </select>
              </td>
              <td>
                <select
                  value={l.side}
                  onChange={(e) =>
                    update(i, { side: e.target.value === "1" ? 1 : -1 })
                  }
                  aria-label={`Leg ${i + 1} side`}
                >
                  <option value={1}>Long</option>
                  <option value={-1}>Short</option>
                </select>
              </td>
              <td>
                <input
                  value={l.strike}
                  onChange={(e) => update(i, { strike: e.target.value })}
                  aria-label={`Leg ${i + 1} strike`}
                />
              </td>
              <td>
                <input
                  value={l.premium}
                  onChange={(e) => update(i, { premium: e.target.value })}
                  aria-label={`Leg ${i + 1} premium`}
                />
              </td>
              <td>
                <input
                  value={l.quantity}
                  onChange={(e) => update(i, { quantity: e.target.value })}
                  aria-label={`Leg ${i + 1} contracts`}
                />
              </td>
              <td>
                {legs.length > 1 && (
                  <button
                    type="button"
                    onClick={() =>
                      setLegs((prev) => prev.filter((_, j) => j !== i))
                    }
                  >
                    Remove
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div
        style={{
          display: "flex",
          gap: 8,
          alignItems: "center",
          marginTop: 12,
          flexWrap: "wrap",
        }}
      >
        <button
          type="button"
          disabled={legs.length >= MAX_LEGS}
          onClick={() => setLegs((p) => [...p, { ...EMPTY_LEG }])}
        >
          Add leg
        </button>
        {(["spot", "vol", "days", "rate"] as const).map((k) => (
          <label key={k} style={{ fontSize: 13 }}>
            {
              {
                spot: "Stock price",
                vol: "Vol (0.35 = 35%)",
                days: "Days to expiry",
                rate: "Rate (0.04)",
              }[k]
            }{" "}
            <input
              value={inputs[k]}
              onChange={(e) => setInput(k, e.target.value)}
              aria-label={
                {
                  spot: "Stock price",
                  vol: "Volatility",
                  days: "Days to expiry",
                  rate: "Rate",
                }[k]
              }
              style={{ width: 90 }}
            />
          </label>
        ))}
        <button type="button" onClick={calculate} disabled={busy}>
          Calculate
        </button>
      </div>
      <div
        style={{
          marginTop: 16,
          borderTop: "1px solid var(--border-strong)",
          paddingTop: 12,
        }}
      >
        <p
          style={{
            fontSize: 13,
            color: "var(--text-secondary)",
            margin: "0 0 8px",
          }}
        >
          Pick a stored contract. Strike, type, mid, days and IV fill the leg;
          the snapshot is delayed.
        </p>
        <label style={{ fontSize: 13 }}>
          Underlying{" "}
          <input
            value={underlying}
            onChange={(e) => setUnderlying(e.target.value)}
            aria-label="Underlying"
            style={{ width: 90 }}
          />
        </label>{" "}
        <button
          type="button"
          onClick={loadChain}
          disabled={underlying.trim() === ""}
        >
          Load chain
        </button>
        {chain && chain.status === "unavailable" && (
          <p style={{ fontSize: 13 }}>Unavailable: {chain.reason}</p>
        )}
        {chain && chain.status === "ok" && (
          <div
            style={{
              marginTop: 8,
              display: "flex",
              gap: 8,
              flexWrap: "wrap",
              alignItems: "center",
            }}
          >
            <select
              value={pick}
              onChange={(e) => setPick(e.target.value)}
              aria-label="Stored contract"
            >
              <option value="">Choose a contract</option>
              {chain.items.map((c) => (
                <option key={c.symbol} value={c.symbol}>
                  {c.symbol} · {c.kind} {c.strike} · {c.expiry} ({c.days}d) ·
                  mid {c.mid ?? "unavailable"}
                </option>
              ))}
            </select>
            <button type="button" onClick={useContract} disabled={pick === ""}>
              Use in leg
            </button>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Snapshot {chain.as_of}, delayed
            </span>
          </div>
        )}
      </div>
      {error && (
        <p style={{ color: "var(--text-danger)", fontSize: 13 }}>{error}</p>
      )}
      {result && (
        <div style={{ marginTop: 16, fontSize: 14 }}>
          <p>
            Net premium: {result.net_premium_usd} USD (
            {result.net_premium_per_share} per share). Multiplier{" "}
            {result.multiplier}, source: {result.multiplier_source}.
          </p>
          <p>
            Breakeven at expiry:{" "}
            {result.breakevens.length
              ? result.breakevens.join(", ")
              : "none in range"}
          </p>
          <table style={{ borderCollapse: "collapse", marginTop: 8 }}>
            <tbody>
              <tr>
                <th scope="row">Max profit in range (USD)</th>
                <td>{result.metrics.max_profit_usd_in_range}</td>
              </tr>
              <tr>
                <th scope="row">Max loss in range (USD)</th>
                <td>{result.metrics.max_loss_usd_in_range}</td>
              </tr>
              {result.metrics.reward_to_risk_in_range !== undefined && (
                <tr>
                  <th scope="row">Reward to risk in range</th>
                  <td>{result.metrics.reward_to_risk_in_range}</td>
                </tr>
              )}
              <tr>
                <th scope="row">Profit still rising at top of range</th>
                <td>{result.metrics.profit_open_upside ? "yes" : "no"}</td>
              </tr>
              {result.metrics.expected_move_1sd_usd_per_contract !==
                undefined && (
                <tr>
                  <th scope="row">
                    Expected move, 1 sd (per share / per contract)
                  </th>
                  <td>
                    {result.metrics.expected_move_1sd_per_share} /{" "}
                    {result.metrics.expected_move_1sd_usd_per_contract} USD
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <p style={{ color: "var(--text-muted)", fontSize: 12 }}>
            {result.metrics.range_note}
          </p>
          {result.greeks && (
            <div style={{ marginTop: 12 }}>
              <p style={{ fontSize: 13, color: "var(--text-secondary)" }}>
                Greeks ({result.greeks.model}; vol {result.greeks.vol_used};{" "}
                {result.greeks.rate_note})
              </p>
              <table style={{ borderCollapse: "collapse", width: "100%" }}>
                <thead>
                  <tr
                    style={{
                      color: "var(--text-secondary)",
                      textAlign: "left",
                    }}
                  >
                    <th scope="col">Leg</th>
                    <th scope="col">Delta</th>
                    <th scope="col">Gamma</th>
                    <th scope="col">Theta / day</th>
                    <th scope="col">Vega / vol pt</th>
                  </tr>
                </thead>
                <tbody>
                  {result.greeks.legs.map((g, i) => (
                    <tr key={i}>
                      <td>
                        {g.side} {g.kind} {g.strike}
                      </td>
                      <td>{g.delta}</td>
                      <td>{g.gamma}</td>
                      <td>{g.theta_per_day}</td>
                      <td>{g.vega_per_vol_pt}</td>
                    </tr>
                  ))}
                  <tr>
                    <th scope="row">Position (shares / USD)</th>
                    <td>{result.greeks.position.delta_shares}</td>
                    <td>{result.greeks.position.gamma_shares_per_dollar}</td>
                    <td>{result.greeks.position.theta_usd_per_day}</td>
                    <td>{result.greeks.position.vega_usd_per_vol_pt}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          )}
          {result.profit_at_spot_usd !== undefined && (
            <p>
              Profit if the stock stays at your price:{" "}
              {result.profit_at_spot_usd} USD
            </p>
          )}
          <svg
            viewBox="0 0 400 160"
            width="100%"
            role="img"
            aria-label="Profit at expiry by stock price"
          >
            <title>Profit at expiry by stock price</title>
            <line
              x1="0"
              x2="400"
              y1="80"
              y2="80"
              style={{ stroke: "var(--border-strong)" }}
            />
            <polyline
              points={plotPoints(result.chart_points, 400, 160)}
              fill="none"
              style={{ stroke: "var(--text-accent)" }}
              strokeWidth={1.5}
            />
          </svg>
          <table
            style={{ borderCollapse: "collapse", width: "100%", marginTop: 8 }}
          >
            <thead>
              <tr style={{ color: "var(--text-secondary)", textAlign: "left" }}>
                <th scope="col">Stock price</th>
                <th scope="col">Intrinsic USD</th>
                <th scope="col">Profit USD</th>
              </tr>
            </thead>
            <tbody>
              {stepRows.map((r) => (
                <tr key={r.price}>
                  <td>{r.price}</td>
                  <td>{r.intrinsic_usd}</td>
                  <td>{r.profit_usd}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p style={{ color: "var(--text-muted)", fontSize: 12 }}>
            {result.note}
          </p>
        </div>
      )}
      <div
        style={{
          marginTop: 20,
          borderTop: "1px solid var(--border-strong)",
          paddingTop: 12,
        }}
      >
        <p
          style={{
            fontSize: 13,
            color: "var(--text-secondary)",
            margin: "0 0 8px",
          }}
        >
          Stored option quote (delayed snapshot from the chain feed, not live).
          Enter an OCC symbol such as MNST261218C00036250.
        </p>
        <input
          value={contract}
          onChange={(e) => setContract(e.target.value)}
          aria-label="Option symbol"
          style={{ width: 240 }}
        />{" "}
        <button
          type="button"
          onClick={lookupQuote}
          disabled={contract.trim() === ""}
        >
          Look up quote
        </button>
        {quote && (
          <div style={{ marginTop: 8, fontSize: 14 }}>
            {quote.status === "ok" && quote.quote ? (
              <p>
                Mid {quote.mid} (bid {quote.quote.bid}, ask {quote.quote.ask};
                last {quote.quote.last ?? "none"}; IV {quote.quote.iv ?? "none"}
                ). As of {quote.quote.as_of}, source {quote.quote.source},
                retrieved {quote.quote.retrieved_at}.
              </p>
            ) : (
              <p>Unavailable: {quote.reason}</p>
            )}
            {quote.terms && (
              <p style={{ color: "var(--text-muted)", fontSize: 12 }}>
                {quote.terms.symbol}: {quote.terms.kind}, strike{" "}
                {quote.terms.strike}, expiry {quote.terms.expiry}.{" "}
                {quote.terms.label}
              </p>
            )}
          </div>
        )}
      </div>
    </Panel>
  );
}
