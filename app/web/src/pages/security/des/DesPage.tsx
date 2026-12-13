// Security tab 4: DES (Description). docs/spec/frontend/pages/SEC-DES.md.
import type { Val } from "../../../api/val";
import { DataTable, KeyHints, Panel, type Column } from "../../../design";
import type { PageProps } from "../../../codes/registry";
import { OCC_OPTION } from "../../../codes/grammar";
import { cssVar } from "../../../theme/tokens";
import { ivPct, moneyAbbr, price } from "../../../format";
import { ONE_DAY, panelState, useSecData, useSecurityId } from "../common";
import { ContractDetailPanel } from "../opt/ContractDetail";
import type { EtfHolding, EtfMetrics, EtfSector, Instrument, Locations, Profile } from "../types";

const HINTS = [
  { key: "5", text: "financials", command: "5" },
  { key: "6", text: "ownership", command: "6" },
  { key: "GEO", text: "map", command: "GEO" },
];

const plain = (s: string) => s;

interface KV {
  label: string;
  value: Val<string>;
  source: string;
  fmt?: (s: string) => string;
}

// Identifiers and locations stay one line. The profile value wraps, so long text such as the description reads in full.
const KV_COLUMNS: Column<KV>[] = [
  { key: "label", label: "Field", field: (r) => ({ status: "ok", value: r.label, source: r.source, as_of: "" }), format: plain, align: "left" },
  {
    key: "value",
    label: "Value",
    field: (r) => r.value,
    format: plain,
    align: "left",
    // Website opens in a new tab (rel noopener noreferrer); other values are plain text.
    render: (r) => {
      // CIK links to the SEC EDGAR company page (the spec's Click column for Identifiers).
      if (r.label === "CIK" && "value" in r.value && r.value.value) {
        return (
          <a href={filingIndexHref(r.value.value)} target="_blank" rel="noopener noreferrer" style={{ color: "inherit" }}>
            {r.value.value}
          </a>
        );
      }
      const href = r.label === "Website" ? websiteLink(r.value) : undefined;
      if (!href || !("value" in r.value)) return <>{"value" in r.value ? r.value.value : ""}</>;
      return (
        <a href={href} target="_blank" rel="noopener noreferrer" style={{ color: "inherit" }}>
          {r.value.value}
        </a>
      );
    },
  },
];

const PROFILE_COLUMNS: Column<KV>[] = KV_COLUMNS.map((c) => (c.key === "value" ? { ...c, wrap: true } : c));

const ETF_KV_COLUMNS: Column<KV>[] = [
  { key: "label", label: "Metric", field: (r) => ({ status: "ok", value: r.label, source: r.source, as_of: "" }), format: plain, align: "left" },
  {
    key: "value",
    label: "Value",
    field: (r) => r.value,
    format: plain,
    align: "right",
    render: (r) => ("value" in r.value ? (r.fmt ? r.fmt(r.value.value) : r.value.value) : ""),
  },
];

const HOLDING_COLUMNS: Column<EtfHolding>[] = [
  { key: "symbol", label: "Symbol", field: (r) => ({ status: "ok", value: r.symbol, source: "yfinance", as_of: "" }), format: plain, align: "left" },
  { key: "name", label: "Name", field: (r) => ({ status: "ok", value: r.name ?? "", source: "yfinance", as_of: "" }), format: plain, align: "left" },
  {
    key: "weight",
    label: "Weight",
    field: (r) => ({ status: "ok", value: r.weight, source: "yfinance", as_of: "" }),
    format: (s) => ivPct(s, 2),
    align: "right",
    sortAs: "decimal",
  },
];

const SECTOR_COLUMNS: Column<EtfSector>[] = [
  { key: "sector", label: "Sector", field: (r) => ({ status: "ok", value: r.sector, source: "yfinance", as_of: "" }), format: plain, align: "left" },
  {
    key: "weight",
    label: "Weight",
    field: (r) => ({ status: "ok", value: r.weight, source: "yfinance", as_of: "" }),
    format: (s) => ivPct(s, 2),
    align: "right",
    sortAs: "decimal",
  },
];

