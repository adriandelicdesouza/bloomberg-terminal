import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { GpView } from "./GpPage";
import type { PriceBars } from "../types";

const body: PriceBars = {
  bars: [
    ["2026-12-01", "10.00", "11.00", "9.50", "10.50", "1000"],
    ["2026-12-02", "", "", "", "10.75", ""],
  ],
  source: "test",
  adjusted: false,
  as_of: "2026-12-03T00:00:00Z",
};

describe("GpView with blank API cells", () => {
  it("renders the page and shows blank cells as n/a instead of throwing", () => {
    const html = renderToStaticMarkup(
      <GpView data={{ status: "ok", value: body, source: "test", as_of: body.as_of }} type="candles" range="1Y" sec="AAPL US" />,
    );
    expect(html).toContain("Price History");
    expect(html).toContain("n/a");
  });

  it("renders indicator controls, lower oscillator panel, and comparison chart", () => {
    const html = renderToStaticMarkup(
      <GpView
        data={{ status: "ok", value: body, source: "test", as_of: body.as_of }}
        type="line"
        range="1Y"
        sec="AAPL US"
        indicators={["sma20", "rsi", "macd"]}
        compare={{
          label: "SPY US",
          data: { status: "ok", value: body, source: "test", as_of: body.as_of },
        }}
      />,
    );
    expect(html).toContain("SMA 20");
    expect(html).toContain("SMA 50");
    expect(html).toContain("EMA 20");
    expect(html).toContain("Bollinger");
    expect(html).toContain("RSI 14");
    expect(html).toContain("MACD");
    expect(html).toContain('aria-haspopup="menu"');
    expect(html).toContain('aria-label="Price indicators"');
    expect(html).toContain('aria-label="Price comparison, rebased to 100"');
    expect(html).toContain('aria-label="Compare with security"');
  });
});
