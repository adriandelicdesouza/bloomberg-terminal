// #613: a warming-up reason that already names the indicator must not be repeated in the toolbar.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { HeaderValue } from "./SurfPage";

const id = (s: string) => s;

describe("SURF toolbar warming-up label", () => {
  it("shows a reason that already names the indicator once", () => {
    const html = renderToStaticMarkup(
      <HeaderValue label="IV rank" v={{ status: "warming_up", reason: "IV rank warming up (4 of 252 days)", source: "t", as_of: null } as never} fmt={id} />,
    );
    expect(html).toContain("IV rank warming up (4 of 252 days)");
    expect(html).not.toContain("IV rank warming up (IV rank");
  });

  it("keeps the label for a bare reason", () => {
    const html = renderToStaticMarkup(
      <HeaderValue label="IV pctl" v={{ status: "warming_up", reason: "4 of 252 days", source: "t", as_of: null } as never} fmt={id} />,
    );
    expect(html).toContain("IV pctl warming up (4 of 252 days)");
  });
});
