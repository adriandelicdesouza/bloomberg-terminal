// Charts for the DCF page. They draw numbers the API returned; they compute none.
// Scale positions are presentation only, so the numbers are converted to numbers for drawing alone.
import type { Val } from "../../../api/val";
import { plotNumber } from "../../../charts/geometry";
import { cssVar } from "../../../theme/tokens";
import type { Belief } from "../types";
import type { SensitivityRow } from "./sensitivity";

const W = 360;
const H = 96;
const PAD = 12;

function num(v: Val<string> | undefined): number | undefined {
  if (!v || (v.status !== "ok" && v.status !== "stale")) return undefined;
  return plotNumber(v.value);
}

/** The stored belief band (p10 to p90, median tick) with the what-if fair value and the market price marked. */
export function BeliefBand({ belief, fairValue }: { belief?: Val<Belief>; fairValue?: Val<string> }) {
  const b = belief && (belief.status === "ok" || belief.status === "stale") ? belief.value : undefined;
  if (!b) {
    const reason = belief && belief.status !== "ok" ? belief.reason : "no stored belief run";
    return <p style={{ margin: "4px 8px", color: cssVar("text.muted") }}>Belief band unavailable: {reason}</p>;
  }
  const p10 = num(b.p10);
  const p50 = num(b.p50);
  const p90 = num(b.p90);
  const fv = num(fairValue);
  const price = num(b.price);
  const points = [p10, p50, p90, fv, price].filter((x): x is number => x !== undefined);
  if (p10 === undefined || p90 === undefined || points.length === 0) {
    return <p style={{ margin: "4px 8px", color: cssVar("text.muted") }}>Belief band unavailable: the stored run has no range.</p>;
  }
  const lo = Math.min(...points);
  const hi = Math.max(...points);
  const span = hi - lo || 1;
  const x = (v: number) => PAD + ((v - lo) / span) * (W - 2 * PAD);
  return (
    <figure style={{ margin: "4px 8px" }}>
      <svg role="img" aria-label="Belief band with what-if fair value" viewBox={`0 0 ${W} ${H}`} width="100%" style={{ display: "block" }}>
        <line x1={PAD} x2={W - PAD} y1={52} y2={52} stroke={cssVar("border.divider")} />
        <rect x={x(p10)} y={40} width={Math.max(2, x(p90) - x(p10))} height={24} fill={cssVar("text.muted")} opacity={0.35} data-testid="belief-p10-p90" />
        {p50 !== undefined && <line x1={x(p50)} x2={x(p50)} y1={34} y2={70} stroke={cssVar("text.value")} strokeWidth={2} data-testid="belief-p50" />}
        {fv !== undefined && <circle cx={x(fv)} cy={52} r={5} fill={cssVar("text.message")} data-testid="whatif-fv" />}
        {price !== undefined && <line x1={x(price)} x2={x(price)} y1={26} y2={78} stroke={cssVar("text.value")} strokeDasharray="3 3" data-testid="market-price" />}
        <text x={PAD} y={H - 4} fontSize="10" fill={cssVar("text.muted")}>
          p10 {b.p10.status === "ok" || b.p10.status === "stale" ? b.p10.value : "n/a"}
        </text>
        <text x={W - PAD} y={H - 4} fontSize="10" fill={cssVar("text.muted")} textAnchor="end">
          p90 {b.p90.status === "ok" || b.p90.status === "stale" ? b.p90.value : "n/a"}
        </text>
      </svg>
      <figcaption style={{ fontSize: "11px", color: cssVar("text.muted") }}>
        Band from the stored run of {b.run_at}. Filled dot: this what-if. Dashed line: market price.
      </figcaption>
    </figure>
  );
}

/** Width of an input's bar, used only to order the bars (largest first). */
function swing(r: SensitivityRow): number {
  const hi = plotNumber(r.high);
  const lo = plotNumber(r.low);
  return hi !== undefined && lo !== undefined ? Math.abs(hi - lo) : 0;
}

/** Tornado: each input moved down and up, drawn as a bar from its low to its high value. */
export function Tornado({ rows, base }: { rows: SensitivityRow[]; base?: string }) {
  const sorted = [...rows].sort((a, b) => swing(b) - swing(a));
  const values = rows.flatMap((r) => [plotNumber(r.low), plotNumber(r.high)]).filter((n): n is number => n !== undefined);
  const b = plotNumber(base);
  if (values.length === 0) {
    return <p style={{ margin: "4px 8px", color: cssVar("text.muted") }}>Run the sensitivity to see which inputs move fair value most.</p>;
  }
  const all = b !== undefined ? [...values, b] : values;
  const lo = Math.min(...all);
  const hi = Math.max(...all);
  const span = hi - lo || 1;
  const rowH = 22;
  const h = sorted.length * rowH + 24;
  const x = (v: number) => PAD + 110 + ((v - lo) / span) * (W - PAD * 2 - 110);
  return (
    <figure style={{ margin: "4px 8px" }}>
      <svg role="img" aria-label="Sensitivity of fair value to each input" viewBox={`0 0 ${W} ${h}`} width="100%" style={{ display: "block" }}>
        {sorted.map((r, i) => {
          const y = i * rowH + 6;
          const l = plotNumber(r.low);
          const u = plotNumber(r.high);
          const ok = l !== undefined && u !== undefined;
          return (
            <g key={r.key}>
              <text x={PAD} y={y + 12} fontSize="11" fill={cssVar("text.value")}>
                {r.label}
              </text>
              {ok && (
                <rect
                  x={x(Math.min(l, u))}
                  y={y + 3}
                  width={Math.max(2, Math.abs(x(u) - x(l)))}
                  height={12}
                  fill={cssVar("text.muted")}
                  opacity={0.6}
                  data-testid={`tornado-${r.key}`}
                >
                  <title>
                    {r.label}: {r.low} to {r.high}
                  </title>
                </rect>
              )}
            </g>
          );
        })}
        {b !== undefined && <line x1={x(b)} x2={x(b)} y1={0} y2={h - 16} stroke={cssVar("text.message")} data-testid="tornado-base" />}
      </svg>
      <figcaption style={{ fontSize: "11px", color: cssVar("text.muted") }}>
        Each input moved 10% down and up, valued by the API calculator. Bars show the fair value range; the line is this what-if.
      </figcaption>
    </figure>
  );
}
