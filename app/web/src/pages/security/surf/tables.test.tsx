// Static render tests for SURF 3.6 to 3.8. Fixtures are labelled SAMPLE DATA and never reach a page.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { DividendsResponse, PricesResponse, RowsResponse } from "../shared/types";
import { DividendsPanel, DividendSourcesPanel, EarlyExercisePanel, ForwardInputsPanel, ForwardsPanel, PricesPanel, responseState } from "./tables";

const html = (el: React.ReactElement) => renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>);
const ok = (value: string) => ({ status: "ok" as const, value, source: "SAMPLE DATA", as_of: "2026-12-05" });
const gone = (reason: string) => ({ status: "unavailable" as const, reason });
const dflt = { kind: "default" as const };

const FWD: RowsResponse = {
  status: "ok",
  rows: [{ expiry: "2027-01-15", forward: ok("231.1234"), parity_residual: ok("0.0123"), strikes_used: 5, rate: ok("0.0412"), rate_curve_date: "2026-12-05", implied_dividend: ok("0.25"), borrow: gone("not estimated") }],
};
const DIV: DividendsResponse = {
  status: "ok",
  rows: [{ expiry: "2027-01-15", implied_yield: ok("0.005"), entries: [{ ex_date: "2026-12-20", amount: ok("0.25"), kind: "projected", source: "SAMPLE DATA" }] }],
};
const PRICES: PricesResponse = {
  status: "ok",
  as_of: "2026-12-05",
  rows: [{ label: "230C", bid: ok("3.0"), ask: ok("3.2"), mid: ok("3.1"), last: gone("no trade"), volume: ok("10"), open_interest: ok("120"), quote_status: ok("ok") }],
};

describe("3.6 Forwards", () => {
  it("renders rows from 11 with the API values and n/a with the reason for a missing borrow", () => {
    const h = html(<ForwardsPanel state={dflt} data={FWD} />);
    expect(h).toContain("Forwards by Expiry");
    expect(h).toContain("231.12");
    expect(h).toContain("0.0123");
    expect(h).toContain("n/a");
    expect(h).toContain("11");
  });
  it("shows loading, unavailable and the API's own unavailable reason", () => {
    expect(html(<ForwardsPanel state={{ kind: "loading" }} data={undefined} />)).toContain("Forwards by Expiry");
    expect(html(<ForwardsPanel state={{ kind: "unavailable", reason: "API unreachable" }} data={undefined} />)).toContain("API unreachable");
    expect(html(<ForwardsPanel state={dflt} data={{ status: "unavailable", reason: "no surface stored", rows: [] }} />)).toContain("no surface stored");
  });
  it("lists the inputs and says what the API does not return", () => {
    const h = html(<ForwardInputsPanel state={dflt} data={FWD} />);
    expect(h).toContain("Expiries: 1");
    expect(h).toContain("not returned by the API");
  });
});

describe("3.7 Dividends", () => {
  it("flags projected dividends and shows the source", () => {
    const h = html(<DividendsPanel state={dflt} data={DIV} />);
    expect(h).toContain("projected");
    expect(h).toContain("0.2500");
  });
  it("shows an empty state when none are stored", () => {
    expect(html(<DividendsPanel state={dflt} data={{ status: "ok", rows: [] }} />)).toContain("No dividends stored");
  });
  it("shows the implied yield per expiry in the sources panel", () => {
    expect(html(<DividendSourcesPanel state={dflt} data={DIV} />)).toContain("Implied yield");
  });
});

describe("3.8 Prices", () => {
  it("renders contract rows and keeps a missing last as n/a", () => {
    const h = html(<PricesPanel state={dflt} data={PRICES} expiry="2027-01-15" />);
    expect(h).toContain("230C");
    expect(h).toContain("n/a");
    expect(h).toContain("Contract Prices");
  });
  it("states that the early-exercise premium is not stored", () => {
    expect(html(<EarlyExercisePanel />)).toContain("not stored yet");
  });
});

describe("responseState", () => {
  it("keeps a non-default state and maps an unavailable response", () => {
    expect(responseState(undefined, { kind: "loading" })).toEqual({ kind: "loading" });
    expect(responseState({ status: "unavailable", reason: "r" }, dflt)).toEqual({ kind: "unavailable", reason: "r" });
    expect(responseState({ status: "ok" }, dflt)).toEqual(dflt);
  });
});
