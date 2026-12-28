import { describe, expect, it } from "vitest";

import {
  bridgeLines,
  compsLines,
  dcfText,
  multipleText,
  nextPeerIds,
  statsLines,
  type BridgeOut,
  type CompsBody,
  type CompsLine,
} from "./CompsPanel";

const body: CompsBody = {
  subject: {
    ticker: "PEER1",
    source: "SEC 10-K annual facts, fiscal year end 2024-12-31",
    as_of: "2025-03-03",
    status: "ok",
    multiples: {
      "EV/EBITDA": { status: "ok", value: "20.80" },
      "P/E": { status: "unavailable", reason: "price: no price on file" },
      "EV/Sales": { status: "ok", value: "5.20" },
    },
  },
  peers: {
    "7": {
      ticker: "PEER7",
      source: "SEC 10-K annual facts",
      as_of: null,
      status: "unavailable",
      multiples: {},
    },
  },
  peer_ids: [7],
  stats: {
    "EV/EBITDA": { median: "12.00", mean: "12.50", p25: "11.00", p75: "13.00", count: 2 },
    "P/E": { median: null, mean: null, p25: null, p75: null, count: 0 },
  },
  peer_count: 1,
};

const bridge: BridgeOut = {
  dcf: { status: "ok", fair_value: "10.0000", p10: "7.0000", p90: "14.0000", source: "erp_engine", as_of: "2026-12-01" },
  implied: {
    "EV/EBITDA": { status: "ok", count: 2, p25: "8.0000", median: "9.0000", p75: "10.5000", median_vs_dcf_pct: "-10.00" },
    "P/E": { status: "unavailable", count: 0, reason: "no peer multiples" },
  },
};

describe("comps panel formatting", () => {
  it("prints a value with its multiple sign and keeps the reason when missing", () => {
    expect(multipleText({ status: "ok", value: "20.80" })).toBe("20.80x");
    expect(multipleText({ status: "unavailable", reason: "no price on file" })).toBe("Unavailable (no price on file)");
  });

  it("never shows a missing multiple as zero", () => {
    expect(multipleText(undefined)).toBe("Unavailable");
  });

  it("builds the subject row first, then peers with their own source and date", () => {
    const rows = compsLines(body);
    expect(rows).toHaveLength(2);
    const row = rows[0] as CompsLine;
    expect(row.ticker).toBe("PEER1");
    expect(row["EV/EBITDA"]).toBe("20.80x");
    expect(row["P/E"]).toBe("Unavailable (price: no price on file)");
    expect(row.asOf).toBe("2025-03-03");
    expect(row.source).toContain("10-K");
    const peer = rows[1] as CompsLine;
    expect(peer.peerId).toBe(7);
    expect(peer.asOf).toBe("—");
    expect(peer["EV/Sales"]).toBe("Unavailable");
  });

  it("lists median, mean, p25 and p75 and marks empty statistics unavailable", () => {
    const lines = statsLines(body);
    expect(lines.map((l) => l.stat)).toEqual(["median", "mean", "p25", "p75"]);
    expect(lines[0]?.values["EV/EBITDA"]).toBe("12.00x");
    expect(lines[2]?.values["EV/EBITDA"]).toBe("11.00x");
    expect(lines[0]?.values["P/E"]).toBe("Unavailable");
    expect(lines[0]?.values["EV/Sales"]).toBe("Unavailable");
  });
});

describe("comps vs DCF bridge", () => {
  it("shows the implied range and the signed gap to DCF as sent by the API", () => {
    const [ev, pe, sales] = bridgeLines(bridge);
    expect(ev).toMatchObject({ low: "8.0000", mid: "9.0000", high: "10.5000", vsDcf: "-10.00%" });
    expect(pe?.text).toBe("Unavailable (no peer multiples)");
    expect(pe?.mid).toBe("—");
    expect(sales?.text).toBe("Unavailable (no data)");
  });

  it("adds a plus sign to a positive gap without computing it", () => {
    const b: BridgeOut = { ...bridge, implied: { "EV/EBITDA": { status: "ok", count: 1, p25: "1", median: "2", p75: "3", median_vs_dcf_pct: "25.00" } } };
    expect(bridgeLines(b)[0]?.vsDcf).toBe("+25.00%");
  });

  it("describes the DCF reference, or why it is unavailable", () => {
    expect(dcfText(bridge.dcf)).toBe("DCF fair value 10.0000, belief band 7.0000 to 14.0000 (erp_engine, 2026-12-01)");
    expect(dcfText({ status: "unavailable", reason: "no SEC facts" })).toBe("DCF unavailable (no SEC facts)");
    expect(dcfText({ status: "ok", fair_value: "10", p10: null, p90: null, source: "erp_engine", as_of: "t" })).toContain("belief band unavailable");
  });
});

describe("peer picker set changes", () => {
  it("adds a peer once and never the subject", () => {
    expect(nextPeerIds([2], 1, { add: 3 })).toEqual([2, 3]);
    expect(nextPeerIds([2, 3], 1, { add: 3 })).toEqual([2, 3]);
    expect(nextPeerIds([2], 1, { add: 1 })).toEqual([2]);
  });

  it("removes a peer and caps the set at 50", () => {
    expect(nextPeerIds([2, 3], 1, { remove: 2 })).toEqual([3]);
    const full = Array.from({ length: 50 }, (_, i) => i + 2);
    expect(nextPeerIds(full, 1, { add: 999 })).toHaveLength(50);
  });
});
