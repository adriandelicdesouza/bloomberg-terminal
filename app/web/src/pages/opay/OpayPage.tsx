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

export interface PayoffValue {
  multiplier: number;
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
export function toRequest(legs: Leg[], spot: string) {
  return {
    legs: legs.map((l) => ({
      kind: l.kind,
      side: l.side,
      strike: l.strike,
      premium: l.premium,
      quantity: l.quantity,
    })),
    ...(spot.trim() === "" ? {} : { spot }),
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

export function OpayPage() {
  const [legs, setLegs] = useState<Leg[]>([EMPTY_LEG]);
  const [spot, setSpot] = useState("");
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
        body: JSON.stringify(toRequest(legs, spot)),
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

  const stepRows = result ? result.rows.filter((_, i) => i % 10 === 0) : [];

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
        <label style={{ fontSize: 13 }}>
          Stock price (optional){" "}
          <input
            value={spot}
            onChange={(e) => setSpot(e.target.value)}
            aria-label="Stock price"
            style={{ width: 90 }}
          />
        </label>
        <button type="button" onClick={calculate} disabled={busy}>
          Calculate
        </button>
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
    </Panel>
  );
}
