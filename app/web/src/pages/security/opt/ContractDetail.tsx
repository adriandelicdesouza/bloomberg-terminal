// Options contract detail: DES (contract and quote), GP (mid and IV history, variance curves) and Greeks.
// Every number comes from the API and is formatted here; the browser computes nothing.
import type { Val } from "../../../api/val";
import { LineChart } from "../../../charts";
import { Panel, type PanelState } from "../../../design";
import { greek, ivPct, price } from "../../../format";
import { requestState } from "../shared/state";
import { enc, useApi } from "../shared/request";

type N = string | number | Val<string> | null | undefined;
export interface ContractResponse {
  status: "ok" | "unavailable";
  reason?: string | null;
  contract?: {
    contract_id: string | number;
    underlying_id: string | number;
    symbol: string;
    strike: N;
    right: string;
    expiry: string;
    exercise_style: string;
  };
  quote?: {
    bid: N;
    ask: N;
    mid: N;
    quote_status: N;
    as_of?: string | null;
  };
  analytics?: Record<
    "iv" | "model_price" | "delta" | "gamma" | "theta" | "vega" | "rho",
    N
  >;
  history?: { ts: string; mid: N; iv: N }[];
  variance_curves?: {
    vs_spot: { spot: N; price: N; delta: N; gamma: N }[];
    vs_vol: { vol: N; price: N; vega: N }[];
    vs_days: { days: N; price: N; theta: N }[];
  };
}

const s = (v: N): string | null => {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "object") {
    if ("value" in v && (v.status === "ok" || v.status === "stale")) {
      return v.value === null || v.value === undefined || v.value === "" ? null : String(v.value);
    }
    return null;
  }
  return String(v);
};
/** The server's reason when a value is unavailable, so the panel says why instead of a bare n/a. */
const why = (v: N): string => {
  if (v && typeof v === "object" && "reason" in v && typeof v.reason === "string" && v.reason) return v.reason;
  return "n/a";
};
const show = (v: N, f: (x: string) => string) => {
  const x = s(v);
  return x === null ? why(v) : f(x);
};
const pts = <T,>(
  rows: T[] | undefined,
  x: (r: T) => N,
  y: (r: T) => N,
): [string, string][] =>
  (rows ?? []).flatMap((r) => {
    const a = s(x(r));
    const b = s(y(r));
    return a !== null && b !== null ? [[a, b] as [string, string]] : [];
  });

function Curve({
  label,
  series,
}: {
  label: string;
  series: {
    name: string;
    points: [string, string][];
    token: "chart.s1" | "chart.s3";
  }[];
}) {
  if (series.every((x) => x.points.length === 0))
    return <p>{label}: unavailable</p>;
  return (
    <LineChart
      ariaLabel={label}
      height={160}
      xType={label.startsWith("History") ? "time" : "value"}
      yFormat={(v) => v}
      series={series.map((x) => ({
        name: x.name,
        points: x.points,
        colourToken: x.token,
      }))}
    />
  );
}

export function ContractDetailView({
  data,
  onClose,
}: {
  data: ContractResponse;
  onClose?: () => void;
}) {
  const c = data.contract;
  const q = data.quote;
  const a = data.analytics;
  const v = data.variance_curves;
  const rows: [string, string][] = [
    ["Mid", show(q?.mid, price)],
    ["Bid", show(q?.bid, price)],
    ["Ask", show(q?.ask, price)],
    ["Model price", show(a?.model_price, price)],
    ["IV", show(a?.iv, (x) => ivPct(x))],
    ["Delta", show(a?.delta, (x) => greek(x, 2, true))],
    ["Gamma", show(a?.gamma, (x) => greek(x, 3))],
    ["Theta", show(a?.theta, (x) => greek(x, 2, true))],
    ["Vega", show(a?.vega, (x) => greek(x, 2))],
    ["Rho", show(a?.rho, (x) => greek(x, 2, true))],
  ];
  return (
    <section aria-label="Contract detail" style={{ fontSize: "12px" }}>
      <header style={{ display: "flex", gap: "8px", alignItems: "center" }}>
        <strong>
          {c
            ? `${c.symbol} ${c.expiry} ${s(c.strike) ?? ""} ${c.right}`
            : "Contract"}
        </strong>
        {c && <span>{c.exercise_style}</span>}
        {q && (
          <span>
            Quote: {s(q.quote_status) ?? "n/a"}
            {q.as_of ? ` as of ${q.as_of}` : ""}
          </span>
        )}
        {onClose && (
          <button type="button" onClick={onClose}>
            Close
          </button>
        )}
      </header>
      <table aria-label="Contract greeks">
        <tbody>
          {rows.map(([k, val]) => (
            <tr key={k}>
              <th scope="row" style={{ textAlign: "left" }}>
                {k}
              </th>
              <td>{val}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <Curve
        label="History mid"
        series={[
          {
            name: "Mid",
            points: pts(
              data.history,
              (r) => r.ts,
              (r) => r.mid,
            ),
            token: "chart.s1",
          },
        ]}
      />
      <Curve
        label="History IV"
        series={[
          {
            name: "IV",
            points: pts(
              data.history,
              (r) => r.ts,
              (r) => r.iv,
            ),
            token: "chart.s3",
          },
        ]}
      />
      <Curve
        label="Price and delta vs spot"
        series={[
          {
            name: "Price",
            points: pts(
              v?.vs_spot,
              (r) => r.spot,
              (r) => r.price,
            ),
            token: "chart.s1",
          },
          {
            name: "Delta",
            points: pts(
              v?.vs_spot,
              (r) => r.spot,
              (r) => r.delta,
            ),
            token: "chart.s3",
          },
        ]}
      />
      <Curve
        label="Price and vega vs vol"
        series={[
          {
            name: "Price",
            points: pts(
              v?.vs_vol,
              (r) => r.vol,
              (r) => r.price,
            ),
            token: "chart.s1",
          },
          {
            name: "Vega",
            points: pts(
              v?.vs_vol,
              (r) => r.vol,
              (r) => r.vega,
            ),
            token: "chart.s3",
          },
        ]}
      />
      <Curve
        label="Price and theta vs days"
        series={[
          {
            name: "Price",
            points: pts(
              v?.vs_days,
              (r) => r.days,
              (r) => r.price,
            ),
            token: "chart.s1",
          },
          {
            name: "Theta",
            points: pts(
              v?.vs_days,
              (r) => r.days,
              (r) => r.theta,
            ),
            token: "chart.s3",
          },
        ]}
      />
    </section>
  );
}

export function ContractDetailPanel({
  contractId,
  onClose,
}: {
  contractId: string;
  onClose?: () => void;
}) {
  const q = useApi<ContractResponse>(
    ["options", "contract", contractId],
    `/api/options/contract/${enc(contractId)}?model=crr`,
  );
  let state: PanelState = { kind: "default" };
  if (q.isError) state = requestState(q) ?? { kind: "loading" };
  else if (!q.data) state = { kind: "loading" };
  else if (q.data.status === "unavailable")
    state = { kind: "empty", message: q.data.reason ?? "Contract unavailable" };
  return (
    <Panel title="Contract DES / GP / Greeks ▾" state={state} flex="1 1 100%">
      {state.kind === "default" && q.data && (
        <ContractDetailView data={q.data} onClose={onClose} />
      )}
    </Panel>
  );
}
