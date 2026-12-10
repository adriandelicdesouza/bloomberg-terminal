// GEO: GIS Map, alias GIS (docs/spec/frontend/pages/GEO.md). The GIS service is external and is reached
// only through /api/geo/* (packages/geo on the server). When it is down the page says "GIS unavailable"
// with the reason and substitutes nothing. The map loads MapLibre lazily (charts/MapEmbed).
import { useRef, useState } from "react";

import { MapEmbed, parseCamera, type MapEmbedHandle, type MapSelection } from "../../charts/MapEmbed";
import { Banner, EmptyState, KeyHints, NumberedRow, Panel, UnavailableState } from "../../design";
import type { PageProps } from "../../codes/registry";
import { cssVar } from "../../theme/tokens";
import { loadedState, useLoaded } from "../shared/apiData";
import { usePageKey } from "../security/common";

export interface LegendItem {
  colour: string;
  label: string;
}

/**
 * PROPOSED: GET /api/geo/layers is typed as dict in schema.gen.ts, and its body is passed through from the external
 * GIS service (packages/geo). GET /api/geo/style and /api/geo/features/{layer}/{id} are shaped by the route
 * (app/api/routers/geo.py). A 503 from any of them carries GeoUnavailableBody.reason, shown as GIS unavailable.
 */
export interface LayerRow {
  id: string;
  label: string;
  legend: LegendItem[];
  default_visible: boolean;
}

/** One record of GET /api/geo/layers as the GIS service returns it (passed through; no legend or default visibility). */
export interface RawLayer {
  id: string;
  label: string;
  [field: string]: unknown;
}

/**
 * Adapts the GIS layer records to LayerRow. The service sends no legend and no default
 * visibility, so every layer has an empty legend and starts hidden. Nothing is invented.
 */
export function toLayerRows(raw: RawLayer[] | undefined): LayerRow[] {
  return (raw ?? []).map((l) => ({ id: l.id, label: l.label, legend: [], default_visible: false }));
}

export interface LocationRow {
  id: string;
  name: string;
}

export interface FeatureBody {
  attributes: { field: string; value: string }[];
}

const MINUTE = 60 * 1000;

/** The API's 503 reason already starts "GIS unavailable:"; any other reason gets the prefix. */
export function gisReason(reason: string): string {
  return reason.startsWith("GIS unavailable") ? reason : `GIS unavailable: ${reason}`;
}

