// RBAL: read-only Sharpe-improvement view (spec 04). Route: GET /api/pf/rebalance.
// Every number is a string from the API, shown as given. Nothing is booked; there are no order buttons.
import { useQuery } from "@tanstack/react-query";

import { getJson } from "../../api/client";
import { Panel, type PanelState } from "../../design";
import { cssVar } from "../../theme/tokens";
import { queryState } from "../shared/data";

const REFRESH_MS = 300_000;

export interface RbalChange {
  name: string;
  current: string;
  proposed: string;
  delta: string;
  reportable: boolean;
}

export interface RbalProposal {
  status: string;
  sharpe: string;
  current_sharpe: string;
  sharpe_change: string;
  turnover_one_way: string;
  notes: string[];
  changes: RbalChange[];
}

export interface RebalanceResponse {
  status: "ok" | "unavailable";
  reason?: string;
  as_of?: string;
  rf_annual?: string;
  rf_source?: string;
  input_hash?: string;
  skipped_positions?: string[];
  excluded?: Record<string, string>;
  expected_returns?: Record<string, { annual: string; source: string }>;
  capped?: RbalProposal;
  full_rebuild?: RbalProposal;
  cost_note?: {
    fx_fee_rate: string;
    fx_fee_total: string | null;
    commission_total: string | null;
    trades: number;
    note: string;
  };
  holdout?: {
    status: string;
    days: number;
    proposed_sharpe: string | null;
    current_sharpe: string | null;
    equal_weight_sharpe: string | null;
    margin: string;
  };
}

/** Show a stored fraction (0.125) as a percentage (12.5%). String shift only, no arithmetic. */
export function pct(fraction: string): string {
  const neg = fraction.startsWith("-");
  const body = neg ? fraction.slice(1) : fraction;
  const [whole, frac = ""] = body.split(".");
  const digits = (whole + frac.padEnd(2, "0")).replace(/^0+(?=\d)/, "");
  const intPart = digits.slice(0, Math.max(digits.length - 2, 0)) || "0";
  const decPart = digits.slice(-2).padStart(2, "0");
  return `${neg ? "-" : ""}${intPart}.${decPart}%`;
}

function Muted({ text }: { text: string }) {
  return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{text}</p>;
}

function ProposalTable({ proposal }: { proposal: RbalProposal }) {
  return (
    <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
      <thead>
        <tr>
          <th style={{ textAlign: "left" }}>Name</th>
          <th style={{ textAlign: "right" }}>Current</th>
          <th style={{ textAlign: "right" }}>Proposed</th>
          <th style={{ textAlign: "right" }}>Change</th>
        </tr>
      </thead>
      <tbody>
        {proposal.changes.map((c) => (
          <tr key={c.name} data-reportable={c.reportable ? "yes" : "no"}>
            <td>{c.name}</td>
            <td style={{ textAlign: "right" }}>{pct(c.current)}</td>
            <td style={{ textAlign: "right" }}>{pct(c.proposed)}</td>
            <td style={{ textAlign: "right", fontWeight: c.reportable ? 600 : 400 }}>
              {pct(c.delta)}
              {c.reportable ? " (1pt+)" : ""}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ProposalSummary({ title, proposal }: { title: string; proposal: RbalProposal }) {
  return (
    <div style={{ margin: "8px" }}>
      <h4 style={{ margin: "4px 0" }}>{title}</h4>
      <p style={{ margin: "2px 0", fontSize: "13px" }}>
        Status: {proposal.status}. Sharpe {proposal.current_sharpe} to {proposal.sharpe} ({proposal.sharpe_change}). One-way turnover{" "}
        {pct(proposal.turnover_one_way)}.
      </p>
      {proposal.notes.map((n) => (
        <p key={n} style={{ margin: "2px 0", fontSize: "12px", color: cssVar("text.muted") }}>
          {n}
        </p>
      ))}
      <ProposalTable proposal={proposal} />
    </div>
  );
}

/** The RBAL panel. Pure: takes the query state and the response, so it renders statically in tests. */
export function RebalancePanel({ state, data }: { state: PanelState; data?: RebalanceResponse }) {
  return (
    <Panel title="Rebalance (read only) ▾" state={state} flex="1 1 100%">
      {data && data.status === "unavailable" && <Muted text={data.reason ?? "Rebalance unavailable"} />}
      {data && data.status === "ok" && data.capped && data.full_rebuild && (
        <>
          <p style={{ margin: "4px 8px", fontSize: "12px", color: cssVar("text.muted") }}>
            As of {data.as_of}. Risk-free {pct(data.rf_annual ?? "0")} ({data.rf_source}). Input hash {data.input_hash?.slice(0, 12)}.
            Nothing is booked.
          </p>
          <ProposalSummary title="Within limits (20% cap, 20% one-way turnover cap)" proposal={data.capped} />
          <div style={{ margin: "8px" }}>
            <h4 style={{ margin: "4px 0" }}>Holdout test</h4>
            {data.holdout?.status === "unavailable" && <Muted text="Too few days for a holdout test" />}
            {data.holdout && data.holdout.status !== "unavailable" && (
              <p style={{ margin: "2px 0", fontSize: "13px" }}>
                {data.holdout.status.toUpperCase()} over {data.holdout.days} days. Proposed {data.holdout.proposed_sharpe}, current{" "}
                {data.holdout.current_sharpe}, equal weight {data.holdout.equal_weight_sharpe}. Margin required {data.holdout.margin}.
              </p>
            )}
          </div>
          <div style={{ margin: "8px" }}>
            <h4 style={{ margin: "4px 0" }}>Estimated trading cost (note only, not in the ranking)</h4>
            <p style={{ margin: "2px 0", fontSize: "13px" }}>
              FX fee {data.cost_note ? pct(data.cost_note.fx_fee_rate) : ""} on both sides of USD trades:{" "}
              {data.cost_note?.fx_fee_total ?? "n/a"}. Commission: {data.cost_note?.commission_total ?? "not set"}. Trades:{" "}
              {data.cost_note?.trades ?? 0}.
            </p>
          </div>
          <ProposalSummary title="Full rebuild (no turnover cap, separate from the view above)" proposal={data.full_rebuild} />
          {data.excluded && Object.keys(data.excluded).length > 0 && (
            <Muted text={`Excluded: ${Object.entries(data.excluded).map(([k, v]) => `${k} (${v})`).join("; ")}`} />
          )}
          {data.skipped_positions && data.skipped_positions.length > 0 && (
            <Muted text={`Not included (no price, short, or no mark): ${data.skipped_positions.join(", ")}`} />
          )}
        </>
      )}
    </Panel>
  );
}

export function RebalanceTab() {
  const q = useQuery({
    queryKey: ["pf", "rebalance"],
    queryFn: () => getJson<RebalanceResponse>("/api/pf/rebalance"),
    refetchInterval: REFRESH_MS,
  });
  return (
    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px" }}>
      <RebalancePanel state={queryState(q)} data={q.data} />
    </div>
  );
}

export default RebalanceTab;
