// SURF 3.2 panel states. Fixtures are labelled SAMPLE DATA.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { SurfacePanel } from "./Surface";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);

describe("3.2 3D Surface panel", () => {
  it("shows the API reason when the surface is unavailable", () => {
    expect(html(<SurfacePanel state={{ kind: "unavailable", reason: "No chain snapshot stored yet" }} grid={undefined} axis="Moneyness" expMode="Tenors" />)).toContain("No chain snapshot stored yet");
  });
  it("shows the loading state under the panel title", () => {
    expect(html(<SurfacePanel state={{ kind: "loading" }} grid={undefined} axis="Moneyness" expMode="Tenors" />)).toContain("3D Surface · Moneyness x Tenors");
  });
});
