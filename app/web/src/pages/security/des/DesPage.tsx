// Security tab 4: DES (Description). docs/spec/frontend/pages/SEC-DES.md.
import type { Val } from "../../../api/val";
import { DataTable, KeyHints, Panel, type Column } from "../../../design";
import type { PageProps } from "../../../codes/registry";
import { cssVar } from "../../../theme/tokens";
import { ONE_DAY, panelState, useSecData, useSecurityId } from "../common";
import type { Instrument, Locations, Profile } from "../types";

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
}

export function DesView({ profile, instrument, locations }: DesViewProps) {
  const p = profile && (profile.status === "ok" || profile.status === "stale") ? profile.value : undefined;
  const i = instrument && (instrument.status === "ok" || instrument.status === "stale") ? instrument.value : undefined;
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
      <p style={{ width: "100%", margin: 0 }}>
        <KeyHints hints={HINTS} />
      </p>
    </div>
  );
}

export default function DesPage({ route }: PageProps) {
  const sec = route.kind === "security" ? route.sec : "";
  const id = useSecurityId(sec);
  const profile = useSecData<Profile>(id, "des-profile", (i) => `/api/instruments/${i}/profile`, ONE_DAY);
  const instrument = useSecData<Instrument>(id, "des-instrument", (i) => `/api/instruments/${i}`, ONE_DAY);
  const locations = useSecData<Locations>(id, "des-locations", (i) => `/api/instruments/${i}/locations`, ONE_DAY);
  return <DesView profile={profile} instrument={instrument} locations={locations} />;
}

