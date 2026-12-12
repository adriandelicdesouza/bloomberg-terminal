// Security tab 6: OWN (Ownership). docs/spec/frontend/pages/SEC-OWN.md.
// Values are the API's Vals. Sorting and the ▾ items (quarter, top, lookback, kind) only change the view:
// the quarter, top, lookback and kind live in the URL and the API does the filtering.
import { useState } from "react";

import type { Val } from "../../../api/val";
import { DataTable, KeyHints, Panel, type Column, type MenuItem, type PanelState, type Sort } from "../../../design";
import { date, moneyAbbr, pct, pctChg, price, qty } from "../../../format";
import type { PageProps } from "../../../codes/registry";
import { useQueryParam } from "../../../shell/context";
import { cssVar } from "../../../theme/tokens";
import { ONE_HOUR, mapVal, panelState, useSecData, useSecurityId } from "../common";
import type { HolderRow, Holders, InsiderRow, Insiders, ShortInterest } from "../types";

const HINTS = [
  { key: "5", text: "financials", command: "5" },
  { key: "11-60", text: "holder filing", command: "11" },
  { key: "61-89", text: "Form 4", command: "61" },
];

const plain = (s: string) => s;

/** Form 4 codes shown as their word too: the colour never carries the meaning alone. */
export const INSIDER_CODE_WORD: Record<string, string> = { P: "P buy", S: "S sale", A: "A award", M: "M exercise" };

/** A Val flagged non_us_filer has no SEC filings to show: the panel says so, whatever its status. */
export function ownPanelState(v: Val<unknown> | undefined): PanelState {
  if (v && "flags" in v && (v.flags ?? []).includes("non_us_filer")) {
    return { kind: "unavailable", reason: "No SEC 13F or Form 4 filings for a non-US filer", variant: "non_us_filer" };
  }
  return panelState(v);
}

const chgPct = (s: string) => (s === "NEW" ? "NEW" : pctChg(s));

/** A filing link is followed only when it is an http(s) address. */
export function filingHref(url: string | undefined): string | undefined {
  return url && /^https?:\/\//.test(url) ? url : undefined;
}

export const QUARTER_PATTERN = /^\d{4}Q[1-4]$/;
export const TOP_OPTIONS = [
  { label: "top 25", value: "25" },
  { label: "top 50", value: "50" },
  { label: "all", value: "200" },
] as const;
export const LOOKBACK_OPTIONS = ["3M", "6M", "1Y"] as const;
export const KIND_OPTIONS = [
  { label: "buys", value: "buy" },
  { label: "sells", value: "sell" },
  { label: "all", value: "all" },
] as const;

export interface OwnQuery {
  quarter: string; // "" means the latest quarter the API holds
  top: string;
  lookback: string;
  kind: string;
}

export const DEFAULT_QUERY: OwnQuery = { quarter: "", top: "50", lookback: "6M", kind: "all" };

/** Holder rows keep the API's Vals; the table formats them and sorts on the raw value. */
export interface HolderTableRow {
  holder: Val<string>;
  shares: Val<string>;
  pctOut: Val<string>;
  value: Val<string>;
  chgShares: Val<string>;
  chgPct: Val<string>;
  filed: Val<string>;
  url?: string;
}

export function holderRows(rows: HolderRow[]): HolderTableRow[] {
  return rows.map((r) => ({
    holder: r.filer_name,
    shares: r.shares,
    pctOut: r.pct_outstanding,
    value: r.value_usd,
    chgShares: r.chg_shares,
    chgPct: r.chg_pct,
    filed: r.filed_at,
    url: filingHref(r.filing_url),
  }));
}

const HOLDER_COLUMNS: Column<HolderTableRow>[] = [
  { key: "holder", label: "Holder", field: (r) => r.holder, format: plain, align: "left", colour: "none", sortable: true, sortAs: "text", link: (r) => r.url, newTab: true },
  { key: "shares", label: "Shares", field: (r) => r.shares, format: qty, sortable: true },
  { key: "pct", label: "% Out", field: (r) => r.pctOut, format: (s) => pct(s, "yield"), sortable: true },
  { key: "value", label: "Value USD", field: (r) => r.value, format: moneyAbbr, sortable: true },
  { key: "chgShares", label: "Chg Shares", field: (r) => r.chgShares, format: qty, colour: "sign", sortable: true },
  { key: "chgPct", label: "Chg %", field: (r) => r.chgPct, format: chgPct, colour: "sign", sortable: true },
  { key: "filed", label: "Filed", field: (r) => r.filed, format: date, sortable: true, sortAs: "text" },
];

