// MKT: Market Overview (docs/spec/frontend/pages/MKT.md, issue 225, FQ9(a) approved). Reads the market overview
// route. No sample values outside fixtures: every number is a Val from the API.
import { useContext, useMemo } from "react";
import type {
  IndexRow,
  MoverRow,
  SectorRow,
  Val_OverviewBody_,
} from "../../api/schema.gen";
import { display, fromWire } from "../../api/val";
import { price, pctChg } from "../../format";
import type { Command } from "../../codes/route";
import { ShellContext, useRowNumbers } from "../../shell/context";
import { cssVar } from "../../theme/tokens";
import {
  Cell,
  guard,
  MarketPanel,
  MIN,
  Table,
  Text,
  useLoaded,
  type Loaded,
} from "../markets/shared";

/** The overview body is the value of the route's Val wrapper (schema Val_OverviewBody_). */
export type OverviewBody = NonNullable<Val_OverviewBody_["value"]>;

export function IndicesTable({ rows }: { rows: IndexRow[] }) {
  return (
    <Table caption="Indices" head={["Index", "Last", "Chg %"]}>
      {rows.map((r) => (
        <tr key={r.name}>
          <Text>{r.name}</Text>
          <Cell v={fromWire(r.last)} fmt={price} />
          <Cell v={fromWire(r.chg_pct)} fmt={pctChg} colour="sign" />
        </tr>
      ))}
    </Table>
  );
}

export function MoversTable({ rows }: { rows: MoverRow[] }) {
  const shell = useContext(ShellContext);
  return (
    <Table caption="Movers" head={["Symbol", "Name", "Chg %"]}>
      {rows.map((r, i) => (
        <tr
          key={`${r.kind}-${r.symbol}`}
          data-row={21 + i}
          onClick={() => shell?.run(`${r.symbol} GP`)}
          style={{ cursor: shell ? "pointer" : undefined }}
        >
          <Text>
            {String(21 + i).padStart(2, "0")}) {r.symbol}
          </Text>
          <Text>{r.name}</Text>
          <Cell v={fromWire(r.chg_pct)} fmt={pctChg} colour="sign" />
        </tr>
      ))}
    </Table>
  );
}

export function SectorsTable({ rows }: { rows: SectorRow[] }) {
  const shell = useContext(ShellContext);
  return (
    <Table caption="Sectors" head={["Sector", "Chg %"]}>
      {rows.map((r) => (
        <tr
          key={r.name}
          onClick={() => shell?.run("HEAT")}
          style={{ cursor: shell ? "pointer" : undefined }}
        >
          <Text>{r.name}</Text>
          <Cell v={fromWire(r.chg_pct)} fmt={pctChg} colour="sign" />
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

/** Ticker strip: the index quotes from the overview route, one line across the top of MKT (issue 225).
 *  Values are the API's Vals; a value that is not ok shows n/a, and a failed load shows its reason. */
export function TickerStrip({ body }: { body: Loaded<OverviewBody> }) {
  const state = guard(body);
  if (state) {
    const text =
      state.kind === "loading"
        ? "Loading indices…"
        : state.kind === "unavailable" || state.kind === "warming_up"
          ? `Indices ${state.kind === "warming_up" ? "warming up" : "unavailable"} · ${state.reason}`
          : "";
    return (
      <p
        role="status"
        style={{ color: cssVar("text.muted"), margin: "4px 8px" }}
      >
        {text}
      </p>
    );
  }
  if (body.kind !== "ok") return null;
  return (
    <ul
      aria-label="Index ticker"
      style={{
        display: "flex",
        flexWrap: "wrap",
        gap: "16px",
        listStyle: "none",
        margin: "4px 8px",
        padding: 0,
      }}
    >
      {body.value.indices.map((r) => {
        const last = fromWire(r.last);
        const chg = fromWire(r.chg_pct);
        const t = chg.status === "ok" ? chg.value.trim() : "";
        const tone = t.startsWith("-")
          ? cssVar("text.down")
          : /[1-9]/.test(t)
            ? cssVar("text.up")
            : cssVar("text.value");
        return (
          <li key={r.name} style={{ whiteSpace: "nowrap" }}>
            <span style={{ color: cssVar("text.label") }}>{r.name} </span>
            <span
              className="num"
              style={{ color: cssVar("text.value") }}
              title={last.status === "ok" ? undefined : last.reason}
            >
              {display(last, price)}
            </span>{" "}
            <span
              className="num"
              style={{
                color: chg.status === "ok" ? tone : cssVar("text.muted"),
              }}
              title={chg.status === "ok" ? undefined : chg.reason}
            >
              {display(chg, pctChg)}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/** Row numbers 21+ to the mover's graph command. */
export function moverRowMap(rows: MoverRow[]): Record<number, Command> {
  const m: Record<number, Command> = {};
  rows.slice(0, 73).forEach((r, i) => {
    m[21 + i] = { kind: "nav", route: { kind: "security", sec: r.symbol, func: "GP", query: "" } };
  });
  return m;
}

export default function MktPage() {
  const body = useLoaded<OverviewBody>("mkt-overview", "/api/market/overview", {
    staleTime: MIN,
    refetchInterval: 5 * MIN,
  });
  // Rows 21+ (movers) open the security's graph; indices and sectors have no page to open (issue 602).
  const movers = body.kind === "ok" ? body.value.movers : null;
  const rowMap = useMemo(() => moverRowMap(movers ?? []), [movers]);
  useRowNumbers(rowMap);
  return (
    <>
      <TickerStrip body={body} />
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>
        Market overview. Rows 21+ open a mover.
      </p>
      <MktView body={body} />
    </>
  );
}
