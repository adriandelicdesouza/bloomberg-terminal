// Security tab 6: OWN (Ownership). docs/spec/frontend/pages/SEC-OWN.md.
import type { Val } from "../../../api/val";
import { DataTable, KeyHints, Panel, type Column } from "../../../design";
import { moneyAbbr, pct, pctChg, price, qty } from "../../../format";
import type { PageProps } from "../../../codes/registry";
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

const chgPct = (s: string) => (s === "NEW" ? "NEW" : pctChg(s));

export interface HolderTableRow {
  holder: Val<string>;
  shares: Val<string>;
  pctOut: Val<string>;
  value: Val<string>;
  chgShares: Val<string>;
  chgPct: Val<string>;
  filed: Val<string>;
}

export function holderRows(rows: HolderRow[]): HolderTableRow[] {
  return rows.map((r) => ({
    holder: r.filer_name,
    shares: mapVal(r.shares, qty),
    pctOut: mapVal(r.pct_outstanding, (s) => pct(s, "yield")),
    value: mapVal(r.value_usd, moneyAbbr),
    chgShares: mapVal(r.chg_shares, qty),
    chgPct: mapVal(r.chg_pct, chgPct),
    filed: r.filed_at,
  }));
}

const HOLDER_COLUMNS: Column<HolderTableRow>[] = [
  { key: "holder", label: "Holder", field: (r) => r.holder, format: plain, align: "left", colour: "none" },
  { key: "shares", label: "Shares", field: (r) => r.shares, format: plain },
  { key: "pct", label: "% Out", field: (r) => r.pctOut, format: plain },
  { key: "value", label: "Value USD", field: (r) => r.value, format: plain },
  { key: "chgShares", label: "Chg Shares", field: (r) => r.chgShares, format: plain, colour: "sign" },
  { key: "chgPct", label: "Chg %", field: (r) => r.chgPct, format: plain, colour: "sign" },
  { key: "filed", label: "Filed", field: (r) => r.filed, format: plain },
];

export interface InsiderTableRow {
  date: Val<string>;
  name: Val<string>;
  role: Val<string>;
  code: Val<string>;
  shares: Val<string>;
  price: Val<string>;
  after: Val<string>;
}

export function insiderRows(rows: InsiderRow[]): InsiderTableRow[] {
  return rows.map((r) => ({
    date: r.tx_date,
    name: r.name,
    role: r.role,
    code: r.code,
    shares: mapVal(r.shares, qty),
    price: mapVal(r.price, price),
    after: mapVal(r.owned_after, qty),
  }));
}

const INSIDER_COLUMNS: Column<InsiderTableRow>[] = [
  { key: "date", label: "Date", field: (r) => r.date, format: plain, align: "left" },
  { key: "name", label: "Insider", field: (r) => r.name, format: plain, align: "left" },
  { key: "role", label: "Role", field: (r) => r.role, format: plain, align: "left" },
  { key: "code", label: "Code", field: (r) => r.code, format: (s) => INSIDER_CODE_WORD[s] ?? s, align: "left", colour: "flag", flagColours: { P: "text.up", S: "text.down" } },
  { key: "shares", label: "Shares", field: (r) => r.shares, format: plain, colour: "sign" },
  { key: "price", label: "Price", field: (r) => r.price, format: plain },
  { key: "after", label: "Owned after", field: (r) => r.after, format: plain },
];

export interface OwnViewProps {
  holders?: Val<Holders>;
  insiders?: Val<Insiders>;
  short?: Val<ShortInterest>;
}

export function OwnView({ holders, insiders, short }: OwnViewProps) {
  const h = holders && (holders.status === "ok" || holders.status === "stale") ? holders.value : undefined;
  const ins = insiders && (insiders.status === "ok" || insiders.status === "stale") ? insiders.value : undefined;
  const shortRows = short && (short.status === "ok" || short.status === "stale") ? short.value : undefined;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "flex-start" }}>
      <div style={{ flex: "3 1 640px", minWidth: 0 }}>
        <Panel title={`Institutional Holders · SEC 13F · ${h?.quarter ?? "…"}`} state={panelState(holders)}>
          <DataTable columns={HOLDER_COLUMNS} rows={h ? holderRows(h.rows) : []} caption="Institutional holders" rowNumberStart={11} emptyMessage={`No 13F holders found for ${h?.quarter ?? "this quarter"}`} />
          <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>13F filings lag quarter end by up to 45 days</p>
        </Panel>
      </div>
      <div style={{ flex: "2 1 380px", minWidth: 0, display: "grid", gap: "8px" }}>
        <Panel title="Insider Transactions · SEC Form 4 · 6M" state={panelState(insiders)}>
          <DataTable columns={INSIDER_COLUMNS} rows={ins ? insiderRows(ins.rows) : []} caption="Insider transactions" rowNumberStart={61} emptyMessage="No Form 4 transactions in 6M" />
        </Panel>
        <Panel title="Short Interest · FINRA" state={panelState(short)}>
          {shortRows ? (
            <DataTable
              columns={[
                { key: "label", label: "Measure", field: (r: { label: string }) => ({ status: "ok", value: r.label, source: "finra", as_of: "" }), format: plain, align: "left" },
                { key: "value", label: "Value", field: (r: { value: Val<string> }) => r.value, format: plain },
              ]}
              rows={[
                { label: "Short interest", value: mapVal(shortRows.short_interest, qty) },
                { label: "% float", value: mapVal(shortRows.pct_float, (s) => pct(s, "yield")) },
                { label: "Days to cover", value: shortRows.days_to_cover },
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
  const holders = useSecData<Holders>(id, "own-holders", (i) => `/api/fa/${i}/holders?limit=50`, ONE_HOUR);
  const insiders = useSecData<Insiders>(id, "own-insiders", (i) => `/api/fa/${i}/insiders?lookback=6M&kind=all`, ONE_HOUR);
  const short = useSecData<ShortInterest>(id, "own-short", (i) => `/api/fa/${i}/short`, ONE_HOUR);
  return <OwnView holders={holders} insiders={insiders} short={short} />;
}
