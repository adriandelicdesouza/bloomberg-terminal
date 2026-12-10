// MapEmbed: the GIS map on the GEO page (docs/spec/frontend/pages/GEO.md, issue 133). MapLibre is loaded
// only when the map mounts, so its code is a separate chunk (O15: maplibre-gl, GEO only). The style comes
// from /api/geo/style; tiles are proxied by the server. Nothing here calls GIS directly.
import { forwardRef, useEffect, useImperativeHandle, useRef, useState, type KeyboardEvent } from "react";

import { cssVar } from "../theme/tokens";
import type { Map as MapLibreMap, StyleSpecification } from "maplibre-gl";

export interface MapCamera {
  lat: number;
  lon: number;
  zoom: number;
}

export interface MapSelection {
  layer: string;
  id: string;
}

export interface MapEmbedHandle {
  zoomIn: () => void;
  zoomOut: () => void;
  reset: () => void;
  focus: () => void;
}

export interface MapEmbedProps {
  /** MapLibre style JSON from GET /api/geo/style. */
  style: unknown;
  /** Start camera (from ?at=lat,lon&z=); reset returns here. */
  camera?: MapCamera;
  /** Layer visibility by layer id; a layer id the style does not have is ignored. */
  visible?: Record<string, boolean>;
  /** A clicked feature, or null for a click on empty map. */
  onSelect?: (selection: MapSelection | null) => void;
}

const WORLD: MapCamera = { lat: 20, lon: 0, zoom: 1.5 };

/** The camera from the URL: ?at=lat,lon&z= (used by the DES Locations links). Invalid values are ignored. */
export function parseCamera(query: string): MapCamera | undefined {
  const q = new URLSearchParams(query);
  const at = q.get("at");
  if (!at) return undefined;
  const [lat, lon] = at.split(",").map(Number);
  const zoom = Number(q.get("z") ?? 9);
  if (![lat, lon, zoom].every(Number.isFinite) || Math.abs(lat ?? 999) > 90 || Math.abs(lon ?? 999) > 180) return undefined;
  return { lat: lat ?? 0, lon: lon ?? 0, zoom };
}


/** WebGL is needed by MapLibre. Without it the map panel says so; nothing else is shown in its place. */
export function supportsWebGL(): boolean {
  try {
    const c = document.createElement("canvas");
    return Boolean(c.getContext("webgl2") ?? c.getContext("webgl"));
  } catch {
    return false;
  }
}

/**
 * The server returns relative tile URLs (/api/geo/tiles/...). MapLibre fetches tiles in a worker,
 * which cannot resolve a relative URL, so each one is made absolute against the page origin.
 * Placeholders such as {z}/{x}/{y} are kept as they are.
 */
export function absoluteStyle(style: unknown, origin: string): unknown {
  const fix = (u: string) => (u.startsWith("/") ? `${origin}${u}` : u);
  const src = style as { sources?: Record<string, { tiles?: string[]; url?: string }>; glyphs?: string; sprite?: string };
  if (!src || typeof src !== "object") return style;
  const sources = Object.fromEntries(
    Object.entries(src.sources ?? {}).map(([id, s]) => [
      id,
      { ...s, ...(s.tiles ? { tiles: s.tiles.map(fix) } : {}), ...(s.url ? { url: fix(s.url) } : {}) },
    ]),
  );
  return {
    ...src,
    sources,
    ...(src.glyphs ? { glyphs: fix(src.glyphs) } : {}),
    ...(src.sprite ? { sprite: fix(src.sprite) } : {}),
  };
}

export const MapEmbed = forwardRef<MapEmbedHandle, MapEmbedProps>(function MapEmbed({ style, camera, visible, onSelect }, ref) {
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const home = useRef<MapCamera>(camera ?? WORLD);
  const selectRef = useRef(onSelect);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const webgl = supportsWebGL();

  useEffect(() => {
    selectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    if (!webgl || !box.current) return;
    let cancelled = false;
    let map: MapLibreMap | undefined;
    // The dynamic import is the lazy chunk: maplibre-gl and its stylesheet load only on GEO.
    void (async () => {
      try {
        const [maplibregl] = await Promise.all([import("maplibre-gl"), import("maplibre-gl/dist/maplibre-gl.css")]);
        if (cancelled || !box.current) return;
        const created = new maplibregl.Map({
          container: box.current,
          style: absoluteStyle(style, window.location.origin) as StyleSpecification,
          center: [home.current.lon, home.current.lat],
          zoom: home.current.zoom,
          attributionControl: { compact: true },
        });
        map = created;
        created.on("load", () => {
          if (!cancelled) setReady(true);
        });
        created.on("error", (e) => {
          if (!cancelled) setError(e.error?.message ?? "map error");
        });
        created.on("click", (e) => {
          const f = created.queryRenderedFeatures(e.point)[0];
          const id = f ? String(f.id ?? f.properties?.geoid ?? "") : "";
          selectRef.current?.(f && id ? { layer: String(f.source), id } : null);
        });
        mapRef.current = created;
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "map failed to load");
      }
    })();
    return () => {
      cancelled = true;
      map?.remove();
      mapRef.current = null;
      setReady(false);
    };
  }, [style, webgl]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !visible) return;
    for (const [id, on] of Object.entries(visible)) {
      if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
    }
  }, [visible, ready]);

  useImperativeHandle(
    ref,
    () => ({
      zoomIn: () => mapRef.current?.zoomIn(),
      zoomOut: () => mapRef.current?.zoomOut(),
      reset: () => mapRef.current?.jumpTo({ center: [home.current.lon, home.current.lat], zoom: home.current.zoom }),
      focus: () => box.current?.focus(),
    }),
    [],
  );

  // Arrow keys pan while the map has focus (keyboard parity with the mouse drag).
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step: Record<string, [number, number]> = { ArrowLeft: [-80, 0], ArrowRight: [80, 0], ArrowUp: [0, -80], ArrowDown: [0, 80] };
    const d = step[e.key];
    if (d && mapRef.current) {
      e.preventDefault();
      mapRef.current.panBy(d);
    }
  };

  if (!webgl) return <p style={{ margin: "4px 8px", color: cssVar("text.muted") }}>Map needs WebGL</p>;
  return (
    <div>
      {error && (
        <p role="alert" style={{ margin: "4px 8px", color: cssVar("text.message") }}>
          Map failed: {error}
        </p>
      )}
      <div
        ref={box}
        tabIndex={0}
        role="application"
        aria-label="GIS map. Arrow keys pan, plus and minus zoom."
        aria-busy={!ready}
        onKeyDown={onKey}
        style={{ height: "420px", width: "100%", background: cssVar("bg.base") }}
      />
    </div>
  );
});
