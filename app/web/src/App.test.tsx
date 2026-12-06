import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { App } from "./App";
import { display, isOk, reason, type Val } from "./api/val";

describe("App", () => {
  it("renders to static markup", () => {
    const html = renderToStaticMarkup(<App />);
    expect(html).toContain('data-testid="terminal"');
  });
});

describe("Val helpers", () => {
  const ok: Val = { status: "ok", value: "231.40", source: "yahoo", as_of: "2026-12-06" };
  const gone: Val = { status: "unavailable", reason: "provider down" };
  it("display formats ok values and shows n/a otherwise", () => {
    expect(display(ok, (v: string) => v)).toBe("231.40");
    expect(display(gone, (v: string) => v)).toBe("n/a");
  });
  it("isOk and reason", () => {
    expect(isOk(ok)).toBe(true);
    expect(reason(gone)).toBe("provider down");
    expect(reason(ok)).toBeNull();
  });
});
