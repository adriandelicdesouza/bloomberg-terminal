// Static render of ALRT: panels, every state, and the numbered rows. Fixture rows are labelled SAMPLE DATA.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { EventsPanel, newRuleProblem, NewRulePanel, RulesPanel, shortTime, type EventRow, type RuleRow } from "./AlrtPage";

const ev = (over: Partial<EventRow> = {}): EventRow => ({
  id: 1,
  fired_at: "2026-12-06T15:58:00Z",
  kind: "sl_hit",
  display_name: "SHOP",
  message: "SL 98.00 crossed",
  delivered: "paused",
  acked_at: null,
  ...over,
});

const rule = (over: Partial<RuleRow> = {}): RuleRow => ({
  id: 7,
  instrument: "AAPL",
  condition: "above",
  condition_label: "price above",
  threshold: "260.00",
  status: "active",
  created_at: "2026-12-01T10:00:00Z",
  ...over,
});

const noop = () => {};

describe("ALRT events panel", () => {
  it("renders loading and unavailable as panel states with the reason", () => {
    const loading = renderToStaticMarkup(<EventsPanel state={{ kind: "loading" }} rows={[]} busy={false} />);
    expect(loading).not.toContain("<table");
    const down = renderToStaticMarkup(
      <EventsPanel state={{ kind: "unavailable", reason: "HTTP 503" }} rows={[]} busy={false} />,
    );
    expect(down).toContain("HTTP 503");
  });

  it("numbers rows from 11, shows paused delivery and ACK buttons for unacknowledged rows", () => {
    const html = renderToStaticMarkup(
      <EventsPanel state={{ kind: "default" }} rows={[ev(), ev({ id: 2, acked_at: "2026-12-06T16:00:00Z" })]} busy={false} />,
    );
    expect(html).toContain("11) ");
    expect(html).toContain("paused");
    expect(html).toContain("ACK 11");
    expect(html).not.toContain("ACK 12");
  });

  it("ACK NN uses the row number the table shows, even when earlier rows are acknowledged", () => {
    const html = renderToStaticMarkup(
      <EventsPanel state={{ kind: "default" }} rows={[ev({ acked_at: "2026-12-06T16:00:00Z" }), ev({ id: 2 })]} busy={false} />,
    );
    expect(html).toContain('data-row="12"');
    expect(html).toContain('data-cmd="ACK 12"');
    expect(html).not.toContain('data-cmd="ACK 11"');
  });

  it("shows the empty message when there are no events", () => {
    const html = renderToStaticMarkup(<EventsPanel state={{ kind: "default" }} rows={[]} busy={false} />);
    expect(html).toContain("No alert events");
  });

  it("shows a missing field as unavailable, not a guess", () => {
    const html = renderToStaticMarkup(
      <EventsPanel state={{ kind: "default" }} rows={[ev({ display_name: null })]} busy={false} />,
    );
    expect(html).toContain("n/a");
  });
});

describe("ALRT rules panel", () => {
  it("numbers rules from 61 and shows DEL buttons", () => {
    const html = renderToStaticMarkup(<RulesPanel state={{ kind: "default" }} rows={[rule()]} pending={null} busy={false} />);
    expect(html).toContain("61) ");
    expect(html).toContain("price above");
    expect(html).toContain("DEL 61");
  });

  it("shows the empty message with the form hint", () => {
    const html = renderToStaticMarkup(<RulesPanel state={{ kind: "default" }} rows={[]} pending={null} busy={false} />);
    expect(html).toContain("No rules · fill New Rule below");
  });

  it("shows an error state with its reason", () => {
    const html = renderToStaticMarkup(
      <RulesPanel state={{ kind: "unavailable", reason: "API unreachable" }} rows={[]} pending={null} busy={false} />,
    );
    expect(html).toContain("API unreachable");
  });
});

describe("ALRT new rule form", () => {
  it("renders numbered fields and the Add control", () => {
    const html = renderToStaticMarkup(
      <NewRulePanel
        instrument="AAPL"
        condition="above"
        threshold="260"
        busy={false}
        message=""
        onInstrument={noop}
        onCondition={noop}
        onThreshold={noop}
        onSubmit={noop}
      />,
    );
    expect(html).toContain("1) ");
    expect(html).toContain("2) Condition");
    expect(html).toContain("3) ");
    expect(html).toContain("4) Add");
  });
});

describe("shortTime", () => {
  it("returns a dash for a missing timestamp", () => {
    expect(shortTime(null)).toBe("—");
  });
});

describe("ALRT new rule validation", () => {
  it("names the missing fields", () => {
    expect(newRuleProblem("", "")).toBe("Enter Security and Threshold first");
    expect(newRuleProblem("AAPL", " ")).toBe("Enter Threshold first");
    expect(newRuleProblem(" ", "5")).toBe("Enter Security first");
  });
  it("rejects a non-numeric threshold", () => {
    expect(newRuleProblem("AAPL", "abc")).toBe("Threshold must be a number");
  });
  it("accepts decimals", () => {
    expect(newRuleProblem("AAPL", "260.50")).toBeNull();
    expect(newRuleProblem("AAPL", "-1")).toBeNull();
  });
});
