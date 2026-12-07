// GEO: GIS Map, alias GIS (docs/spec/frontend/pages/GEO.md). The GIS service is external and is reached
// only through /api/geo/* (packages/geo on the server). When it is down the page says "GIS unavailable"
// with the reason and substitutes nothing. The MapLibre embed is not built yet (see the PR).
import { useState } from "react";

import { Banner, EmptyState, KeyHints, NumberedRow, Panel, UnavailableState } from "../../design";
import { cssVar } from "../../theme/tokens";
import { loadedState, useLoaded } from "../shared/apiData";

export interface LegendItem {
  colour: string;
  label: string;
}

/**
 * PROPOSED: GET /api/geo/layers is typed as dict in schema.gen.ts, and its body is passed through from the external
 * GIS service (packages/geo). GET /api/geo/style has no route, so the page shows its 404 reason. A 503 from the
 * route carries GeoUnavailableBody.reason, which the page shows as GIS unavailable.
 */
export interface LayerRow {
  id: string;
  label: string;
  legend: LegendItem[];
  default_visible: boolean;
}

export interface LocationRow {
  id: string;
  name: string;
}

const MINUTE = 60 * 1000;

/** Layer list (rows 11-60). Each row is a toggle; an empty list stays empty when GIS is down. */
export function LayerPanel({ layers, state }: { layers: LayerRow[]; state: ReturnType<typeof loadedState> }) {
  const [on, setOn] = useState<Record<string, boolean>>({});
  const isOn = (l: LayerRow) => on[l.id] ?? l.default_visible;
  return (
    <Panel title="Layers ▾" menu={[{ label: "All off", command: "L" }]} state={state}>
      {state.kind === "default" &&
        (layers.length === 0 ? (
          <EmptyState message="No layers" />
        ) : (
          <table>
            <tbody>
              {layers.map((l, i) => (
                <NumberedRow key={l.id} n={11 + i} label="">
                  <td>
                    <button type="button" aria-pressed={isOn(l)} onClick={() => setOn((p) => ({ ...p, [l.id]: !isOn(l) }))} style={{ background: "none", border: 0, color: cssVar("text.value"), font: "inherit", cursor: "pointer" }}>
                      {isOn(l) ? "☑" : "☐"} {l.label}
                    </button>{" "}
                    {l.legend.map((g) => (
                      <span key={g.label} style={{ color: cssVar("text.muted") }}>
                        {g.label}
                      </span>
                    ))}
                  </td>
                </NumberedRow>
              ))}
            </tbody>
          </table>
        ))}
    </Panel>
  );
}

/** Portfolio Locations (rows 61-89). The DES locations source is not wired yet (issue 111, O5). */
export function LocationPanel({ locations, state }: { locations: LocationRow[]; state: ReturnType<typeof loadedState> }) {
  return (
    <Panel title="Portfolio Locations ▾" state={state}>
      {state.kind === "default" &&
        (locations.length === 0 ? (
          <EmptyState message="No holdings with a headquarters location" />
        ) : (
          <table>
            <tbody>
              {locations.map((l, i) => (
                <NumberedRow key={l.id} n={61 + i} label={l.name} />
              ))}
            </tbody>
          </table>
        ))}
      <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>Which GIS links matter for the portfolio is under research (issue 111)</p>
    </Panel>
  );
}

export function GeoPage() {
  const style = useLoaded<unknown>(["geo", "style"], "/api/geo/style", MINUTE);
  const layers = useLoaded<{ rows: LayerRow[] }>(["geo", "layers"], "/api/geo/layers", MINUTE);

  const gisDown = style.data?.kind === "unavailable" ? style.data.reason : null;
  const layerState = gisDown ? { kind: "empty" as const, message: "No layers while GIS is unavailable" } : loadedState(layers);

  return (
    <>
      <p style={{ margin: "4px 8px", color: cssVar("text.label") }}>
        GEOSPATIAL INTELLIGENCE · EXTERNAL SERVICE · {layers.data?.kind === "ok" ? `${layers.data.data.rows.length} LAYERS` : "LAYERS n/a"}
      </p>
      {gisDown && <Banner kind="problem" text={`GIS unavailable: ${gisDown}`} />}
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "0 8px" }}>
        <div style={{ flex: "4 1 800px" }}>
          <Panel title="Map ▾" menu={[{ label: "Reset view", command: "0" }, { label: "Basemap: dark / none", command: "GEO" }]} state={{ kind: "default" }}>
            {gisDown ? (
              <UnavailableState reason={`GIS unavailable: ${gisDown}`} />
            ) : (
              <UnavailableState reason="Map embed not built yet (MapLibre route pending in issue 133)" />
            )}
          </Panel>
        </div>
        <div style={{ flex: "1 1 280px" }}>
          <LayerPanel layers={layers.data?.kind === "ok" ? layers.data.data.rows : []} state={layerState} />
          <Panel title="Feature ▾">
            <EmptyState message="Select a feature on the map to see its attributes" />
          </Panel>
          <LocationPanel locations={[]} state={{ kind: "unavailable", reason: "Holdings' locations source is not wired yet (issue 111, O5)" }} />
        </div>
      </div>
      <KeyHints hints={[{ key: "L", text: "layers", command: "L" }, { key: "0", text: "reset", command: "0" }, { key: "11-60", text: "toggle layer", command: "GEO" }, { key: "61-89", text: "go to location", command: "GEO" }]} />
    </>
  );
}