export const DEFAULT_HOLDER_SORT: Sort = { key: "pct", dir: "desc" };

export interface InsiderTableRow {
  date: Val<string>;
  name: Val<string>;
  role: Val<string>;
  code: Val<string>;
  shares: Val<string>;
  price: Val<string>;
  after: Val<string>;
  url?: string;
}

export function insiderRows(rows: InsiderRow[]): InsiderTableRow[] {
  return rows.map((r) => ({
    date: r.tx_date,
    name: r.name,
    role: r.role,
    code: r.code,
    shares: r.shares,
    price: r.price,
    after: r.owned_after,
    url: filingHref(r.filing_url),
  }));
}

const INSIDER_COLUMNS: Column<InsiderTableRow>[] = [
  { key: "date", label: "Date", field: (r) => r.date, format: date, align: "left", link: (r) => r.url },
  { key: "name", label: "Insider", field: (r) => r.name, format: plain, align: "left" },
  { key: "role", label: "Role", field: (r) => r.role, format: plain, align: "left" },
  { key: "code", label: "Code", field: (r) => r.code, format: (s) => INSIDER_CODE_WORD[s] ?? s, align: "left", colour: "flag", flagColours: { P: "text.up", S: "text.down" } },
  { key: "shares", label: "Shares", field: (r) => r.shares, format: qty, colour: "sign" },
  { key: "price", label: "Price", field: (r) => r.price, format: price },
  { key: "after", label: "Owned after", field: (r) => r.after, format: qty },
];

export interface OwnViewProps {
  holders?: Val<Holders>;
  insiders?: Val<Insiders>;
  short?: Val<ShortInterest>;
  query?: OwnQuery;
  onQuarter?: (quarter: string) => void;
  onTop?: (top: string) => void;
  onLookback?: (lookback: string) => void;
  onKind?: (kind: string) => void;
}

/** Quarter picker: a typed quarter (2026Q3) in a popover. The API refuses a quarter it does not hold. */
function QuarterPicker({ current, onQuarter }: { current: string; onQuarter?: (q: string) => void }) {
  const [draft, setDraft] = useState(current);
  const valid = QUARTER_PATTERN.test(draft);
  return (
    <div style={{ display: "flex", gap: "6px", alignItems: "center", padding: "2px 8px", fontSize: "12px" }}>
      <label>
        Quarter{" "}
        <input aria-label="Quarter" value={draft} onChange={(e) => setDraft(e.target.value.toUpperCase())} placeholder="2026Q3" style={{ font: "inherit", width: "8em" }} />
      </label>
      <button type="button" disabled={!valid} onClick={() => onQuarter?.(draft)} style={{ font: "inherit" }}>
        Apply
      </button>
      {!valid && draft !== "" && <span style={{ color: cssVar("text.warning") }}>Use the form 2026Q3</span>}
    </div>
  );
}

interface ShortRow {
  label: string;
  value: Val<string>;
  fmt: (s: string) => string;
}

