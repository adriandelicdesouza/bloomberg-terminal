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

const KV_COLUMNS: Column<KV>[] = [
  { key: "label", label: "Field", field: (r) => ({ status: "ok", value: r.label, source: r.source, as_of: "" }), format: plain, align: "left" },
  { key: "value", label: "Value", field: (r) => r.value, format: plain, align: "left" },
];

/** CIK as the 10-digit SEC form. Padding only; no arithmetic. */
export function cikText(s: string): string {
  return s.padStart(10, "0");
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
  const locs = locations && (locations.status === "ok" || locations.status === "stale") ? locations.value.rows : [];
  const locRows: KV[] = locs.map((l) => ({
    label: l.kind === "hq" ? "Headquarters" : "Location",
    value: { status: "ok", value: l.address || l.label, source: l.source, as_of: "" },
    source: l.source,
  }));
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "flex-start" }}>
      <div style={{ flex: "3 1 560px", minWidth: 0 }}>
        <Panel title="Profile" menu={[]} state={panelState(profile)}>
          <DataTable columns={KV_COLUMNS} rows={profileRows} caption="Company profile" rowNumberStart={11} emptyMessage="No profile" />
        </Panel>
      </div>
      <div style={{ flex: "2 1 380px", minWidth: 0, display: "grid", gap: "8px" }}>
        <Panel title="Identifiers" state={panelState(instrument)}>
          <DataTable columns={KV_COLUMNS} rows={idRows} caption="Identifiers" rowNumberStart={21} emptyMessage="No identifiers" />
        </Panel>
        <Panel title="Locations" state={panelState(locations)}>
          <DataTable columns={KV_COLUMNS} rows={locRows} caption="Locations" rowNumberStart={31} emptyMessage="No locations" />
          <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>Headquarters only (more locations need O5)</p>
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

