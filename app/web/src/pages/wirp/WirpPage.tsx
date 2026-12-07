// WIRP: Rate Probabilities (docs/spec/frontend/pages/WIRP.md, issue 129). Meetings table only; the implied-path
// chart and the K/Y/B venue filters are not built in this PR. Atl Fed shows n/a (pending issue 204).
import type { FomcBody } from "../../api/schema.gen";
import type { Val } from "../../api/val";
import { prob, pts, ratePct, bp } from "../../format";
import { Panel } from "../../design";
import { cssVar } from "../../theme/tokens";
import { Cell, MarketPanel, MIN, Table, Text, useBodyLoaded, type Loaded } from "../markets/shared";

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
};

const MD_YY = (iso: string) => {
  const [y, m, d] = iso.slice(0, 10).split("-");
  return y && m && d ? `${m}/${d}/${y.slice(2)}` : iso;
};

export function MeetingsTable({ body }: { body: WirpBody }) {
  return (
    <Table caption="FOMC meetings" head={["Meeting", "Implied Rate", "Chg bp", "P(Cut)", "P(Hold)", "P(Hike)", "Kalshi", "Polymarket", "Atl Fed", "Gap"]}>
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
            <Cell v={r.venues.kalshi?.p_cut ?? { status: "unavailable", reason: "Kalshi not connected (issue 203)" }} fmt={prob} />
            <Cell v={r.venues.polymarket?.p_cut ?? { status: "unavailable", reason: "Polymarket not connected (issue 88)" }} fmt={prob} />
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

export function WirpView({ body }: { body: Loaded<WirpBody> }) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
      <div style={{ flex: "3 1 600px" }}>
        <MarketPanel title="Implied Policy Path - Fed Funds Target" load={body}>
          {(b) => <MeetingsTable body={b} />}
        </MarketPanel>
      </div>
      <div style={{ flex: "2 1 320px" }}>
        <Panel title="Implied Rate Path" state={{ kind: "unavailable", reason: "Path chart not built yet (issue 129 follow-up)" }} chart />
      </div>
    </div>
  );
}

export default function WirpPage() {
  const body = useBodyLoaded<WirpBody>("wirp-fomc", "/api/pred/fomc", { staleTime: MIN, refetchInterval: 5 * MIN });
  return <WirpView body={body} />;
}
