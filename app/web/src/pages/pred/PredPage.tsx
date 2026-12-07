// PRED: Prediction Markets (docs/spec/frontend/pages/PRED.md, issue 130). Read only. Filters and row detail popover
// are not built in this PR; the venue banner and empty state are.
import type { Val } from "../../api/val";
import { date, moneyAbbr, pts, prob } from "../../format";
import { cssVar } from "../../theme/tokens";
import { Banner } from "../../design";
import { Cell, MarketPanel, MIN, Table, Text, useLoaded, type Loaded } from "../markets/shared";

export interface MarketRow {
  id: string;
  venue: "Kalshi" | "Polymarket";
  question: string;
  yes_pct: Val<string>;
  chg_24h_pts: Val<string>;
  volume_usd: Val<string>;
  close_date: string;
  linked_code: string | null;
  url: string;
}
export interface PredBody {
  rows: MarketRow[];
  venues_status: { kalshi: Val<string>; polymarket: Val<string> };
}

const truncate = (s: string) => (s.length > 60 ? `${s.slice(0, 59)}…` : s);

export function MarketsTable({ body }: { body: PredBody }) {
  if (body.rows.length === 0) return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No markets match these filters</p>;
  return (
    <Table caption="Prediction markets" head={["Market", "Venue", "Yes %", "24h Chg", "Volume", "Closes", "Linked To"]}>
      {body.rows.map((r, i) => (
        <tr key={r.id} data-row={11 + i}>
          <td title={r.question} style={{ textAlign: "left", color: cssVar("text.label") }}>
            {String(11 + i).padStart(2, "0")}) {truncate(r.question)}
          </td>
          <Text align="right">{r.venue}</Text>
          <Cell v={r.yes_pct} fmt={prob} />
          <Cell v={r.chg_24h_pts} fmt={pts} colour="sign" />
          <Cell v={r.volume_usd} fmt={(s) => `$${moneyAbbr(s)}`} />
          <Text align="right">{date(r.close_date)}</Text>
          <Text align="right">{r.linked_code ?? ""}</Text>
        </tr>
      ))}
    </Table>
  );
}

export function PredView({ body }: { body: Loaded<PredBody> }) {
  const venueNotes =
    body.kind === "ok"
      ? (["kalshi", "polymarket"] as const).flatMap((v) => {
          const s = body.value.venues_status[v];
          return s.status === "ok" ? [] : [`${v === "kalshi" ? "Kalshi" : "Polymarket"} unavailable: ${"reason" in s ? s.reason : "no value"}`];
        })
      : [];
  return (
    <>
      {venueNotes.map((n) => (
        <Banner key={n} text={n} kind="problem" />
      ))}
      <MarketPanel title="Prediction Markets - Economics and Policy" load={body}>
        {(b) => <MarketsTable body={b} />}
      </MarketPanel>
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>Read-only public market data. No trading.</p>
    </>
  );
}

export default function PredPage() {
  const body = useLoaded<PredBody>("pred-markets", "/api/pred/markets", { staleTime: MIN, refetchInterval: 5 * MIN });
  return <PredView body={body} />;
}
