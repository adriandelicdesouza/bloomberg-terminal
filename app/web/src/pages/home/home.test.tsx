// HOME modules: unique keys, each reads its own endpoint, and each renders empty bodies with a reason.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { HOME_MODULES } from "./modules";

describe("HOME modules", () => {
  it("every module has a unique key and reads its own endpoint", () => {
    const keys = HOME_MODULES.map((m) => m.key);
    expect(new Set(keys).size).toBe(keys.length);
    for (const m of HOME_MODULES) expect(m.url.startsWith("/api/")).toBe(true);
  });

  it("empty bodies say why, and nothing is invented", () => {
    const empty: Record<string, unknown> = {
      portfolio: { value: null },
      watchlist: { items: [] },
      movers: { value: { movers: [] } },
      news: { rows: [] },
      alerts: { rows: [] },
      jobs: { rows: [] },
      calendar: { events: [], categories: [] },
    };
    for (const m of HOME_MODULES) {
      const out = renderToStaticMarkup(<>{m.render(empty[m.key])}</>);
      expect(out.length).toBeGreaterThan(0);
      expect(out).not.toMatch(/\bNaN\b|undefined/);
    }
  });

  it("portfolio shows the summary values it was given, formatted to 2 decimals", () => {
    const body = { value: { nav: "106445.1812", dayPnl: "0", dayPct: "0", totalPnl: "6445.1812", cash: "72.2", positions: "30", asOf: "2026-12-09" } };
    const portfolio = HOME_MODULES.find((m) => m.key === "portfolio");
    const out = renderToStaticMarkup(<>{portfolio?.render(body)}</>);
    expect(out).toContain("106,445.18");
    expect(out).toContain("6,445.18");
  });

  it("watchlist shows the name with the ticker beside it, and never Item", () => {
    const wl = HOME_MODULES.find((m) => m.key === "watchlist");
    const body = { items: [{ name: "NVIDIA Corp", display_symbol: "NVDA" }, { name: null, display_symbol: null }] };
    const out = renderToStaticMarkup(<>{wl?.render(body)}</>);
    expect(out).toContain("NVIDIA Corp");
    expect(out).toContain("NVDA");
    expect(out).toContain("Name not stored");
    expect(out).not.toContain("Item");
  });

  it("calendar module renders upcoming 7d events and a link to CAL 7D", () => {
    const cal = HOME_MODULES.find((m) => m.key === "calendar");
    const body = {
      events: [
        { id: "e1", event_date: "2027-01-05", days_to_event: 3, title: "AAPL option expiry", confidence: "confirmed" },
        { id: "e2", event_date: "2027-01-06", days_to_event: 4, title: "MSFT est. next periodic filing", confidence: "estimated" },
      ],
    };
    const out = renderToStaticMarkup(<>{cal?.render(body)}</>);
    expect(out).toContain("AAPL option expiry");
    expect(out).toContain("2027-01-06 (est)");
    expect(out).toContain('data-cmd="CAL 7D"');
  });
});