export function OwnView({ holders, insiders, short, query = DEFAULT_QUERY, onQuarter, onTop, onLookback, onKind }: OwnViewProps) {
  const [quarterOpen, setQuarterOpen] = useState(false);
  const [sort, setSort] = useState<Sort>(DEFAULT_HOLDER_SORT);
  const h = holders && (holders.status === "ok" || holders.status === "stale") ? holders.value : undefined;
  const ins = insiders && (insiders.status === "ok" || insiders.status === "stale") ? insiders.value : undefined;
  const shortRows = short && (short.status === "ok" || short.status === "stale") ? short.value : undefined;
  const quarter = h?.quarter ?? (query.quarter || "…");
  const holderMenu: MenuItem[] = [
    { label: "Quarter…", onSelect: () => setQuarterOpen((v) => !v) },
    ...TOP_OPTIONS.map((o) => ({ label: `Show: ${o.label}`, onSelect: () => onTop?.(o.value) })),
  ];
  const insiderMenu: MenuItem[] = [
    ...LOOKBACK_OPTIONS.map((l) => ({ label: `Lookback ${l}`, onSelect: () => onLookback?.(l) })),
    ...KIND_OPTIONS.map((k) => ({ label: `Show: ${k.label}`, onSelect: () => onKind?.(k.value) })),
  ];
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "flex-start" }}>
      <div style={{ flex: "3 1 640px", minWidth: 0 }}>
        <Panel title={`Institutional Holders · SEC 13F · ${quarter} ▾`} menu={holderMenu} state={ownPanelState(holders)}>
          {quarterOpen && <QuarterPicker current={query.quarter} onQuarter={(q) => onQuarter?.(q)} />}
          <DataTable
            columns={HOLDER_COLUMNS}
            rows={h ? holderRows(h.rows) : []}
            caption="Institutional holders"
            rowNumberStart={11}
            sort={sort}
            onSort={setSort}
            emptyMessage={`No 13F holders found for ${h?.quarter ?? (query.quarter || "this quarter")}`}
          />
          <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>13F filings lag quarter end by up to 45 days</p>
        </Panel>
      </div>
      <div style={{ flex: "2 1 380px", minWidth: 0, display: "grid", gap: "8px" }}>
        <Panel title={`Insider Transactions · SEC Form 4 · ${query.lookback} ▾`} menu={insiderMenu} state={ownPanelState(insiders)}>
          <DataTable columns={INSIDER_COLUMNS} rows={ins ? insiderRows(ins.rows) : []} caption="Insider transactions" rowNumberStart={61} emptyMessage={`No Form 4 transactions in ${query.lookback}`} />
        </Panel>
        <Panel title="Short Interest · FINRA" state={ownPanelState(short)}>
          {shortRows ? (
            <DataTable
              columns={[
                { key: "label", label: "Measure", field: (r: { label: string }) => ({ status: "ok", value: r.label, source: "finra", as_of: "" }), format: plain, align: "left" },
                { key: "value", label: "Value", field: (r: ShortRow) => mapVal(r.value, r.fmt), format: plain },
              ]}
              rows={[
                { label: "Short interest", value: shortRows.short_interest, fmt: qty },
                { label: "% float", value: shortRows.pct_float, fmt: (s: string) => pct(s, "yield") },
                { label: "Days to cover", value: shortRows.days_to_cover, fmt: plain },
              ]}
              caption="Short interest"
              rowNumberStart={91}
            />
          ) : null}
          {shortRows && <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>Settlement date {shortRows.settlement_date}</p>}
        </Panel>
      </div>
      <p style={{ width: "100%", margin: 0 }}>
        <KeyHints hints={HINTS} />
      </p>
    </div>
  );
}

export default function OwnPage({ route }: PageProps) {
  const sec = route.kind === "security" ? route.sec : "";
  const id = useSecurityId(sec);
  const [quarter, setQuarter] = useQueryParam("quarter", DEFAULT_QUERY.quarter);
  const [top, setTop] = useQueryParam("top", DEFAULT_QUERY.top);
  const [lookback, setLookback] = useQueryParam("lookback", DEFAULT_QUERY.lookback);
  const [kind, setKind] = useQueryParam("kind", DEFAULT_QUERY.kind);
  const query: OwnQuery = { quarter, top, lookback, kind };
  const holderQs = `limit=${encodeURIComponent(top)}${quarter ? `&quarter=${encodeURIComponent(quarter)}` : ""}`;
  const holders = useSecData<Holders>(id, `own-holders-${quarter}-${top}`, (i) => `/api/fa/${i}/holders?${holderQs}`, ONE_HOUR);
  const insiders = useSecData<Insiders>(id, `own-insiders-${lookback}-${kind}`, (i) => `/api/fa/${i}/insiders?lookback=${encodeURIComponent(lookback)}&kind=${encodeURIComponent(kind)}`, ONE_HOUR);
  const short = useSecData<ShortInterest>(id, "own-short", (i) => `/api/fa/${i}/short`, ONE_HOUR);
  return (
    <OwnView
      holders={holders}
      insiders={insiders}
      short={short}
      query={query}
      onQuarter={(q) => setQuarter(q)}
      onTop={(t) => setTop(t)}
      onLookback={(l) => setLookback(l)}
      onKind={(k) => setKind(k)}
    />
  );
}