/** Layer list (rows 11-60). Each row is a toggle; an empty list stays empty when GIS is down. */
export function LayerPanel({
  layers,
  state,
  on: controlled,
  onToggle,
}: {
  layers: LayerRow[];
  state: ReturnType<typeof loadedState>;
  /** Visibility by layer id, when the page owns it (so the map can follow). */
  on?: Record<string, boolean>;
  onToggle?: (id: string, visible: boolean) => void;
}) {
  const [local, setLocal] = useState<Record<string, boolean>>({});
  const current = controlled ?? local;
  const isOn = (l: LayerRow) => current[l.id] ?? l.default_visible;
  return (
    <Panel title="Layers ▾" menu={[{ label: "All off", onSelect: () => layers.forEach((l) => (onToggle ? onToggle(l.id, false) : setLocal((p) => ({ ...p, [l.id]: false })))) }]} state={state}>
      {state.kind === "default" &&
        (layers.length === 0 ? (
          <EmptyState message="No layers" />
        ) : (
          <div id="geo-layers" tabIndex={-1}>
            <table>
              <tbody>
                {layers.map((l, i) => (
                  <NumberedRow key={l.id} n={11 + i} label="">
                    <td>
                      <button
                        type="button"
                        aria-pressed={isOn(l)}
                        onClick={() => (onToggle ? onToggle(l.id, !isOn(l)) : setLocal((p) => ({ ...p, [l.id]: !isOn(l) })))}
                        style={{ background: "none", border: 0, color: cssVar("text.value"), font: "inherit", cursor: "pointer" }}
                      >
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
          </div>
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

/** Feature attributes for the selected map feature (Field | Value), so nothing is only in a popup. */
export function FeaturePanel({ state, attributes }: { state: ReturnType<typeof loadedState>; attributes: FeatureBody["attributes"] | null }) {
  return (
    <Panel title="Feature ▾" state={state}>
      {state.kind === "default" &&
        (attributes ? (
          <table>
            <thead>
              <tr>
                <th scope="col" style={{ textAlign: "left", padding: "1px 8px", color: cssVar("text.value"), fontWeight: 500 }}>
                  Field
                </th>
                <th scope="col" style={{ textAlign: "right", padding: "1px 8px", color: cssVar("text.value"), fontWeight: 500 }}>
                  Value
                </th>
              </tr>
            </thead>
            <tbody>
              {attributes.map((a) => (
                <tr key={a.field}>
                  <th scope="row" style={{ textAlign: "left", padding: "1px 8px", color: cssVar("text.label"), fontWeight: 400 }}>
                    {a.field}
                  </th>
                  <td style={{ textAlign: "right", padding: "1px 8px", color: cssVar("text.value") }}>{a.value}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <EmptyState message="Select a feature on the map to see its attributes" />
        ))}
    </Panel>
  );
}

export function GeoPage({ route }: Partial<PageProps> = {}) {
  const style = useLoaded<unknown>(["geo", "style"], "/api/geo/style", MINUTE);
  const layers = useLoaded<{ levels: unknown; layers: RawLayer[] }>(["geo", "layers"], "/api/geo/layers", MINUTE);
  const [selection, setSelection] = useState<MapSelection | null>(null);
  const [visibility, setVisibility] = useState<Record<string, boolean>>({});
  const map = useRef<MapEmbedHandle>(null);
  const feature = useLoaded<FeatureBody>(
    ["geo", "feature", selection?.layer ?? "", selection?.id ?? ""],
    selection ? `/api/geo/features/${encodeURIComponent(selection.layer)}/${encodeURIComponent(selection.id)}` : null,
    10 * MINUTE,
  );
  const query = route?.kind === "global" ? route.query : "";
  const camera = parseCamera(query);

  const gisDown = style.data?.kind === "unavailable" ? gisReason(style.data.reason) : null;
  const layerRows = layers.data?.kind === "ok" ? toLayerRows(layers.data.data.layers) : [];
  const layerState = gisDown ? { kind: "empty" as const, message: "No layers while GIS is unavailable" } : loadedState(layers);

  // Page keys (single characters, codes.ts): + and - zoom, 0 resets the view, L focuses the layer list.
  usePageKey((key) => {
    if (key === "+") map.current?.zoomIn();
    else if (key === "-") map.current?.zoomOut();
    else if (key === "0") map.current?.reset();
    else if (key === "L") document.getElementById("geo-layers")?.focus();
  });

  const onToggle = (id: string, on: boolean) => setVisibility((p) => ({ ...p, [id]: on }));
  const effectiveVisible = Object.fromEntries(layerRows.map((l) => [l.id, visibility[l.id] ?? l.default_visible]));

  return (
    <>
      <p style={{ margin: "4px 8px", color: cssVar("text.label") }}>
        GEOSPATIAL INTELLIGENCE · EXTERNAL SERVICE · {layers.data?.kind === "ok" ? `${layerRows.length} LAYERS` : "LAYERS n/a"}
      </p>
      {gisDown && <Banner kind="problem" text={gisDown} />}
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "0 8px" }}>
        <div style={{ flex: "4 1 800px" }}>
          <Panel title="Map ▾" menu={[{ label: "Reset view", command: "0" }]} state={{ kind: "default" }}>
            {style.data === undefined ? (
              <p style={{ margin: "4px 8px", color: cssVar("text.muted") }}>Loading map…</p>
            ) : gisDown ? (
              <UnavailableState reason={gisDown} />
            ) : style.data.kind === "ok" ? (
              <MapEmbed ref={map} style={style.data.data} camera={camera} visible={effectiveVisible} onSelect={setSelection} />
            ) : (
              <UnavailableState reason={gisReason(style.data.reason)} />
            )}
          </Panel>
        </div>
        <div style={{ flex: "1 1 280px" }}>
          <LayerPanel layers={layerRows} state={layerState} on={effectiveVisible} onToggle={onToggle} />
          <FeaturePanel
            state={selection ? loadedState(feature) : { kind: "default" }}
            attributes={selection && feature.data?.kind === "ok" ? feature.data.data.attributes : null}
          />
          <LocationPanel locations={[]} state={{ kind: "unavailable", reason: "Holdings' locations source is not wired yet (issue 111, O5)" }} />
        </div>
      </div>
      <KeyHints hints={[{ key: "L", text: "layers", command: "L" }, { key: "0", text: "reset", command: "0" }, { key: "11-60", text: "toggle layer", command: "GEO" }, { key: "61-89", text: "go to location", command: "GEO" }]} />
    </>
  );
}
