# GEO: GIS Map (alias GIS)

The code is `GEO`, with `GIS` as an alias ([D27](../../01-decisions.md#d27)). The GIS service is external and is reached only through `/api/geo/*` ([D7b](../../01-decisions.md), [02](../../02-architecture.md#external-service-gis)).

## Chrome

- **Context:** `Geo`. **Function:** `GIS Map`.
- **Subtitle:** `GEOSPATIAL INTELLIGENCE · EXTERNAL SERVICE · {N} LAYERS`.
- **Strip:** the portfolio strip.

## Panels

The map is `flex: 4 1 800px` and the side column is `flex: 1 1 280px`.

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Map ▾` | left | `Reset view`, `Basemap: dark / none` |
| 2 | `Layers ▾` | right | `All off` |
| 3 | `Feature ▾` | right, under 2 | — |
| 4 | `Portfolio Locations ▾` | right, under 3 | — |

- **Map:** MapEmbed with MapLibre over the GIS MVT tiles, styled dark to match the tokens. The camera can be set from the URL: `?at=lat,lon&z=` (used by the DES Locations links).
- **Layers.** Rows 11–60: one Toggle per layer (`☑ Layer name`) with its legend swatch, from `GET /api/geo/layers`.
- **Feature:** a table of the clicked or keyboard-selected feature's attributes (Field | Value), so nothing is shown only in a popup.
- **Portfolio Locations.** Rows 61–89: holdings' headquarters from the DES locations ([O5](../../01-decisions.md#o5)). Clicking one centres the map on it. Until [#111](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/111) is decided, the footnote reads `Which GIS links matter for the portfolio is under research (#111)`.

## Keys

`+` and `-` zoom, the arrow keys pan (when the map has focus), `0` resets the view, and `L` focuses the layer list. Hints: `L layers · 0 reset · 11-60 toggle layer · 61-89 go to location`.

## API

```text
GET /api/geo/style          -> MapLibre style JSON (tile URLs rewritten to /api/geo/tiles/...)
GET /api/geo/layers         -> {rows: {id, label, legend: {colour, label}[], default_visible}[]}
GET /api/geo/tiles/{z}/{x}/{y}.mvt?layer=
GET /api/geo/features/{layer}/{id} -> {attributes: {field, value}[]}
```

The proxy router is [#184](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/184), over [#110](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/110). Every failure returns `GeoUnavailable` (HTTP 503 with `{status: "unavailable", reason}`).

## Status (issue 133)

- `GET /api/geo/style` and `GET /api/geo/features/{layer}/{id}` exist. Their upstream GIS paths (`/api/style`, `/api/features/{layer}/{id}`) are not verified against the GIS service, which is not in this repo. Until they are, GIS answers 404 and the page shows `GIS unavailable: not_found`.
- Tile URLs in the style are rewritten to `/api/geo/tiles/...`. A style that names any other absolute URL (sprites, glyphs) is refused with 503.
- The map loads MapLibre lazily (maplibre-gl 5.24.1; 6.x is over the GEO chunk budget). Clicking a feature fills the Feature panel. Keyboard feature selection and the Basemap menu item are not built.
- Portfolio Locations stay unavailable until issue 111 and O5 are decided.

## States

- **GIS down:** a Banner `GIS unavailable: <reason>`. The map panel shows UnavailableState and the layer list is empty. Nothing is substituted.
- **WebGL missing:** `Map needs WebGL`.
- **Refresh:** set by the proxy's `Cache-Control`.

## Replaces

Opening the GIS app in its own tab: the platform links to it today through the dashboard tile.

## Wireframe

```text
[Geo] ◀ 94) Back  95) Export  96) Settings                                                    [   GIS Map ]
GEOSPATIAL INTELLIGENCE · EXTERNAL SERVICE · 12 LAYERS
┌Map ▾────────────────────────────────────────────────────────────────────────┐ ┌Layers ▾────────────────────┐
│                                                                             │ │11) ☑ ■ Ports               │
│                     (MapLibre canvas, dark basemap)                         │ │12) ☐ ■ Conflict events     │
│                                                                             │ └────────────────────────────┘
│                                                                             │ ┌Feature ▾───────────────────┐
│                                                                             │ │Field        Value          │
└─────────────────────────────────────────────────────────────────────────────┘ └────────────────────────────┘
```
