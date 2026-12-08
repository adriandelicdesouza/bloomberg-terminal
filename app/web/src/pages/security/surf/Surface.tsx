// SURF 3.2: the 3D surface panel (charts.md, "SURF 3D surface"). Without WebGL it shows the 3.1 table under a
// Banner (the spec's fallback). The ATM line, quote dots and extrapolated shading come from the grid route.
import { Banner, Panel, type PanelState } from "../../../design";
import { Surface3D, webglAvailable } from "../../../charts";
import { fromWire } from "../../../api/val";
import { ivPct } from "../../../format";
import type { SurfaceGridResponse } from "../shared/types";
import { VolTablePanel } from "./panels";

export function SurfacePanel({ state, grid, axis, expMode }: { state: PanelState; grid: SurfaceGridResponse | undefined; axis: string; expMode: string }) {
  const title = `3D Surface · ${axis} x ${expMode} ▾`;
  if (state.kind !== "default" || !grid) return <Panel title={title} state={state} flex="3 1 560px">{null}</Panel>;
  if (!webglAvailable()) {
    return (
      <div style={{ display: "flex", flex: "3 1 560px", flexDirection: "column" }}>
        <Banner text="3D view needs WebGL; showing the table" />
        <VolTablePanel state={state} grid={grid} axis={axis} expMode={expMode} />
      </div>
    );
  }
  return (
    <Panel title={title} state={state} flex="3 1 560px" chart>
      <Surface3D
        ariaLabel="Implied volatility surface: tenors by moneyness"
        cols={grid.cols}
        rows={grid.rows}
        cells={grid.cells.map((row) => row.map((c) => fromWire(c)))}
        legend={{ min: grid.legend.min ?? "0", max: grid.legend.max ?? "1" }}
        format={(s) => ivPct(s)}
        axisTitles={{ x: axis, y: expMode === "Tenors" ? "Tenor" : "Listed Expiry", z: "IV %" }}
        atm={grid.atm}
        quotes={grid.quotes}
        extrapolated={grid.extrapolated}
      />
      <p style={{ margin: "2px 8px" }}>ATM line, quoted points and shaded cells outside the quoted strikes come from the stored fit; a surface stored before this change has no quoted points.</p>
    </Panel>
  );
}
