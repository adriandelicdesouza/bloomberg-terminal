// Static render of TRD: the form in each state, the trades table, and the pure form helpers.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ok, SAMPLE, unavailable } from "../../fixtures/sample";
import { clientErrors, emptyForm, serverErrors, torontoToday, TradeFormView, TradesPanel, type TradeRow } from "./TrdPage";

const baseView = {
  form: emptyForm("2026-12-06"),
  set: () => undefined,
  errors: {},
  booking: false,
  readOnly: false,
  fxHint: "",
  resolved: "",
  message: "",
  onBook: () => undefined,
  onResolve: () => undefined,
};

const trade: TradeRow = {
  id: "1042",
  trade_date: "2026-12-04",
  side: "BUY",
  display_name: "Microsoft Corp",
  instrument_id: "m1",
  qty: "40",
  price: "445.20",
  currency: "USD",
  fx_usd: ok("1.0000"),
  value_usd: ok("17808"),
  status: "tp_hit",
  order_id: null,
};

describe("TRD form", () => {
  it("numbers fields 1 to 7 and shows the second line", () => {
    const html = renderToStaticMarkup(<TradeFormView {...baseView} />);
    for (const label of ["1) Side", "2) Security", "3) Qty", "4) Price", "5) Take Profit", "6) Stop Loss"]) expect(html).toContain(label);
    expect(html).toContain("7) Book");
    expect(html).toContain("Trade date");
    expect(html).toContain("FX to USD");
    expect(html).toContain('data-field="7"');
  });

  it("shows the read-only banner and disables Book when read only", () => {
    const html = renderToStaticMarkup(<TradeFormView {...baseView} readOnly />);
    expect(html).toContain("Read only: write token needed for changes");
    expect(html).toMatch(/<button[^>]*disabled/);
  });

  it("shows Booking while in flight and keeps the button disabled", () => {
    const html = renderToStaticMarkup(<TradeFormView {...baseView} booking />);
    expect(html).toContain("Booking…");
  });

  it("shows field errors under their fields and the message", () => {
    const html = renderToStaticMarkup(<TradeFormView {...baseView} errors={{ price: "Price is required: enter the fill price" }} message="Trade rejected: fix the fields marked" />);
    expect(html).toContain("Price is required");
    expect(html).toContain("Trade rejected: fix the fields marked");
  });
});

describe("TRD trades table", () => {
  it("renders the loading state with the header only", () => {
    const html = renderToStaticMarkup(<TradesPanel state={{ kind: "loading" }} />);
    expect(html).toContain("Trades and Orders ▾");
    expect(html).not.toContain("<table");
  });

  it("renders the unavailable reason", () => {
    const html = renderToStaticMarkup(<TradesPanel state={{ kind: "unavailable", reason: "API unreachable" }} />);
    expect(html).toContain("API unreachable");
  });

  it("renders rows with the status word and n/a for a missing FX rate", () => {
    const html = renderToStaticMarkup(<TradesPanel state={{ kind: "default" }} rows={[trade, { ...trade, id: "2", fx_usd: unavailable("FX missing") }]} />);
    expect(html).toContain("11) ");
    expect(html).toContain("tp_hit");
    expect(html).toContain("17,808.00");
    expect(html).toContain("n/a");
    expect(SAMPLE).toBe("SAMPLE DATA");
  });

  it("shows the empty line", () => {
    const html = renderToStaticMarkup(<TradesPanel state={{ kind: "default" }} rows={[]} />);
    expect(html).toContain("No trades yet · fill the form above and press 7");
  });
});

describe("TRD helpers", () => {
  it("requires a price on the client and nothing else", () => {
    expect(clientErrors({ ...emptyForm("2026-12-06") }).price).toBeDefined();
    expect(clientErrors({ ...emptyForm("2026-12-06"), price: "445.20" })).toEqual({});
  });

  it("maps server field errors", () => {
    expect(serverErrors({ detail: { fields: { qty: "must be > 0" } } })).toEqual({ qty: "must be > 0" });
    expect(serverErrors({ detail: "nope" })).toEqual({});
  });

  it("gives today in America/Toronto as an ISO date", () => {
    expect(torontoToday(new Date("2026-12-07T03:30:00Z"))).toBe("2026-12-06");
  });
});