/** CIK as the 10-digit SEC form. Padding only; no arithmetic. */
export function cikText(s: string): string {
  return s.padStart(10, "0");
}

/** SEC EDGAR company filing index for a CIK (a public SEC page; only the CIK is sent). */
export function filingIndexHref(cik: string): string {
  return `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${encodeURIComponent(cikText(cik))}&type=&dateb=&owner=include&count=40`;
}

/** The website is a link only when it is an http(s) address; anything else stays text. */
export function websiteLink(v: Val<string>): string | undefined {
  return v.status === "ok" || v.status === "stale" ? (/^https?:\/\//.test(v.value) ? v.value : undefined) : undefined;
}

export interface DesViewProps {
  profile?: Val<Profile>;
  instrument?: Val<Instrument>;
  locations?: Val<Locations>;
  etf?: Val<EtfMetrics>;
}

export function DesView({ profile, instrument, locations, etf }: DesViewProps) {
  const p = profile && (profile.status === "ok" || profile.status === "stale") ? profile.value : undefined;
  const i = instrument && (instrument.status === "ok" || instrument.status === "stale") ? instrument.value : undefined;
  const e = etf && (etf.status === "ok" || etf.status === "stale") ? etf.value : undefined;
  const isEtf = (i?.security_type.status === "ok" || i?.security_type.status === "stale") && i.security_type.value.toLowerCase() === "etf";
  const profileRows: KV[] = p
    ? [
        { label: "Name", value: p.name, source: "profile" },
        { label: "Sector", value: p.sector, source: "profile" },
        { label: "Industry", value: p.industry, source: "profile" },
        { label: "Exchange", value: p.exchange, source: "profile" },
        { label: "Currency", value: p.currency, source: "profile" },
        { label: "Fiscal year end", value: p.fiscal_year_end, source: "profile" },
        { label: "Employees", value: p.employees, source: "profile" },
        { label: "Description", value: p.description, source: "profile" },
        { label: "Website", value: p.website, source: "profile" },
      ]
    : [];
  const idRows: KV[] = i
    ? [
        { label: "Ticker", value: i.ticker, source: "instrument" },
        { label: "CIK", value: i.cik.status === "ok" ? { ...i.cik, value: cikText(i.cik.value) } : i.cik, source: "instrument" },
        { label: "FIGI", value: i.figi, source: "instrument" },
        { label: "Composite FIGI", value: i.composite_figi, source: "instrument" },
        { label: "Security type", value: i.security_type, source: "instrument" },
        { label: "Yahoo symbol", value: i.provider_symbols.yfinance ?? { status: "unavailable", reason: "no provider symbol" }, source: "instrument" },
      ]
    : [];
  const cik = i?.cik.status === "ok" || i?.cik.status === "stale" ? i.cik.value : undefined;
  const profileMenu = cik ? [{ label: "Open filing index", href: filingIndexHref(cik) }] : [{ label: "Open filing index (CIK n/a)", onSelect: () => undefined }];
  const locs = locations && (locations.status === "ok" || locations.status === "stale") ? locations.value.rows : [];
  const locRows: KV[] = locs.map((l) => ({
    label: l.kind === "hq" ? "Headquarters" : "Location",
    value: { status: "ok", value: l.address || l.label, source: l.source, as_of: "" },
    source: l.source,
  }));
  const etfRows: KV[] = e
    ? [
        { label: "Expense ratio", value: e.expense_ratio, source: "etf", fmt: (s) => ivPct(s, 2) },
        { label: "AUM", value: e.aum, source: "etf", fmt: moneyAbbr },
        { label: "NAV", value: e.nav, source: "etf", fmt: price },
        { label: "Premium / discount", value: e.premium_discount, source: "etf", fmt: (s) => ivPct(s, 2, true) },
        { label: "Distribution yield", value: e.distribution_yield, source: "etf", fmt: (s) => ivPct(s, 2) },
        { label: "Benchmark index", value: e.benchmark_index, source: "etf" },
        { label: "Category", value: e.category, source: "etf" },
        { label: "Fund family", value: e.fund_family, source: "etf" },
      ]
    : [];
  const topHoldings = e && (e.top_holdings.status === "ok" || e.top_holdings.status === "stale") ? e.top_holdings.value : [];
  const sectorWeights = e && (e.sector_weights.status === "ok" || e.sector_weights.status === "stale") ? e.sector_weights.value : [];
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "flex-start" }}>
      <div style={{ flex: "3 1 560px", minWidth: 0 }}>
        <Panel title="Profile ▾" menu={profileMenu} state={panelState(profile)}>
          <DataTable columns={PROFILE_COLUMNS} rows={profileRows} caption="Company profile" rowNumberStart={11} emptyMessage="No profile" />
        </Panel>
      </div>
      <div style={{ flex: "2 1 380px", minWidth: 0, display: "grid", gap: "8px" }}>
        <Panel title="Identifiers" state={panelState(instrument)}>
          <DataTable columns={KV_COLUMNS} rows={idRows} caption="Identifiers" rowNumberStart={21} emptyMessage="No identifiers" />
        </Panel>
        <Panel title="Locations" state={panelState(locations)}>
          <DataTable columns={KV_COLUMNS} rows={locRows} caption="Locations" rowNumberStart={31} emptyMessage="No locations" />
          <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>Headquarters only (more locations need O5)</p>
          <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>GEO map: GIS unavailable (the geospatial service is not live)</p>
        </Panel>
      </div>
      {(e !== undefined || isEtf) && (
        <div style={{ width: "100%", display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "flex-start" }}>
          <div style={{ flex: "1 1 320px", minWidth: 0 }}>
            <Panel title="ETF Metrics" state={panelState(etf)}>
              <DataTable columns={ETF_KV_COLUMNS} rows={etfRows} caption="ETF Metrics" rowNumberStart={41} emptyMessage="No ETF metrics" />
            </Panel>
          </div>
          <div style={{ flex: "2 1 380px", minWidth: 0 }}>
            <Panel title="Top Holdings" state={e ? panelState(e.top_holdings) : panelState(etf)}>
              <DataTable columns={HOLDING_COLUMNS} rows={topHoldings} caption="Top Holdings" rowNumberStart={51} emptyMessage="No holdings" />
            </Panel>
          </div>
          <div style={{ flex: "1 1 280px", minWidth: 0 }}>
            <Panel title="Sector Weights" state={e ? panelState(e.sector_weights) : panelState(etf)}>
              <DataTable columns={SECTOR_COLUMNS} rows={sectorWeights} caption="Sector Weights" rowNumberStart={71} emptyMessage="No sector weights" />
            </Panel>
          </div>
        </div>
      )}
      <p style={{ width: "100%", margin: 0 }}>
        <KeyHints hints={HINTS} />
      </p>
    </div>
  );
}

export default function DesPage({ route }: PageProps) {
  const sec = route.kind === "security" ? route.sec : "";
  const id = useSecurityId(sec);
  const isOption = OCC_OPTION.test(sec.trim().toUpperCase());
  const optId = isOption && id.kind === "found" ? String(id.id) : null;
  const skipId = isOption ? ({ kind: "unavailable", reason: "option" } as const) : id;
  const profile = useSecData<Profile>(skipId, "des-profile", (i) => `/api/instruments/${i}/profile`, ONE_DAY);
  const instrument = useSecData<Instrument>(skipId, "des-instrument", (i) => `/api/instruments/${i}`, ONE_DAY);
  const locations = useSecData<Locations>(skipId, "des-locations", (i) => `/api/instruments/${i}/locations`, ONE_DAY);
  const etf = useSecData<EtfMetrics>(skipId, "des-etf", (i) => `/api/instruments/${i}/etf`, ONE_DAY);
  if (optId) return <ContractDetailPanel contractId={optId} />;
  return <DesView profile={profile} instrument={instrument} locations={locations} etf={etf} />;
}

