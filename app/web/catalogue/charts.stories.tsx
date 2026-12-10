// Chart wrappers (components.md, Chart wrappers). Every series is a SAMPLE DATA fixture.
import { CandleChart, LineChart, Sparkline, VolumeChart } from "../src/charts/wrappers";
import { Banner } from "../src/design";
import { MapEmbed } from "../src/charts/MapEmbed";

const line = [
  { name: "SAMPLE A", points: [["2026-12-01", "100.00"], ["2026-12-02", "101.20"], ["2026-12-03", "99.80"]] as [string, string][] },
];
const bars: [string, string, string, string, string][] = [
  ["2026-12-01", "100", "102", "99", "101"],
  ["2026-12-02", "101", "103", "100", "100.5"],
  ["2026-12-03", "100.5", "101", "98", "99"],
];

export default { title: "Charts" };

export const LineDefault = () => (
  <LineChart ariaLabel="Sample line (SAMPLE DATA)" series={line} xType="time" yFormat={(s) => s} />
);
export const LineLoading = () => (
  <LineChart ariaLabel="Sample line (SAMPLE DATA)" series={line} xType="time" yFormat={(s) => s} state={{ kind: "loading" }} />
);
export const LineUnavailable = () => (
  <LineChart
    ariaLabel="Sample line (SAMPLE DATA)"
    series={line}
    xType="time"
    yFormat={(s) => s}
    state={{ kind: "unavailable", reason: "no history stored", source: "SAMPLE DATA", asOf: "2026-12-05" }}
  />
);
export const LineEmpty = () => (
  <LineChart ariaLabel="Sample line (SAMPLE DATA)" series={[]} xType="time" yFormat={(s) => s} state={{ kind: "empty", message: "No points (SAMPLE DATA)" }} />
);
export const CandleDefault = () => <CandleChart ariaLabel="Sample candles (SAMPLE DATA)" bars={bars} yFormat={(s) => s} />;
export const VolumeDefault = () => (
  <VolumeChart ariaLabel="Sample volume (SAMPLE DATA)" bars={[["2026-12-01", "1200"], ["2026-12-02", "900"]]} yFormat={(s) => s} />
);
export const SparklineDefault = () => (
  <Sparkline ariaLabel="Sample sparkline (SAMPLE DATA)" points={[["2026-12-01", "1"], ["2026-12-02", "2"], ["2026-12-03", "1.5"]]} />
);
// A blank style: the map renders with no tiles, so the catalogue needs no tile server or GIS service.
const blankStyle = { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#101418" } }] };
export const MapDefault = () => (
  <div style={{ height: 240 }}>
    <MapEmbed style={blankStyle} camera={{ lat: 20, lon: 0, zoom: 1.5 }} />
  </div>
);
export const MapGisUnavailable = () => <Banner text="GIS unavailable" kind="problem" />;
