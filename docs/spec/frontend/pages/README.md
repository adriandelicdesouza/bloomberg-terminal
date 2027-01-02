# Page specs

One file per page. Each one follows the approved mockup ([design/terminal-mockup.dc.html](../../design/terminal-mockup.dc.html)). Numbers in the wireframes are layout samples and never real data.

Every file has the same sections:

1. **Chrome:** the context block, function block, subtitle and strip.
2. **Panels:** each panel in order, with its header text and its ▾ menu items.
3. **Tables:** columns as `Label | API field | Format | Align | Sort | Colour | Click`, plus the numbered-row ranges.
4. **Charts.**
5. **Keys:** page-local keys and hints.
6. **API:** endpoints with request and response shapes. **Proposed** marks a shape that the named backend issue must add.
7. **States:** refresh cadence, and the loading, unavailable, stale, error and empty states.
8. **Replaces:** the old-UI feature this page replaces.
9. **Wireframe:** ASCII, at desktop width (about 140 columns, which stands for 1440 px).

Conventions:

- **Format names** are the formatters in [state-and-data.md](../state-and-data.md#number-and-date-formatting).
- **Colour:**
  - `sign`: green or red by sign, and the sign is always printed;
  - `flag`: a word plus a colour;
  - `—`: plain.
- **Click** gives the command the cell dispatches, by click or by typing its row number.
- **Panel ▾ menus:**
  - Every panel's menu has `Show source`, which lists each value's source and as-of in a popover table.
  - Panels with a table also have `Export CSV`, which does what `95` does for that panel.
  - The menu lists below give only the extra items.

| Code | File | Issue |
|---|---|---|
| `PORT` | [PORT.md](PORT.md) | #120 |
| `TRD` | [TRD.md](TRD.md) | #121 |
| `WL` | [WL.md](WL.md) | #122 |
| `<TICKER>` shell, tabs, `GP` | [SEC.md](SEC.md) | #123 (shell), #218 (GP) |
| `VAL` (1) | [SEC-VAL.md](SEC-VAL.md) | #123 |
| `OPT` (2) | [SEC-OPT.md](SEC-OPT.md) | #124 |
| `SURF` (3, 3.1–3.8) | [SEC-SURF.md](SEC-SURF.md) | #125 (shell, controls, 3.1), #219 (3.2), #220 (3.3–3.5), #221 (3.6–3.8), #222 (bottom row) |
| `DES` (4) | [SEC-DES.md](SEC-DES.md) | #223 |
| `FA` (5) | [SEC-FA.md](SEC-FA.md) | #126 |
| `OWN` (6) | [SEC-OWN.md](SEC-OWN.md) | #224 |
| `FX` | [FX.md](FX.md) | #127 |
| `RATES` | [RATES.md](RATES.md) | #128 |
| `WIRP` | [WIRP.md](WIRP.md) | #129 |
| `PRED` | [PRED.md](PRED.md) | #130 |
| `ECO` | [ECO.md](ECO.md) | #131 |
| `VOLS` | [VOLS.md](VOLS.md) | #132 |
| `CAL` | Catalyst calendar (`app/web/src/pages/cal/CalPage.tsx`) | #775 |
| `GEO` / `GIS` | [GEO.md](GEO.md) | #133 |
| `JOBS` | [JOBS.md](JOBS.md) | #134 |
| `HELP` | [HELP.md](HELP.md) | #119 |
| `SET` / `96` | [SET.md](SET.md) | #118 |
| `ALRT` | [ALRT.md](ALRT.md) | #151 |
| `NEWS` | [NEWS.md](NEWS.md) | #151 |
| `AI` | [AI.md](AI.md) | #156 |
