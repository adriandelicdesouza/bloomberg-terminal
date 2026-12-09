import { describe, expect, it } from "vitest";

import { HistoryModel } from "./history";
import type { RouteCtx } from "../codes/route";

const port = (query: string): RouteCtx => ({ kind: "global", code: "PORT", query });

describe("HistoryModel.navigate", () => {
  it("pushes a new entry when only the query changes (PORT tab 2)", () => {
    const m = new HistoryModel();
    m.init(port(""));
    const op = m.navigate(port("tab=2"));
    expect(op.op).toBe("push");
    expect(m.current?.route.query).toBe("tab=2");
  });

  it("does nothing when the route is exactly the current one", () => {
    const m = new HistoryModel();
    m.init(port("tab=2"));
    expect(m.navigate(port("tab=2")).op).toBe("none");
  });
});
