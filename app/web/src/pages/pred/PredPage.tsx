// PRED: Prediction Markets (docs/spec/frontend/pages/PRED.md, issue 130). Read only. Filters and row detail popover
// are not built in this PR; the venue banner and empty state are.
import type { Val } from "../../api/val";
import { date, moneyAbbr, pts, prob } from "../../format";
import { cssVar } from "../../theme/tokens";
import { Cell, MarketPanel, MIN, Table, Text, useBodyLoaded, type Loaded } from "../markets/shared";

/**
 * PROPOSED: GET /api/pred/markets is untyped in schema.gen.ts (a dict with status, reason and items). The item
 * fields below are what the route returns today (app/api/routers/pred.py). It has no prices, volume or venue
 * status, so those columns show unavailable. Replace with the generated type when the backend adds a model.
 */
export interface PredItem {
  id: number;
  venue: string;
  market_id: string;
  event: string;
  title: string;
  close_time: string | null;
  linked_code: string | null;
  source: string;
}
export interface PredBody {
  status: string;
  reason?: string | null;
  items: PredItem[];
}

const NO_PRICES: Val<string> = { status: "unavailable", reason: "not in /api/pred/markets (no prices route model yet)" };

const truncate = (s: string) => (s.length > 60 ? `${s.slice(0, 59)}…` : s);
const venueName = (v: string) => (v === "kalshi" ? "Kalshi" : v === "polymarket" ? "Polymarket" : v);

export function MarketsTable({ body }: { body: PredBody }) {
  if (body.items.length === 0) return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No markets match these filters</p>;
  return (
    <Table caption="Prediction markets" head={["Market", "Venue", "Yes %", "24h Chg", "Volume", "Closes", "Linked To"]}>
      {body.items.map((r, i) => (
        <tr key={r.id} data-row={11 + i}>
          <td title={r.title} style={{ textAlign: "left", color: cssVar("text.label") }}>
            {String(11 + i).padStart(2, "0")}) {truncate(r.title)}
          </td>
          <Text align="right">{venueName(r.venue)}</Text>
          <Cell v={NO_PRICES} fmt={prob} />
          <Cell v={NO_PRICES} fmt={pts} colour="sign" />
          <Cell v={NO_PRICES} fmt={(s) => `$${moneyAbbr(s)}`} />
          <Text align="right">{r.close_time ? date(r.close_time) : "n/a"}</Text>
          <Text align="right">{r.linked_code ?? ""}</Text>
        </tr>
      ))}
    </Table>
  );
}

export function PredView({ body }: { body: Loaded<PredBody> }) {
  return (
    <>
      <MarketPanel title="Prediction Markets - Economics and Policy" load={body}>
        {(b) => <MarketsTable body={b} />}
      </MarketPanel>
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>Read-only public market data. No trading.</p>
    </>
  );
}

export default function PredPage() {
  const body = useBodyLoaded<PredBody>("pred-markets", "/api/pred/markets", { staleTime: MIN, refetchInterval: 5 * MIN });
  return <PredView body={body} />;
}
