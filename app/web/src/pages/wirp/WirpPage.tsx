// WIRP: Rate Probabilities (docs/spec/frontend/pages/WIRP.md, issue 129). Meetings table, implied-path chart and
// the K / Y / B venue filters (page keys, carried in the `venues` query). Atl Fed shows n/a (pending issue 204).
import type { FomcBody } from "../../api/schema.gen";
import type { Val } from "../../api/val";
import { prob, pts, ratePct, bp } from "../../format";
import { LineChart } from "../../charts";
import type { MenuItem } from "../../design";
import type { PageProps } from "../../codes/registry";
import { cssVar } from "../../theme/tokens";
import { Cell, MarketPanel, MIN, Table, Text, useBodyLoaded, type Loaded } from "../markets/shared";

export type VenueFilter = "both" | "kalshi" | "polymarket";
export const VENUE_MENU: MenuItem[] = [
  { label: "Show venues: both", command: "B" },
  { label: "Show venues: Kalshi", command: "K" },
  { label: "Show venues: Polymarket", command: "Y" },
];

export interface Venue {
  p_cut: Val<string>;
  p_hold: Val<string>;
  p_hike: Val<string>;
  market_id: string;
}
/**
 * PROPOSED row shape. schema.gen.ts types GET /api/pred/fomc rows and current_target as Record<string, unknown>
 * because the route has no row model. Replace with the generated row type when the backend adds one.
 */
export interface MeetingRow {
  meeting_date: string;
  implied_rate: Val<string>;
  chg_bp: Val<string>;
  p_cut: Val<string>;
  p_hold: Val<string>;
  p_hike: Val<string>;
  venues: { kalshi?: Venue; polymarket?: Venue; atlfed?: Venue };
  gap_pts: Val<string>;
  flags: string[];
}
/** The FOMC body from schema.gen.ts (status, reason, venues_status, as_of) with the PROPOSED rows and target above. */
export type WirpBody = Omit<FomcBody, "rows" | "current_target"> & {
  current_target: { low: Val<string>; high: Val<string> };
  rows: MeetingRow[];
  /** PROPOSED: the implied rate path, one point per meeting (the API computes it). */
  path?: { meeting: string; implied: Val<string> }[];
};

const MD_YY = (iso: string) => {
  const [y, m, d] = iso.slice(0, 10).split("-");
  return y && m && d ? `${m}/${d}/${y.slice(2)}` : iso;
};

export function MeetingsTable({ body, venues = "both" }: { body: WirpBody; venues?: VenueFilter }) {
  const showK = venues !== "polymarket";
  const showY = venues !== "kalshi";
  const head = ["Meeting", "Implied Rate", "Chg bp", "P(Cut)", "P(Hold)", "P(Hike)", ...(showK ? ["Kalshi"] : []), ...(showY ? ["Polymarket"] : []), "Atl Fed", "Gap"];
  return (
    <Table caption="FOMC meetings" head={head}>
      {body.rows.map((r, i) => {
        const gap = r.flags.includes("venue_gap");
        return (
          <tr key={r.meeting_date} data-row={11 + i}>
            <Text>
              {String(11 + i).padStart(2, "0")}) {MD_YY(r.meeting_date)}
            </Text>
            <Cell v={r.implied_rate} fmt={ratePct} />
            <Cell v={r.chg_bp} fmt={(s) => bp(s)} colour="sign" />
            <Cell v={r.p_cut} fmt={prob} />
            <Cell v={r.p_hold} fmt={prob} />
            <Cell v={r.p_hike} fmt={prob} />
            {showK && <Cell v={r.venues.kalshi?.p_cut ?? { status: "unavailable", reason: "Kalshi not connected (issue 203)" }} fmt={prob} />}
            {showY && <Cell v={r.venues.polymarket?.p_cut ?? { status: "unavailable", reason: "Polymarket not connected (issue 88)" }} fmt={prob} />}
            <Cell v={r.venues.atlfed?.p_cut ?? { status: "unavailable", reason: "pending issue 204" }} fmt={prob} />
            <td style={{ textAlign: "right", color: gap ? cssVar("text.warning") : cssVar("text.value") }}>
              {gap ? "GAP " : ""}
              {"value" in r.gap_pts ? pts(r.gap_pts.value) : "n/a"}
            </td>
          </tr>
        );
      })}
    </Table>
  );
}

const MD = (iso: string) => {
  const [, m, d] = iso.slice(0, 10).split("-");
  return m && d ? `${m}/${d}` : iso;
};

/** Implied-path points: only ok values are plotted; nothing is interpolated. */
export function pathSeries(body: WirpBody) {
  return (body.path ?? []).flatMap((p): [string, string][] => (p.implied.status === "ok" ? [[MD(p.meeting), p.implied.value]] : []));
}

export function WirpView({ body, venues = "both" }: { body: Loaded<WirpBody>; venues?: VenueFilter }) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
      <div style={{ flex: "3 1 600px" }}>
        <MarketPanel title="Implied Policy Path - Fed Funds Target" menu={VENUE_MENU} load={body}>
          {(b) => <MeetingsTable body={b} venues={venues} />}
        </MarketPanel>
      </div>
      <div style={{ flex: "2 1 320px" }}>
        <MarketPanel title="Implied Rate Path" load={body}>
          {(b) => {
            const pts2 = pathSeries(b);
            return (
              <LineChart
                ariaLabel="Implied Fed funds rate path by meeting"
                height={240}
                xType="category"
                yFormat={ratePct}
                series={[{ name: "Implied", points: pts2, colourToken: "chart.s1", width: 2 }]}
                state={pts2.length ? { kind: "default" } : { kind: "empty", message: "No implied path yet" }}
              />
            );
          }}
        </MarketPanel>
      </div>
    </div>
  );
}

export default function WirpPage({ route }: PageProps) {
  const q = new URLSearchParams(route.kind === "global" ? route.query : "").get("venues");
  const venues: VenueFilter = q === "kalshi" || q === "polymarket" ? q : "both";
  const body = useBodyLoaded<WirpBody>("wirp-fomc", "/api/pred/fomc", { staleTime: MIN, refetchInterval: 5 * MIN });
  return (
    <>
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>K Kalshi · Y Polymarket · B both venues</p>
      <WirpView body={body} venues={venues} />
    </>
  );
}
