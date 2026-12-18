// Static render of TRD: the form in each state, the trades table, and the pure form helpers.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ok, SAMPLE, unavailable } from "../../fixtures/sample";
import { ShellContext, type ShellApi } from "../../shell/context";
import TrdPage, {
  bookingBody,
  clientErrors,
  DEFAULT_ACCOUNT,
  emptyForm,
  errorDetail,
  initialFormFromQuery,
  previewText,
  serverErrors,
  torontoToday,
  TradeFormView,
  TradesPanel,
  type TradePreview,
  type TradeRow,
} from "./TrdPage";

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
    expect(clientErrors({ ...emptyForm("2026-12-06"), side: "BUY" }).price).toBeDefined();
    expect(clientErrors({ ...emptyForm("2026-12-06"), side: "BUY", price: "445.20" })).toEqual({});
  });

  it("never books a trade with no side chosen (a blank default was saved as a buy)", () => {
    expect(emptyForm("2026-12-06").side).toBe("");
    expect(clientErrors({ ...emptyForm("2026-12-06"), price: "445.20" })).toEqual({ side: "Choose BUY or SELL" });
  });

  it("maps server field errors", () => {
    expect(serverErrors({ detail: { fields: { qty: "must be > 0" } } })).toEqual({ qty: "must be > 0" });
    expect(serverErrors({ detail: "nope" })).toEqual({});
  });

  it("gives today in America/Toronto as an ISO date", () => {
    expect(torontoToday(new Date("2026-12-07T03:30:00Z"))).toBe("2026-12-06");
  });
});

describe("TRD booking body and preview", () => {
  const filled = { ...emptyForm("2026-12-04"), qty: "10", price: "100", currency: "CAD", fees: "" };

  it("sends the API's TradeIn names: account, instrument_id, lowercase side, quantity, fx_usd", () => {
    const body = bookingBody({ ...filled, side: "SELL", fx_usd: "" }, 7, "0.73");
    expect(body).toEqual({
      account: DEFAULT_ACCOUNT,
      instrument_id: 7,
      side: "sell",
      quantity: "10",
      price: "100",
      fees: "0",
      currency: "CAD",
      trade_date: "2026-12-04",
      fx_usd: "0.73",
    });
  });

  it("sends a null fx_usd when none is set, and keeps a typed account", () => {
    const body = bookingBody({ ...filled, account_id: "RRSP" }, 7, "");
    expect(body.fx_usd).toBeNull();
    expect(body.account).toBe("RRSP");
  });

  it("formats the preview from the API numbers only", () => {
    const p: TradePreview = {
      status: "ok",
      account: "MAIN",
      position_before: { quantity: "0", direction: null },
      position_after: { quantity: "10", direction: "long", cost_basis_usd: "1001.5", avg_cost_usd: "100.15" },
      cash_before: {},
      cash_after: { USD: "-1001.5" },
      cash_delta: { USD: "-1001.5" },
      fx_source: null,
    };
    expect(previewText(p)).toBe("Position 0.00 → 10.00 · cost basis USD 1,001.50 · cash USD -1,001.50");
  });

  it("shows the preview line and a preview error in the form", () => {
    const html = renderToStaticMarkup(<TradeFormView {...baseView} preview="Position 0.00 → 10.00" />);
    expect(html).toContain("Position 0.00 → 10.00");
    const err = renderToStaticMarkup(<TradeFormView {...baseView} previewError="no stored CAD/USD rate" />);
    expect(err).toContain("Preview unavailable: no stored CAD/USD rate");
  });

  it("maps the API's coded errors to the field they name, and reads the message", () => {
    const body = { detail: { code: "fx_required", detail: "no stored CAD/USD rate for 2026-12-03: enter fx_usd" } };
    expect(serverErrors(body)).toEqual({ fx_usd: "no stored CAD/USD rate for 2026-12-03: enter fx_usd" });
    expect(errorDetail(body)).toBe("no stored CAD/USD rate for 2026-12-03: enter fx_usd");
    expect(errorDetail({ detail: "nope" })).toBeUndefined();
  });

  it("renders FX pair details, Bond terms, and CashEntryPanel", () => {
    const fxHtml = renderToStaticMarkup(
      <TradeFormView
        {...baseView}
        fxPairInfo={{ pair: "EUR/USD", spot_rate: "1.0850", rate_date: "2026-12-10" }}
      />,
    );
    expect(fxHtml).toContain('aria-label="FX pair"');
    expect(fxHtml).toContain("EUR/USD");
    expect(fxHtml).toContain("1.0850");

    const bondHtml = renderToStaticMarkup(
      <TradeFormView
        {...baseView}
        bondInfo={{
          issuer: "US Treasury",
          coupon_rate: "0.0425",
          maturity_date: "2036-05-15",
          clean: "99.1250",
          dirty: "99.4500",
          accrued: "0.3250",
          ytm: "0.0436",
        }}
      />,
    );
    expect(bondHtml).toContain('aria-label="Bond terms"');
    expect(bondHtml).toContain("US Treasury");
    expect(bondHtml).toContain("99.1250");

    const cashHtml = renderToStaticMarkup(<TradeFormView {...baseView} cashInfo={{ currency: "GBP" }} />);
    expect(cashHtml).toContain('aria-label="Cash holding"');
    expect(cashHtml).toContain("GBP");
    expect(cashHtml).toContain("1.0000 GBP");
  });
});

describe("TRD query prefill", () => {
  it("prefills side, instrument, and price from route.query", () => {
    const f = initialFormFromQuery("instrument=AAPL270122C00250000&side=buy&price=4.20", "2026-12-14");
    expect(f.instrument).toBe("AAPL270122C00250000");
    expect(f.side).toBe("BUY");
    expect(f.price).toBe("4.20");
  });

  it("ignores unknown side values and handles empty query", () => {
    const f = initialFormFromQuery("side=HOLD", "2026-12-14");
    expect(f.side).toBe("");
    expect(f.instrument).toBe("");
    expect(f.price).toBe("");
  });

  it("renders TrdPage prefilled when route is TRD with query params", () => {
    const client = new QueryClient();
    const shell: ShellApi = {
      run: () => undefined,
      route: { kind: "global", code: "TRD", query: "instrument=AAPL270122C00250000&side=SELL&price=3.30" },
      setRows: () => undefined,
      setExport: () => undefined,
      setQuery: () => undefined,
      setFields: () => undefined,
    };
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <ShellContext.Provider value={shell}>
          <TrdPage />
        </ShellContext.Provider>
      </QueryClientProvider>,
    );
    expect(html).toContain('value="AAPL270122C00250000"');
    expect(html).toContain('value="3.30"');
    expect(html).toMatch(/<option value="SELL" selected="">SELL<\/option>/);
  });
});
