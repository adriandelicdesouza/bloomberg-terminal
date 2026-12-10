import { describe, expect, it } from "vitest";

import { clip, newsUrl, scopeOf, shortTime } from "./NewsPage";

describe("NEWS helpers", () => {
  it("reads the scope from the route: a query, a ticker, or ALL", () => {
    expect(scopeOf({ kind: "global", code: "NEWS", arg: "fed rates", query: "NEWS fed rates" })).toEqual({ q: "fed rates", label: "fed rates" });
    expect(scopeOf({ kind: "security", sec: "AAPL", func: "NEWS", query: "AAPL NEWS" })).toEqual({ instrument: "AAPL", label: "AAPL" });
    expect(scopeOf({ kind: "global", code: "NEWS", query: "NEWS" })).toEqual({ label: "ALL" });
  });

  it("sends the filters to the API and leaves the source out when it is all", () => {
    expect(newsUrl({ instrument: "AAPL" }, "all", "7d")).toBe("/api/news?instrument=AAPL&since=7d&limit=50");
    expect(newsUrl({ q: "fed" }, "rss", "24h")).toBe("/api/news?q=fed&source=rss&since=24h&limit=50");
  });

  it("formats times in the terminal zone and says n/a for a missing time", () => {
    expect(shortTime("2026-12-06T20:40:00Z")).toBe("12/06 15:40");
    expect(shortTime(null)).toBe("n/a");
  });

  it("cuts a headline at 100 characters", () => {
    expect(clip("short")).toBe("short");
    expect(clip("x".repeat(150)).length).toBe(100);
  });
});
