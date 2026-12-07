// PRED: Prediction Markets (docs/spec/frontend/pages/PRED.md, issue 130). Read only. Category, venue and closing
// filters come from the query (words CATEGORY, VENUE, CLOSING) and apply to the rows the route returns. Prices and
// volume are not in /api/pred/markets yet, so those columns stay unavailable with the reason.
import { useMemo, useState } from "react";

import type { Val } from "../../api/val";
import { date, moneyAbbr, pts, prob } from "../../format";
import { DataTable, type Column, type MenuItem, type Sort } from "../../design";
import type { PageProps } from "../../codes/registry";
import type { Command, RouteCtx } from "../../codes/route";
import { useRowNumbers, useShellApi } from "../../shell/context";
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

/** Rows 11-93 show first; MORE adds one page of this size per step (the query keeps one "x" per step). */
export const ROWS_PER_PAGE = 83;
/** First row number of the Markets table (rows 11-93 in the spec). */
const FIRST_ROW = 11;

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
  n: number;
  id: number;
  title: string;
  venue: string;
  close: string;
  linked: string;
  yes: Val<string>;
  chg: Val<string>;
  vol: Val<string>;
}

const toRow = (r: PredItem, n: number): Row => ({
  n,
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
    // Clicking the market opens its detail popover: the same command as typing its row number.
    command: (r) => String(r.n),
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

/** The filtered markets in row order: row n is entry n - 11. Used for the table and the row commands. */
export function visibleMarkets(body: PredBody, filters: Filters, now: number): PredItem[] {
  return filterMarkets(body.items, filters, now);
}

export function MarketsTable({ body, filters, now, shown = ROWS_PER_PAGE }: { body: PredBody; filters: Filters; now: number; shown?: number }) {
  const [sort, setSort] = useState<Sort>({ key: "close", dir: "asc" });
  const rows = visibleMarkets(body, filters, now).map((r, i) => toRow(r, FIRST_ROW + i));
  if (rows.length === 0) return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No markets match these filters</p>;
  return <DataTable columns={COLUMNS} rows={rows} caption="Prediction markets" rowNumberStart={FIRST_ROW} sort={sort} onSort={setSort} shown={shown} emptyMessage="No markets" />;
}

/** Row detail popover: the fields the API gives. Rules and a venue link are not in /api/pred/markets yet. */
export function RowDetail({ item, onClose }: { item: PredItem; onClose: () => void }) {
  const unavailable = "not in /api/pred/markets";
  const fields: [string, string][] = [
    ["Market", item.title],
    ["Venue", venueName(item.venue)],
    ["Event", item.event],
    ["Market ID", item.market_id],
    ["Closes", item.close_time ? date(item.close_time) : "n/a"],
    ["Linked To", item.linked_code ?? "n/a"],
    ["Rules", unavailable],
    ["Resolution source", item.source || unavailable],
    ["Venue link", unavailable],
  ];
  return (
    <section role="dialog" aria-label={`Market detail: ${item.title}`} style={{ margin: "4px 8px", border: `1px solid ${cssVar("border.panel")}`, padding: "4px 8px" }}>
      <table>
        <tbody>
          {fields.map(([label, value]) => (
            <tr key={label}>
              <th scope="row" style={{ textAlign: "left", padding: "1px 8px", color: cssVar("text.label"), fontWeight: 400 }}>
                {label}
              </th>
              <td style={{ padding: "1px 8px", color: cssVar("text.value") }}>{value}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" onClick={onClose} style={{ background: "none", border: 0, color: cssVar("text.value"), font: "inherit", cursor: "pointer", padding: "2px 0" }}>
        Close detail
      </button>
    </section>
  );
}

export function PredView({
  body,
  filters,
  now,
  shown,
  detail,
  onCloseDetail,
}: {
  body: Loaded<PredBody>;
  filters: Filters;
  now: number;
  shown?: number;
  /** The market whose detail popover is open (from the row command), if any. */
  detail?: PredItem | null;
  onCloseDetail?: () => void;
}) {
  return (
    <>
      <MarketPanel title="Prediction Markets - Economics and Policy" menu={VENUE_MENU} load={body}>
        {(b) => <MarketsTable body={b} filters={filters} now={now} shown={shown} />}
      </MarketPanel>
      {detail && onCloseDetail && <RowDetail item={detail} onClose={onCloseDetail} />}
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>Read-only public market data. No trading.</p>
    </>
  );
}

/** Command for a market row: the row number as typed, which opens that market's detail. */
export function rowCommand(route: RouteCtx, id: number): Command {
  if (route.kind !== "global") return { kind: "error", message: "This command needs a global page" };
  const q = new URLSearchParams(route.query);
  q.set("row", String(id));
  return { kind: "nav", route: { ...route, query: q.toString() } };
}

const pick = <T extends string>(list: readonly T[], v: string | null, fallback: T): T =>
  list.find((x) => x.toLowerCase() === (v ?? "").toLowerCase()) ?? fallback;

export default function PredPage({ route }: PageProps) {
  const shellApi = useShellApi();
  const q = new URLSearchParams(route.kind === "global" ? route.query : "");
  const more = q.get("more") ?? "";
  const shown = ROWS_PER_PAGE * (more.length + 1);
  const openRow = q.get("row") ?? "";
  const category = pick(CATEGORIES, q.get("category"), "all");
  const venue = pick<VenueId>(["all", "kalshi", "polymarket"], q.get("venue"), "all");
  const closing = pick<Closing>(["all", "1W", "1M"], q.get("closing"), "all");
  const filters = useMemo<Filters>(() => ({ category, venue, closing }), [category, venue, closing]);
  // The closing window is measured from when the page was opened (a stable value per mount).
  const [now] = useState(() => Date.now());
  const body = useBodyLoaded<PredBody>("pred-markets", "/api/pred/markets", { staleTime: MIN, refetchInterval: 5 * MIN });
  const ok = body.kind === "ok" ? body.value : null;
  const visible = useMemo(() => (ok ? visibleMarkets(ok, filters, now) : []), [ok, filters, now]);
  // Row numbers 11.. map to the visible markets in order; typing one (or clicking it) opens its detail.
  const rowMap = useMemo(() => {
    const m: Record<number, Command> = {};
    visible.slice(0, shown).forEach((r, i) => {
      m[FIRST_ROW + i] = rowCommand(route, r.id);
    });
    return m;
  }, [visible, shown, route]);
  useRowNumbers(rowMap);
  const detail = openRow ? (visible.find((r) => String(r.id) === openRow) ?? null) : null;
  const closeDetail = () => {
    const next = new URLSearchParams(route.kind === "global" ? route.query : "");
    next.delete("row");
    shellApi.setQuery(next.toString());
  };
  return <PredView body={body} filters={filters} now={now} shown={shown} detail={detail} onCloseDetail={closeDetail} />;
}
