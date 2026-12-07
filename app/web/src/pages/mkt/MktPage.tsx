// MKT: Market Overview (docs/spec/frontend/pages/MKT.md, issue 225, FQ9(a) approved). Reads the market overview
// route. No sample values outside fixtures: every number is a Val from the API.
import type { Val } from "../../api/val";
import { price, pctChg } from "../../format";
import { cssVar } from "../../theme/tokens";
import { Cell, MarketPanel, MIN, Table, Text, useLoaded, type Loaded } from "../markets/shared";

export interface IndexRow {
  name: string;
  last: Val<string>;
  chg_pct: Val<string>;
}
export interface MoverRow {
  symbol: string;
  name: string;
  chg_pct: Val<string>;
  kind: "gainer" | "loser";
}
export interface SectorRow {
  name: string;
  chg_pct: Val<string>;
}
export interface OverviewBody {
  indices: IndexRow[];
  movers: MoverRow[];
  sectors: SectorRow[];
}

export function IndicesTable({ rows }: { rows: IndexRow[] }) {
  return (
    <Table caption="Indices" head={["Index", "Last", "Chg %"]}>
      {rows.map((r, i) => (
        <tr key={r.name} data-row={11 + i}>
          <Text>
            {String(11 + i).padStart(2, "0")}) {r.name}
          </Text>
          <Cell v={r.last} fmt={price} />
          <Cell v={r.chg_pct} fmt={pctChg} colour="sign" />
        </tr>
      ))}
    </Table>
  );
}

export function MoversTable({ rows }: { rows: MoverRow[] }) {
  return (
    <Table caption="Movers" head={["Symbol", "Name", "Chg %"]}>
      {rows.map((r, i) => (
        <tr key={`${r.kind}-${r.symbol}`} data-row={21 + i}>
          <Text>
            {String(21 + i).padStart(2, "0")}) {r.symbol}
          </Text>
          <Text>{r.name}</Text>
          <Cell v={r.chg_pct} fmt={pctChg} colour="sign" />
        </tr>
      ))}
    </Table>
  );
}

export function SectorsTable({ rows }: { rows: SectorRow[] }) {
  return (
    <Table caption="Sectors" head={["Sector", "Chg %"]}>
      {rows.map((r, i) => (
        <tr key={r.name} data-row={31 + i}>
          <Text>
            {String(31 + i).padStart(2, "0")}) {r.name}
          </Text>
          <Cell v={r.chg_pct} fmt={pctChg} colour="sign" />
        </tr>
      ))}
    </Table>
  );
}

export function MktView({ body }: { body: Loaded<OverviewBody> }) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
      <div style={{ flex: "2 1 360px" }}>
        <MarketPanel title="Indices" load={body}>
          {(b) => <IndicesTable rows={b.indices} />}
        </MarketPanel>
        <MarketPanel title="Sectors" load={body}>
          {(b) => <SectorsTable rows={b.sectors} />}
        </MarketPanel>
      </div>
      <div style={{ flex: "2 1 360px" }}>
        <MarketPanel title="Movers" load={body}>
          {(b) => <MoversTable rows={b.movers} />}
        </MarketPanel>
      </div>
    </div>
  );
}

export default function MktPage() {
  const body = useLoaded<OverviewBody>("mkt-overview", "/api/market/overview", { staleTime: MIN, refetchInterval: 5 * MIN });
  return (
    <>
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>Market overview. Rows 11+ indices, 21+ movers, 31+ sectors.</p>
      <MktView body={body} />
    </>
  );
}
