// PRED: Prediction Markets (docs/spec/frontend/pages/PRED.md, issue 130). Read only. Category, venue and closing
// filters come from the query (words CATEGORY, VENUE, CLOSING) and apply to the rows the route returns. Prices and
// volume are not in /api/pred/markets yet, so those columns stay unavailable with the reason.
import { useState } from "react";

import type { Val } from "../../api/val";
import { date, moneyAbbr, pts, prob } from "../../format";
import { DataTable, type Column, type MenuItem, type Sort } from "../../design";
import type { PageProps } from "../../codes/registry";
import { cssVar } from "../../theme/tokens";
import { MarketPanel, MIN, useBodyLoaded, type Loaded } from "../markets/shared";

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

export type Category = "all" | "fed" | "economics" | "rates" | "fx";
export type VenueId = "all" | "kalshi" | "polymarket";
export type Closing = "all" | "1W" | "1M";
export interface Filters {
  category: Category;
  venue: VenueId;
  closing: Closing;
}

const CATEGORIES: Category[] = ["all", "fed", "economics", "rates", "fx"];
/** The linked code each category keeps. The route assigns linked_code; the browser only filters on it. */
const CATEGORY_CODE: Record<Category, string | null> = { all: null, fed: "WIRP", economics: "ECO", rates: "RATES", fx: "FX" };

const NO_PRICES: Val<string> = { status: "unavailable", reason: "not in /api/pred/markets (no prices route model yet)" };

const venueName = (v: string) => (v === "kalshi" ? "Kalshi" : v === "polymarket" ? "Polymarket" : v);
const text = (value: string): Val<string> => ({ status: "ok", value, source: "API", as_of: "" });

export const VENUE_MENU: MenuItem[] = [
  { label: "Venue: all", command: "VENUE ALL" },
  { label: "Venue: Kalshi", command: "VENUE KALSHI" },
  { label: "Venue: Polymarket", command: "VENUE POLYMARKET" },
  { label: "Closing within: 1W", command: "CLOSING 1W" },
  { label: "Closing within: 1M", command: "CLOSING 1M" },
  { label: "Closing within: all", command: "CLOSING ALL" },
  ...CATEGORIES.map((c) => ({ label: `Category: ${c}`, command: `CATEGORY ${c.toUpperCase()}` })),
];

interface Row {
  id: number;
  title: string;
  venue: string;
  close: string;
  linked: string;
  yes: Val<string>;
  chg: Val<string>;
  vol: Val<string>;
}

const toRow = (r: PredItem): Row => ({
  id: r.id,
  title: r.title,
  venue: venueName(r.venue),
  close: r.close_time ?? "",
  linked: r.linked_code ?? "",
  yes: NO_PRICES,
  chg: NO_PRICES,
  vol: NO_PRICES,
});

/** Filter the rows the route returned. Closing compares dates; that is not a financial calculation. */
export function filterMarkets(items: PredItem[], f: Filters, now: number): PredItem[] {
  const code = CATEGORY_CODE[f.category];
  const horizon = f.closing === "1W" ? 7 : f.closing === "1M" ? 31 : null;
  return items.filter((r) => {
    if (code && r.linked_code !== code) return false;
    if (f.venue !== "all" && r.venue !== f.venue) return false;
    if (horizon !== null) {
      const t = r.close_time ? Date.parse(r.close_time) : NaN;
      if (Number.isNaN(t) || t > now + horizon * 86_400_000) return false;
    }
    return true;
  });
}

const COLUMNS: Column<Row>[] = [
  {
    key: "title",
    label: "Market",
    field: (r) => text(r.title),
    format: (s) => (s.length > 60 ? `${s.slice(0, 59)}…` : s),
    align: "left",
    sortable: true,
    sortAs: "text",
  },
  { key: "venue", label: "Venue", field: (r) => text(r.venue), format: (s) => s, align: "right", sortable: true, sortAs: "text" },
  { key: "yes", label: "Yes %", field: (r) => r.yes, format: prob, align: "right", sortable: true },
  { key: "chg", label: "24h Chg", field: (r) => r.chg, format: pts, align: "right", colour: "sign", sortable: true },
  { key: "vol", label: "Volume", field: (r) => r.vol, format: (s) => `$${moneyAbbr(s)}`, align: "right", sortable: true },
  { key: "close", label: "Closes", field: (r) => text(r.close), format: (s) => (s ? date(s) : "n/a"), align: "right", sortable: true, sortAs: "text" },
  {
    key: "linked",
    label: "Linked To",
    field: (r) => text(r.linked),
    format: (s) => s,
    align: "right",
    sortable: true,
    sortAs: "text",
    command: (r) => r.linked,
  },
];

export function MarketsTable({ body, filters, now }: { body: PredBody; filters: Filters; now: number }) {
  const [sort, setSort] = useState<Sort>({ key: "close", dir: "asc" });
  const rows = filterMarkets(body.items, filters, now).map(toRow);
  if (rows.length === 0) return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No markets match these filters</p>;
  return <DataTable columns={COLUMNS} rows={rows} caption="Prediction markets" rowNumberStart={11} sort={sort} onSort={setSort} emptyMessage="No markets" />;
}

export function PredView({ body, filters, now }: { body: Loaded<PredBody>; filters: Filters; now: number }) {
  return (
    <>
      <MarketPanel title="Prediction Markets - Economics and Policy" menu={VENUE_MENU} load={body}>
        {(b) => <MarketsTable body={b} filters={filters} now={now} />}
      </MarketPanel>
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>Read-only public market data. No trading.</p>
    </>
  );
}

const pick = <T extends string>(list: readonly T[], v: string | null, fallback: T): T =>
  list.find((x) => x.toLowerCase() === (v ?? "").toLowerCase()) ?? fallback;

export default function PredPage({ route }: PageProps) {
  const q = new URLSearchParams(route.kind === "global" ? route.query : "");
  const filters: Filters = {
    category: pick(CATEGORIES, q.get("category"), "all"),
    venue: pick<VenueId>(["all", "kalshi", "polymarket"], q.get("venue"), "all"),
    closing: pick<Closing>(["all", "1W", "1M"], q.get("closing"), "all"),
  };
  // The closing window is measured from when the page was opened (a stable value per mount).
  const [now] = useState(() => Date.now());
  const body = useBodyLoaded<PredBody>("pred-markets", "/api/pred/markets", { staleTime: MIN, refetchInterval: 5 * MIN });
  return <PredView body={body} filters={filters} now={now} />;
}
