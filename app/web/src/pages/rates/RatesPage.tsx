// RATES: Rates and Curves (docs/spec/frontend/pages/RATES.md, issue 128). Tables only in this PR:
// the Curve chart and the W/M/Y comparison keys are not built yet.
import { bp, rateRange, ratePct } from "../../format";
import { Panel } from "../../design";
import { cssVar } from "../../theme/tokens";
import type { Val } from "../../api/val";
import { Cell, MarketPanel, MIN, Table, Text, useLoaded, type Loaded } from "../markets/shared";

export interface CurveRow {
  tenor: Val<string>;
  yield: Val<string>;
  chg_1w_bp: Val<string>;
  chg_1y_bp: Val<string>;
}
export interface CurveBody {
  rows: CurveRow[];
}
export interface KeyRow {
  label: string;
  series_id: string;
  value: Val<string>;
  chg_bp: Val<string>;
  source: string;
}
export interface KeyBody {
  rows: KeyRow[];
}

export function CurveTable({ body }: { body: CurveBody }) {
  return (
    <Table caption="Treasury curve" head={["Tenor", "Yield", "1W Chg bp", "1Y Chg bp"]}>
      {body.rows.map((r, i) => (
        <tr key={i} data-row={11 + i}>
          <Text>
            {String(11 + i).padStart(2, "0")}) {"value" in r.tenor ? r.tenor.value : "n/a"}
          </Text>
          <Cell v={r.yield} fmt={ratePct} />
          <Cell v={r.chg_1w_bp} fmt={(s) => bp(s)} colour="sign" />
          <Cell v={r.chg_1y_bp} fmt={(s) => bp(s)} colour="sign" />
        </tr>
      ))}
    </Table>
  );
}

/** Policy ranges arrive as "lo-hi" and print as "3.50-3.75"; single rates use ratePct. */
const keyValue = (s: string) => {
  const parts = s.split("-");
  const lo = parts[0];
  const hi = parts[1];
  return parts.length === 2 && lo && hi ? rateRange(lo, hi) : ratePct(s);
};

export function KeyTable({ body }: { body: KeyBody }) {
  return (
    <table style={{ width: "100%" }}>
      <caption className="sr-only">Key rates and spreads</caption>
      <thead>
        <tr>
          {["Rate", "Last", "Chg bp", "Source"].map((h) => (
            <th key={h} scope="col" style={{ textAlign: h === "Rate" ? "left" : "right", color: cssVar("text.label"), fontWeight: 400 }}>
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {body.rows.map((r, i) => (
          <tr key={r.series_id} data-row={31 + i}>
            <Text>
              {String(31 + i).padStart(2, "0")}) {r.label}
            </Text>
            <Cell v={r.value} fmt={keyValue} />
            <Cell v={r.chg_bp} fmt={(s) => bp(s)} colour="sign" />
            <Text align="right">{r.source}</Text>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function RatesView({ curve, keys }: { curve: Loaded<CurveBody>; keys: Loaded<KeyBody> }) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
      <div style={{ flex: "3 1 560px" }}>
        <Panel title="US Treasury Curve - Today vs 1W vs 1Y" state={{ kind: "unavailable", reason: "Curve chart and comparison not built yet (issue 128 follow-up)" }} chart />
        <MarketPanel title="Curve" load={curve}>
          {(b) => <CurveTable body={b} />}
        </MarketPanel>
      </div>
      <div style={{ flex: "2 1 320px" }}>
        <MarketPanel title="Key Rates and Spreads" load={keys}>
          {(b) => <KeyTable body={b} />}
        </MarketPanel>
      </div>
    </div>
  );
}

export default function RatesPage() {
  const curve = useLoaded<CurveBody>("rates-curve", "/api/rates/curve?curve=ust_par&date=latest", { staleTime: 30 * MIN });
  const keys = useLoaded<KeyBody>("rates-key", "/api/rates/key", { staleTime: 30 * MIN });
  return <RatesView curve={curve} keys={keys} />;
}
